"""Disposable Neon HTTP/SSE integration using isolated synthetic Space items."""
from contextlib import ExitStack
import json
import os
import socket
from threading import Event, Thread
import time
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import main
from app.core import auth
from scripts.verify_phase7_mcp import ISSUER, session


def config(name):
    value = conninfo_to_dict(os.environ[name])
    assert value["host"].replace("-pooler.", ".").split(".")[0] == "ep-frosty-river-bix72k6g"
    return value


def next_status(lines, expected):
    for line in lines:
        if line.startswith("data:"):
            rows = json.loads(line[5:])["items"]
            if rows and expected(rows[0]):
                assert not ({"data", "extracted_text", "embedding", "embeddings"} & rows[0].keys())
                return rows[0]
    raise AssertionError("SSE closed before expected status")


def run():
    cfg = config("CONTEXO_LEASE_TEST_ADMIN")
    config("DATABASE_API_URL")
    config("EXTRACTION_EVENTS_DATABASE_URL")
    private = Ed25519PrivateKey.generate()
    owner, stranger = str(uuid4()), str(uuid4())
    headers = {"Authorization": "Bearer " + session(private, owner)}
    other = {"Authorization": "Bearer " + session(private, stranger)}
    with ExitStack() as stack:
        admin = stack.enter_context(psycopg.connect(**cfg, autocommit=True, row_factory=dict_row))
        stack.enter_context(patch.object(auth, "_auth_origin", return_value=ISSUER))
        stack.enter_context(patch.object(auth, "_public_key_for_token", return_value=private.public_key()))
        stack.enter_context(patch.object(main, "start_worker", return_value=Event()))
        stack.enter_context(patch.object(main, "start_background_sync", return_value=Event()))
        stack.enter_context(patch("app.services.extraction_worker.run_once", return_value=False))
        sock = stack.enter_context(socket.socket())
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        server = uvicorn.Server(uvicorn.Config(main.create_app(), log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            with httpx.Client(base_url=f"http://127.0.0.1:{sock.getsockname()[1]}/api/v1", timeout=30, trust_env=False) as client:
                space_response = client.post("/spaces", headers=headers, json={"name": "Phase 8 synthetic"})
                assert space_response.status_code == 201, space_response.status_code
                space = space_response.json()["id"]
                path = f"/spaces/{space}"
                url = "https://example.invalid/phase8/" + uuid4().hex
                saved = client.post("/items", headers=headers, json={"title": "Phase 8 document", "source_url": url})
                assert saved.status_code == 201, saved.status_code
                item = saved.json()["id"]
                assert admin.execute("SELECT count(*) n FROM extraction_jobs WHERE item_id=%s", (item,)).fetchone()["n"] == 0
                assert client.get(f"{path}/extractions",headers=headers).json() == {"items":[]}
                assert client.post(f"{path}/items", headers=headers, json={"item_ids":[item]}).status_code == 204
                job = admin.execute("SELECT * FROM extraction_jobs WHERE item_id=%s", (item,)).fetchone()
                assert job and job["status"] == "pending"
                identity = job["extraction_id"]
                content_path = f"{path}/items/{item}/extraction/content"
                retry_path = f"{path}/items/{item}/extraction/refresh"
                index_path = f"{path}/items/{item}/indexing/retry"
                for route in (f"{path}/extractions", content_path, f"{path}/extractions/events"):
                    assert client.get(route, headers=other).status_code == 404
                for route in (retry_path,index_path):
                    assert client.post(route,headers=other).status_code == 404
                assert client.get(content_path,headers=headers).status_code==404
                status = client.get(f"{path}/extractions", headers=headers)
                assert status.headers["Cache-Control"] == "no-store"
                with client.stream("GET", f"{path}/extractions/events", headers=headers) as stream:
                    assert stream.status_code == 200
                    lines = stream.iter_lines()
                    assert next_status(lines,lambda row:row["status"]=="pending")["item_id"] == item
                    # Controlled worker transitions isolate HTTP and real database notifications.
                    admin.execute("UPDATE space_item_extraction_states SET status='running',stage='extracting_text' WHERE extraction_id=%s",(identity,))
                    next_status(lines,lambda row:row["status"]=="running")
                    with admin.transaction():
                        admin.execute("UPDATE extraction_jobs SET status='dead',last_error='provider_timeout' WHERE id=%s",(job["id"],))
                        admin.execute("UPDATE extraction_identities SET status='failed',last_error='provider_timeout' WHERE id=%s",(identity,))
                        admin.execute("UPDATE space_item_extraction_states SET status='failed',last_error='provider_timeout' WHERE extraction_id=%s",(identity,))
                    assert next_status(lines,lambda row:row["status"]=="failed")["last_error"]=="provider_timeout"
                    for _ in range(2):
                        assert client.post(retry_path,headers=headers).status_code==202
                    next_status(lines,lambda row:row["status"]=="pending" and not row["last_error"])
                    jobs=admin.execute("SELECT * FROM extraction_jobs WHERE item_id=%s AND status='pending'",(item,)).fetchall()
                    assert len(jobs)==1
                    retry=jobs[0]
                    text="Phase 8 synthetic evidence "*1000
                    with admin.transaction():
                        admin.execute("UPDATE extraction_jobs SET status='completed' WHERE id=%s",(retry["id"],))
                        result=admin.execute("""INSERT INTO extraction_results(owner_id,extraction_id,input_binding_id,item_id,
                            content_version_id,provenance_status,outcome,data,extracted_text)
                            VALUES(%s,%s,%s,%s,%s,'legacy_unverified','completed',%s,%s) RETURNING id""",
                            (retry["owner_id"],identity,retry["input_binding_id"],item,retry["content_version_id"],Jsonb({"markdown":text}),text)).fetchone()["id"]
                        admin.execute("UPDATE extraction_identities SET current_result_id=%s,status='completed' WHERE id=%s",(result,identity))
                        admin.execute("UPDATE space_item_extraction_states SET status='completed',stage='completed' WHERE extraction_id=%s",(identity,))
                    assert next_status(lines,lambda row:row["status"]=="completed")["has_extracted_content"]
                    actual=client.get(content_path,headers=headers)
                    assert actual.status_code==200 and actual.json()["text"]==text
                    assert actual.json()["source_url"]==url and actual.json()["provenance_warning"]
                    assert len(client.get(f"{path}/items",headers=headers).content)<3000
                    assert len(client.get(f"{path}/extractions",headers=headers).content)<3000
                    admin.execute("UPDATE content_derivation_jobs SET status='dead',last_error='derivation_failed' WHERE result_id=%s",(result,))
                    next_status(lines,lambda row:row["indexing_status"]=="dead")
                    for _ in range(2):
                        reply=client.post(index_path,headers=headers)
                        assert reply.status_code==202 and reply.json()["status"]=="pending",reply.status_code
                    next_status(lines,lambda row:row["indexing_status"]=="pending")
                    assert admin.execute("SELECT count(*) n FROM extraction_jobs WHERE item_id=%s",(item,)).fetchone()["n"]==2
                    assert admin.execute("SELECT count(*) n FROM content_derivation_jobs WHERE result_id=%s",(result,)).fetchone()["n"]==1
                # Exercise the canonical retrieval HTTP route using Phase 6's indexed fixture.
                indexed = admin.execute("""SELECT s.id,s.user_id,m.item_id FROM spaces s JOIN space_saved_items m ON s.id=m.space_id
                    WHERE s.name='Retrieval fixture evaluation' ORDER BY s.created_at DESC LIMIT 1""").fetchone()
                assert indexed
                indexed_headers={"Authorization":"Bearer "+session(private,indexed["user_id"])}
                address=f"/retrieval/sources/{indexed['item_id']}?space_ids={indexed['id']}"
                assert client.get(address,headers=indexed_headers).status_code==200
                assert client.get(address,headers=other).status_code==404
                print("PASS: lightweight Collection/membership, HTTP and live SSE lifecycle, extraction and indexing retries, content/source access and tenant isolation")
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    run()
