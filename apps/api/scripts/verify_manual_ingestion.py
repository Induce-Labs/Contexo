"""Run exactly one user-selected disposable queued URL through actual worker processes."""
import hashlib
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
from uuid import UUID,uuid4
from urllib.parse import quote

import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from app.core.config import get_settings
from app.services import retrieval,scoped_extraction
from app.services.embeddings import EmbeddingConfig
from scripts.verify_scoped_runtime import make_tls,port,accepting,wait_for


def run(job_id):
    cfg=conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_ADMIN"])
    api_cfg=conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_API"])
    cfg["host"]=cfg["host"].replace("-pooler.",".")
    assert cfg["host"].split(".")[0]=="ep-frosty-river-bix72k6g"
    assert api_cfg["host"].replace("-pooler.",".")==cfg["host"]
    settings=get_settings()
    embedding=EmbeddingConfig.from_settings(settings)
    assert settings.anyapi_api_key and embedding.credential(settings)
    roles=[]
    processes=[]
    priority=None
    derivation_id=None
    with psycopg.connect(**cfg,autocommit=True,row_factory=dict_row) as admin:
        def login(group):
            name="manual_"+uuid4().hex[:12]
            password=secrets.token_urlsafe(32)
            admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(name),sql.Literal(password)))
            roles.append(name)
            admin.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group),sql.Identifier(name)))
            return name,f"postgresql://{quote(name,safe='')}:{quote(password,safe='')}@{cfg['host']}/{cfg['dbname']}?sslmode=require"

        def state():
            return admin.execute("SELECT status,last_error,attempts,processing_mode FROM extraction_jobs WHERE id=%s",(job_id,)).fetchone()

        env={name:value for name,value in os.environ.items() if name.upper() in {"PATH","SYSTEMROOT","WINDIR","TEMP","TMP","SYSTEMDRIVE","COMSPEC"}}
        env.update(PYTHONPATH=str(Path(__file__).resolve().parents[1]),PYTHONUNBUFFERED="1",RLS_ENABLED="true")
        try:
            job=admin.execute("""SELECT j.*,i.title,i.source_url,i.user_id,s.space_id FROM extraction_jobs j
                JOIN saved_items i ON i.id=j.item_id JOIN space_saved_items s ON s.item_id=i.id
                WHERE j.id=%s""",(job_id,)).fetchone()
            assert job and job["status"]=="pending" and job["attempts"]==0
            assert job["source_url"].startswith(("http://","https://"))
            assert not admin.execute("SELECT 1 FROM extraction_jobs WHERE processing_mode='scoped' AND status IN ('pending','running') LIMIT 1").fetchone()
            _,dispatcher=login("contexo_dispatch_scope")
            processor_name,processor=login("contexo_processor_scope")
            admin.execute("INSERT INTO extraction_lease.processors VALUES(%s)",(processor_name,))
            _,deriver=login("contexo_derivation_scope")
            with tempfile.TemporaryDirectory() as temp:
                directory=Path(temp)
                make_tls(directory)
                listen=port()
                pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert((directory/"dispatcher.pem").read_text())).hexdigest()
                process_env=env|{"ANYAPI_API_KEY":settings.anyapi_api_key,"EXTRACTION_PROCESSOR_DATABASE_URL":processor,
                    "EXTRACTION_LISTEN_PORT":str(listen),"EXTRACTION_TRUSTED_PEER_SHA256":pin,
                    "EXTRACTION_TLS_CA":str(directory/"ca.pem"),"EXTRACTION_TLS_CERT":str(directory/"a.pem"),"EXTRACTION_TLS_KEY":str(directory/"a.key")}
                proc=subprocess.Popen([sys.executable,"-m","app.services.scoped_extraction","processor"],cwd=directory,env=process_env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                processes.append(proc)
                wait_for("manual scoped processor",lambda: accepting(listen),timeout=15)
                admin.execute("UPDATE extraction_jobs SET processing_mode='scoped' WHERE id=%s AND status='pending'",(job_id,))
                assignment=scoped_extraction.claim(dispatcher,processor_name)
                assert assignment and assignment.job_id==job_id
                tls=ssl.create_default_context(cafile=str(directory/"ca.pem"))
                tls.load_cert_chain(str(directory/"dispatcher.pem"),str(directory/"dispatcher.key"))
                with httpx.Client(verify=tls,trust_env=False,timeout=20) as client:
                    client.post(f"https://127.0.0.1:{listen}",json=assignment.payload()).raise_for_status()
                print("Scoped job assigned to an independent authenticated processor over mTLS",flush=True)
                deadline=time.monotonic()+300
                while time.monotonic()<deadline:
                    current=state()
                    if current["status"]=="completed":break
                    if current["status"] in {"dead","pending"}:raise AssertionError(f"Extraction returned {current['status']}: {current['last_error']}")
                    if proc.poll() is not None:raise AssertionError("Scoped processor exited")
                    time.sleep(1)
                assert state()["status"]=="completed",state()
                proc.terminate();proc.wait(timeout=10)
                result=admin.execute("""SELECT r.id,r.owner_id,r.item_id,r.content_version_id,r.input_binding_id,r.provenance_status,
                    length(r.extracted_text) AS chars,p.provider,p.request_record->>'source_url' AS source_url,
                    p.response_record->>'output_sha256'=encode(sha256(convert_to(r.data::text,'UTF8')),'hex') AS hash_matches
                    FROM extraction_results r JOIN provider_execution_evidence p ON p.id=r.provider_evidence_id WHERE r.job_id=%s""",(job_id,)).fetchone()
                assert result and result["chars"]>0 and result["hash_matches"] and result["source_url"]==job["source_url"]
                assert result["owner_id"]==job["owner_id"] and result["item_id"]==job["item_id"] and result["content_version_id"]==job["content_version_id"] and result["input_binding_id"]==job["input_binding_id"]
                assert result["provider"]=="AnyAPI" and result["provenance_status"]=="provider_unverified"
                print(f"Extraction completed: {result['chars']} characters, matching persisted provider output digest",flush=True)
                queued=admin.execute("SELECT id,created_at,status FROM content_derivation_jobs WHERE result_id=%s",(result["id"],)).fetchone()
                assert queued and queued["status"]=="pending"
                derivation_id=queued["id"]
                priority=queued["created_at"]
                admin.execute("UPDATE content_derivation_jobs SET created_at='2000-01-01' WHERE id=%s",(derivation_id,))
                deriv_env=env|{"DERIVATION_DATABASE_URL":deriver,"OPENROUTER_API_KEY":embedding.credential(settings),"EMBEDDING_PROVIDER":embedding.provider,"EMBEDDING_MODEL":embedding.model,"EMBEDDING_DIMENSIONS":str(embedding.dimensions),"EMBEDDING_VERSION":embedding.version}
                print("Automatically enqueued indexing job; starting isolated derivation worker",flush=True)
                worker=subprocess.Popen([sys.executable,"-m","app.services.derivation_worker","--once"],cwd=directory,env=deriv_env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                processes.append(worker)
                assert worker.wait(timeout=300)==0
                done=admin.execute("SELECT status,stage,chunk_set_id,last_error FROM content_derivation_jobs WHERE id=%s",(derivation_id,)).fetchone()
                assert done["status"]=="completed" and done["stage"]=="indexed",done["status"]
                totals=admin.execute("""SELECT count(*) FILTER(WHERE c.kind='child') AS children,
                    count(*) FILTER(WHERE c.kind='parent') AS parents,count(e.chunk_id) AS embeddings,min(vector_dims(e.embedding)) AS dimensions
                    FROM content_chunks c LEFT JOIN chunk_embeddings e ON (e.owner_id,e.chunk_id)=(c.owner_id,c.id)
                    AND (e.provider,e.model,e.dimensions,e.embedding_version)=(%s,%s,%s,%s) WHERE c.chunk_set_id=%s""",(*embedding.key,done["chunk_set_id"])).fetchone()
                assert totals["children"]>0 and totals["children"]==totals["embeddings"] and totals["dimensions"]==embedding.dimensions
                with psycopg.connect(**api_cfg,row_factory=dict_row) as api:
                    api.execute("SELECT set_config('app.auth_subject',%s,true)",(job["user_id"],))
                    rows=api.execute("SELECT status FROM space_item_extraction_states WHERE space_id=%s AND item_id=%s",(job["space_id"],job["item_id"])).fetchall()
                    assert rows==[{"status":"completed"}]
                    searched=retrieval.search(api,job["user_id"],retrieval.SearchRequest(query=job["title"],space_ids=[job["space_id"]],item_id=job["item_id"],limit=3),settings,retrieval.RetrievalConfig.from_settings(settings))
                    assert searched["status"]=="ok" and searched["retrieval_mode"]=="hybrid" and searched["evidence"]
                    assert all(row["item_id"]==job["item_id"] for row in searched["evidence"])
                print(f"PASS: indexed {totals['children']} children, {totals['parents']} parents and {totals['embeddings']} embeddings ({totals['dimensions']} dimensions); authorized hybrid retrieval and Space completion verified",flush=True)
        finally:
            for proc in reversed(processes):
                if proc.poll() is None:proc.terminate();proc.wait(timeout=10)
            if priority is not None and derivation_id is not None:admin.execute("UPDATE content_derivation_jobs SET created_at=%s WHERE id=%s",(priority,derivation_id))
            for role in roles:
                admin.execute("DELETE FROM extraction_lease.processors WHERE login=%s",(role,))
                admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


if __name__=="__main__":
    run(UUID(sys.argv[1]))
