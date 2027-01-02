"""Two uploads of the same file in two Collections: privacy, viewing the shared text, and retries.

Needs the throwaway database described in test_item_deletion_workers.py. Storage and the document parser are
stubbed, embeddings are fixed vectors, and no provider, broker or hosted service is called.
"""
from __future__ import annotations

import asyncio
import json
import socket
import threading
import time

import pytest
from psycopg.types.json import Jsonb

from app.core.config import get_settings
from app.services import extraction_worker, mcp_tokens, scoped_extraction
from app.services.document_extraction import ExtractionError
from test_item_deletion_workers import (  # noqa: F401  (imported names are fixtures)
    TEXT, User, client, derived, env, extracted, isolated, make_scoped, pytestmark, run_in_process,
    scoped_claim, search, user)

PRODUCER, COPY = "first-private-name.pdf", "second-name.pdf"
MODES = ["default", "scoped"]


def read_with(monkeypatch, *, error=None, partial=False):
    """Stands in for storage and the local parser. Like the real parser, it names the file it was given."""
    class Stored:
        def get_object(self, **_):
            return {"Body": type("Body", (), {"read": lambda self: b"synthetic shared document"})()}

    def extract(raw, *, filename, **_):
        if error:
            raise ExtractionError(error)
        extraction = {"status": "partial", "error": "pages_unreadable"} if partial else {"status": "completed"}
        return {"markdown": TEXT, "content": [{"type": "paragraph", "text": TEXT}],
                "document": {"filename": filename, "title": filename.rsplit(".", 1)[0], "metadata": {}},
                "extraction": extraction}
    monkeypatch.setattr(extraction_worker, "get_storage_client", lambda: Stored())
    monkeypatch.setattr(extraction_worker, "extract_document", extract)


def work(env, monkeypatch, item, **outcome):
    """Run the default worker once on the queued job."""
    env["admin"].execute("UPDATE extraction_jobs SET processing_mode='legacy',available_at=now() WHERE status='pending'")
    read_with(monkeypatch, **outcome)
    assert run_in_process(monkeypatch) is True


def copies(env, monkeypatch, user, mode, *, index=True):
    """The first upload is processed, then the same bytes are added to a second Collection."""
    first = user.upload(PRODUCER)
    first_space = user.file(first, "First")
    if mode == "default":
        work(env, monkeypatch, first)
    else:
        extracted(env, user, first)
    second = user.upload(COPY)
    second_space = user.file(second, "Second")
    if index:
        derived(env, monkeypatch)
    return (first, first_space), (second, second_space)


def statuses(http, space, item):
    response = http.get(f"/api/v1/spaces/{space}/extractions")
    assert response.status_code == 200, response.text
    return next(row for row in response.json()["items"] if row["item_id"] == str(item))


def content(http, space, item):
    return http.get(f"/api/v1/spaces/{space}/items/{item}/extraction/content")


def counts(env, user):
    return {table: len(user.rows(table, "owner_id", user.id))
            for table in ("extraction_identities", "extraction_results", "content_derivation_jobs",
                          "content_chunk_sets", "content_chunks", "chunk_embeddings")}


# ---- 1. a token for one Collection learns nothing about the other -----------

@pytest.fixture
def mcp(env, monkeypatch):
    import uvicorn
    from fastmcp import Client
    from app.mcp_server import create_mcp_app

    for name, value in {"MCP_ENABLED": "true", "MCP_OAUTH_ENABLED": "false", "MCP_PUBLIC_URL": ""}.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_mcp_app(get_settings()), host="127.0.0.1", port=port,
                                           log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)

    def call(token, name, **arguments):
        async def run():
            async with Client(f"http://127.0.0.1:{port}/mcp", auth=token) as session:
                return (await session.call_tool(name, arguments)).data
        return asyncio.run(run())
    yield call
    server.should_exit = True
    thread.join(10)


def token_for(user, *spaces):
    with user.api() as conn:
        return mcp_tokens.issue(conn, user.subject, "synthetic", list(spaces), 60)["token"]


def everything(call, token, space, item):
    """Every MCP tool's answer for one Collection."""
    search_all = call(token, "search_space_knowledge", query="railway timetable")
    evidence = search_all["evidence"][0]["evidence_id"]
    return {
        "list_spaces": call(token, "list_spaces"),
        "list_space_sources": call(token, "list_space_sources"),
        "list_space_sources_named": call(token, "list_space_sources", space_ids=[str(space)]),
        "search": search_all,
        "search_named": call(token, "search_space_knowledge", query="railway timetable", space_ids=[str(space)]),
        "search_by_item": call(token, "search_space_knowledge", query="railway timetable", item_id=str(item)),
        "read_space_source": call(token, "read_space_source", space_id=str(space), item_id=str(item)),
        "get_source_details": call(token, "get_source_details", space_ids=[str(space)], item_id=str(item)),
        "get_evidence_context": call(token, "get_evidence_context", space_ids=[str(space)], evidence_id=evidence),
    }


def private_values(env, item, space, name):
    admin = env["admin"]
    versions = admin.execute("SELECT id,input_manifest_id FROM content_versions WHERE item_id=%s", (item,)).fetchall()
    return [str(item), str(space), name.rsplit(".", 1)[0]] + [
        str(value) for row in versions for value in (row["id"], row["input_manifest_id"])]


def producer_name(env, user, item):
    """The file name stored on the shared result (the scoped helper's stand-in parser uses its own)."""
    row = user.rows("extraction_results", "item_id", item)[0]
    return row["filename"] or row["data"]["document"]["filename"]


@pytest.mark.parametrize("mode", MODES)
def test_token_for_one_collection_sees_nothing_of_the_other_copy(env, user, monkeypatch, mcp, mode):
    (first, first_space), (second, second_space) = copies(env, monkeypatch, user, mode)
    token = token_for(user, second_space)
    answers = everything(mcp, token, second_space, second)

    own = private_values(env, second, second_space, COPY)
    # Identical bytes share one input manifest, so its ID is the copy's own as much as the producer's.
    private = [value for value in private_values(env, first, first_space, PRODUCER)
               + [producer_name(env, user, first).rsplit(".", 1)[0]] if value not in own]
    assert len(private) == 5
    leaked = {tool: [value for value in private if value in json.dumps(answer, default=str)]
              for tool, answer in answers.items()}
    assert not {tool: values for tool, values in leaked.items() if values}
    source = answers["get_source_details"]
    assert source["extracted_item_id"] == str(second) and source["source"]["filename"] == COPY
    assert [source["content_version_id"], source["source"]["file_manifest_id"]] == own[3:5]
    assert answers["search"]["evidence"][0]["source"]["filename"] == COPY
    assert "railway" in answers["read_space_source"]["text"]
    for tool, arguments in (("read_space_source", {"space_id": str(first_space), "item_id": str(first)}),
                            ("read_space_source", {"space_id": str(second_space), "item_id": str(first)}),
                            ("get_source_details", {"space_ids": [str(second_space)], "item_id": str(first)})):
        with pytest.raises(Exception):
            mcp(token, tool, **arguments)


@pytest.mark.parametrize("mode", MODES)
def test_token_for_both_collections_still_reads_both_copies(env, user, monkeypatch, mcp, mode):
    (first, first_space), (second, second_space) = copies(env, monkeypatch, user, mode)
    token = token_for(user, first_space, second_space)
    listed = mcp(token, "list_space_sources")
    assert {row["item_id"] for row in listed["sources"]} == {str(first), str(second)}
    for space, item in ((first_space, first), (second_space, second)):
        read = mcp(token, "read_space_source", space_id=str(space), item_id=str(item))
        assert "railway" in read["text"] and read["item_id"] == str(item)
    # With both in view the copy still says where its text came from, as before.
    both = mcp(token, "get_source_details", space_ids=[str(first_space), str(second_space)], item_id=str(second))
    assert both["extracted_item_id"] == str(first) and both["source"]["filename"] == producer_name(env, user, first)


# ---- 2. a copy shows the shared text ----------------------------------------

@pytest.mark.parametrize("mode", MODES)
def test_copy_can_view_the_shared_text(env, user, client, monkeypatch, mode):
    http, current = client
    (first, first_space), (second, second_space) = copies(env, monkeypatch, user, mode)
    before = counts(env, user)
    for space, item in ((first_space, first), (second_space, second)):
        assert statuses(http, space, item)["has_extracted_content"] is True
        response = content(http, space, item)
        assert response.status_code == 200 and "railway" in response.json()["text"], response.text
    assert content(http, first_space, second).status_code == 404
    assert content(http, second_space, first).status_code == 404
    current["subject"] = User(env).subject
    assert content(http, second_space, second).status_code == 404
    current["subject"] = user.subject
    assert counts(env, user) == before and before["extraction_results"] == 1
    user.delete(first)
    assert "railway" in content(http, second_space, second).json()["text"]


def test_no_view_is_offered_before_there_is_a_result(env, user, client, monkeypatch):
    http, _ = client
    item = user.upload(COPY)
    space = user.file(item)
    assert statuses(http, space, item)["has_extracted_content"] is False
    assert content(http, space, item).status_code == 404


# ---- 3. retrying one copy in default mode -----------------------------------

def failed_copies(env, monkeypatch, user):
    first, second = user.upload(PRODUCER), user.upload(COPY)
    spaces = user.file(first, "First"), user.file(second, "Second")
    work(env, monkeypatch, first, error="Synthetic unreadable file.")
    env["admin"].execute("UPDATE extraction_jobs SET status='dead' WHERE owner_id=%s", (user.id,))
    return (first, spaces[0]), (second, spaces[1])


def both(http, pairs, key):
    return [statuses(http, space, item)[key] for item, space in pairs]


@pytest.mark.parametrize("retried", [0, 1], ids=["retry-first", "retry-copy"])
def test_retry_success_reaches_every_copy(env, user, client, monkeypatch, retried):
    http, _ = client
    pairs = failed_copies(env, monkeypatch, user)
    assert both(http, pairs, "status") == ["failed", "failed"]
    item, space = pairs[retried]
    assert http.post(f"/api/v1/spaces/{space}/items/{item}/extraction/refresh").status_code == 202
    assert both(http, pairs, "status") == ["pending", "pending"]
    assert both(http, pairs, "last_error") == [None, None]
    work(env, monkeypatch, item)
    assert both(http, pairs, "status") == ["completed", "completed"]
    # Extraction has finished; indexing is queued and reported on its own.
    assert both(http, pairs, "indexing_status") == ["pending", "pending"]
    derived(env, monkeypatch)
    assert both(http, pairs, "indexing_status") == ["completed", "completed"]
    for copy, copy_space in pairs:
        assert "railway" in content(http, copy_space, copy).json()["text"]
        assert search(user, copy_space)["evidence"][0]["item_id"] == copy
    made = counts(env, user)
    assert [made[t] for t in ("extraction_identities", "extraction_results", "content_derivation_jobs",
                              "content_chunk_sets")] == [1, 1, 1, 1]
    assert made["chunk_embeddings"] <= made["content_chunks"]


def test_retry_failure_reaches_every_copy(env, user, client, monkeypatch):
    http, _ = client
    pairs = failed_copies(env, monkeypatch, user)
    item, space = pairs[1]
    assert http.post(f"/api/v1/spaces/{space}/items/{item}/extraction/refresh").status_code == 202
    work(env, monkeypatch, item, error="Synthetic second failure.")
    env["admin"].execute("UPDATE extraction_jobs SET status='dead' WHERE owner_id=%s", (user.id,))
    assert both(http, pairs, "status") == ["failed", "failed"]
    assert both(http, pairs, "last_error") == ["Synthetic second failure."] * 2
    assert both(http, pairs, "indexing_status") == [None, None]
    assert both(http, pairs, "has_extracted_content") == [False, False]
    assert counts(env, user)["extraction_results"] == 0


def test_partial_retry_reaches_every_copy(env, user, client, monkeypatch):
    http, _ = client
    pairs = failed_copies(env, monkeypatch, user)
    item, space = pairs[1]
    assert http.post(f"/api/v1/spaces/{space}/items/{item}/extraction/refresh").status_code == 202
    work(env, monkeypatch, item, partial=True)
    assert both(http, pairs, "status") == ["partially_completed"] * 2
    assert counts(env, user)["extraction_results"] == 1


def test_automatic_retry_reaches_every_copy(env, user, client, monkeypatch):
    http, _ = client
    first, second = user.upload(PRODUCER), user.upload(COPY)
    pairs = (first, user.file(first, "First")), (second, user.file(second, "Second"))
    work(env, monkeypatch, first, error="Synthetic temporary failure.")
    env["admin"].execute("UPDATE extraction_jobs SET status='pending' WHERE owner_id=%s", (user.id,))
    assert both(http, pairs, "status") == ["retrying", "retrying"]
    work(env, monkeypatch, first)
    assert both(http, pairs, "status") == ["completed", "completed"]


def test_copy_added_after_a_final_failure_recovers_both(env, user, client, monkeypatch):
    http, _ = client
    first = user.upload(PRODUCER)
    first_space = user.file(first, "First")
    work(env, monkeypatch, first, error="Synthetic unreadable file.")
    env["admin"].execute("UPDATE extraction_jobs SET status='dead' WHERE owner_id=%s", (user.id,))
    second = user.upload(COPY)
    pairs = (first, first_space), (second, user.file(second, "Second"))
    work(env, monkeypatch, second)
    assert both(http, pairs, "status") == ["completed", "completed"]
    assert both(http, pairs, "last_error") == [None, None]
    assert counts(env, user)["extraction_results"] == 1
