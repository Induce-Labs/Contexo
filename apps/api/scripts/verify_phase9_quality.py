"""Repeatable, synthetic disposable-branch retrieval benchmark with actual embeddings."""
import json
import os
import secrets
import select
import socket
import socketserver
import statistics
from threading import Lock, Thread
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.config import get_settings
from app.services import derivation_worker, retrieval, spaces
from app.services.embeddings import EmbeddingConfig, request_embeddings
from app.services.hierarchical_chunking import ChunkConfig, build_chunks


DATA = {
    "audit": ("webpage", "The CEDAR-4827 inventory audit was led by Ada Nguyen on 2025-10-12.", {}),
    "canopy": ("webpage", "Tree canopy shade decreases pavement temperature and protects pedestrians from summer heat.", {}),
    "trial-a": ("webpage", "Riverton battery trial: team A recorded 12 hours of runtime.", {}),
    "trial-b": ("webpage", "Riverton battery trial: team B recorded 8 hours of runtime.", {}),
    "policy-old": ("webpage", "The Harbor policy required a 30-day inspection interval in 2023.", {}),
    "policy-new": ("webpage", "The Harbor policy was revised in 2025 to require a 14-day inspection interval.", {}),
    "handbook": ("document", "Inspect the telemetry before replacing the isolation valve.", {"document":{"filename":"handbook.pdf","title":"handbook"},"content":[
        {"type":"paragraph","page":1,"text":"The pump maintenance manual covers diagnostics. "*240},
        {"type":"paragraph","page":7,"text":"Inspect the telemetry before replacing the isolation valve."}]}),
    "ocr": ("image", "Warehouse label: cabinet serial ZEN-4471.", {"document":{"filename":"label.png"},"content":[
        {"type":"paragraph","page":1,"origin":"ocr","ocr_block":2,"text":"Warehouse label: cabinet serial ZEN-4471."}]}),
    "post": ("social_post", "The trail closure begins on Monday.", {"normalized_social":{"posts":[
        {"id":"trail-post","url":"https://example.invalid/post","text":"The trail closure begins on Monday.","published_at":"2025-10-10","author":{"name":"Rae Bell"},"transcript":{"segments":[{"text":"The alternate trail is Blue Loop.","start":12,"end":18}]}}]}}),
    "profile": ("social_profile", "Mira Sol studies flood resilience.", {"normalized_social":{"profile":{"name":"Mira Sol","handle":"mirasol"},"bio":"Mira Sol studies flood resilience.","posts":[]}}),
}

# Manually labelled source and exact supporting phrase; locator requirements where applicable.
CASES = [
    ("audit identifier", "Who led inventory audit CEDAR-4827?", {"audit":"Ada Nguyen"}, {}),
    ("semantic", "How can pedestrians stay cooler on hot city streets?", {"canopy":"Tree canopy shade"}, {}),
    ("comparison", "Compare Riverton battery trial runtimes for teams A and B", {"trial-a":"12 hours","trial-b":"8 hours"}, {}),
    ("conflict", "How did the Harbor policy inspection interval change?", {"policy-old":"30-day","policy-new":"14-day"}, {}),
    ("current policy", "What is the Harbor policy inspection interval?", {"policy-new":"14-day"}, {"date_from":"2025-01-01"}),
    ("pdf locator", "What should be inspected before replacing the isolation valve?", {"handbook":"Inspect the telemetry"}, {}),
    ("OCR serial", "What is the cabinet serial ZEN-4471?", {"ocr":"ZEN-4471"}, {}),
    ("post", "When does the trail closure begin?", {"post":"Monday"}, {}),
    ("transcript", "What is the alternate trail?", {"post":"Blue Loop"}, {}),
    ("profile", "Who studies flood resilience?", {"profile":"Mira Sol"}, {}),
    ("absent", "Jovian neutrino turbine specifications", {}, {}),
]


def config(name):
    value=conninfo_to_dict(os.environ[name])
    value["host"]=value["host"].replace("-pooler.",".")
    assert value["host"].split(".")[0]=="ep-frosty-river-bix72k6g"
    return value


def measured_embeddings(texts, key, embedding, usage):
    def track(response):
        response.read()
        payload=response.json()
        info=payload.get("usage",{})
        usage["requests"]+=1
        usage["tokens"]+=info.get("total_tokens",info.get("prompt_tokens",0)) or 0
        if info.get("cost") is not None:
            usage["cost_usd"]+=float(info["cost"])
            usage["priced_requests"]+=1
    with httpx.Client(timeout=45,trust_env=False,event_hooks={"response":[track]}) as client:
        return request_embeddings(client,key,texts,embedding)


def review_answers():
    """Generate answers from real retrieved evidence for manual support review."""
    cfg,api_cfg=config("CONTEXO_LEASE_TEST_ADMIN"),config("CONTEXO_LEASE_TEST_API")
    settings=get_settings()
    with psycopg.connect(**cfg,row_factory=dict_row) as admin, psycopg.connect(**api_cfg,row_factory=dict_row) as api:
        space=admin.execute("""SELECT s.id,s.user_id FROM spaces s WHERE s.name='Phase 9 synthetic quality corpus'
            AND (SELECT count(*) FROM space_item_extraction_states m JOIN extraction_identities e ON e.id=m.extraction_id
                JOIN content_derivation_jobs d ON d.result_id=e.current_result_id WHERE m.space_id=s.id AND d.status='completed')=%s
            ORDER BY s.created_at DESC LIMIT 1""",(len(DATA),)).fetchone()
        assert space,"No completed synthetic quality corpus"
        api.execute("SELECT set_config('app.auth_subject',%s,true)",(space["user_id"],))
        with httpx.Client(timeout=60,trust_env=False) as provider:
            for label,question,expected,filters in CASES:
                request=retrieval.SearchRequest(query=question,space_ids=[space["id"]],limit=6,**filters)
                started=perf_counter()
                result=retrieval.search(api,space["user_id"],request,settings,retrieval.RetrievalConfig())
                retrieval_ms=round((perf_counter()-started)*1000)
                evidence=[{"id":str(row["evidence_id"]),"url":row["source"]["url"],"locator":row["locator"],"passage":row["passage"]} for row in result["evidence"]]
                reply=provider.post("https://openrouter.ai/api/v1/chat/completions",headers={"Authorization":f"Bearer {settings.openrouter_api_key}"},json={
                    "model":"openai/gpt-5.4-mini","messages":[{"role":"system","content":"Answer using only supplied evidence. Be concise. Cite evidence IDs and URLs for every asserted fact. If evidence is absent or insufficient, explicitly say so. Do not infer extra facts."},{"role":"user","content":json.dumps({"question":question,"evidence":evidence})}],"max_tokens":500,"reasoning":{"effort":"low"}})
                reply.raise_for_status()
                payload=reply.json()
                answer=payload["choices"][0]["message"]["content"] or ""
                print("Answer review",json.dumps({"case":label,"answer":answer,"expected":expected,"retrieval_ms":retrieval_ms,
                    "context_bytes":len(json.dumps(evidence).encode()),"usage":payload.get("usage",{})}))


def tune_batches():
    """Compare real provider batching and bounded expansion on the same corpus."""
    cfg,api_cfg=config("CONTEXO_LEASE_TEST_ADMIN"),config("CONTEXO_LEASE_TEST_API")
    settings=get_settings()
    embedding=EmbeddingConfig.from_settings(settings)
    key=embedding.credential(settings)
    with psycopg.connect(**cfg,row_factory=dict_row) as admin, psycopg.connect(**api_cfg,row_factory=dict_row) as api:
        space=admin.execute("SELECT id,user_id FROM spaces WHERE name='Phase 9 synthetic quality corpus' ORDER BY created_at DESC LIMIT 1").fetchone()
        rows=admin.execute("""SELECT c.id,c.content,c.parent_chunk_id FROM content_chunks c JOIN content_derivation_jobs d ON d.chunk_set_id=c.chunk_set_id
            JOIN space_saved_items m ON m.item_id=d.item_id WHERE m.space_id=%s AND c.kind='child' AND d.status='completed' ORDER BY c.id""",(space["id"],)).fetchall()
        assert rows
        for batch_size in (1,4,16):
            usage={"requests":0,"tokens":0,"priced_requests":0,"cost_usd":0.0}
            started=perf_counter()
            for i in range(0,len(rows),batch_size):
                measured_embeddings([row["content"] for row in rows[i:i+batch_size]],key,embedding,usage)
            print("Batch tuning",json.dumps({"size":batch_size,"seconds":round(perf_counter()-started,2),**usage}))
        api.execute("SELECT set_config('app.auth_subject',%s,true)",(space["user_id"],))
        anchor=next(row for row in rows if row["parent_chunk_id"])
        for budget in (2000,3500,5000):
            started=perf_counter()
            expanded=retrieval.expand(api,space["user_id"],[space["id"]],anchor["id"],retrieval.RetrievalConfig(expansion_chars=budget))
            assert len(expanded["context"])<=budget and expanded["context"]
            print("Expansion tuning",json.dumps({"budget":budget,"characters":len(expanded["context"]),"truncated":expanded["truncated"],"ms":round((perf_counter()-started)*1000)}))


def measure_transfer():
    """Measure real encrypted PostgreSQL traffic through a loopback TCP relay."""
    cfg,api_cfg=config("CONTEXO_LEASE_TEST_ADMIN"),config("CONTEXO_LEASE_TEST_API")
    settings=get_settings()
    embedding=EmbeddingConfig.from_settings(settings)
    key=embedding.credential(settings)
    with psycopg.connect(**cfg,row_factory=dict_row) as admin:
        space=admin.execute("SELECT id,user_id FROM spaces WHERE name='Phase 9 synthetic quality corpus' ORDER BY created_at DESC LIMIT 1").fetchone()
        item=admin.execute("SELECT item_id FROM space_saved_items WHERE space_id=%s LIMIT 1",(space["id"],)).fetchone()["item_id"]
    usage={"requests":0,"tokens":0,"priced_requests":0,"cost_usd":0.0}
    vectors=measured_embeddings([case[1] for case in CASES],key,embedding,usage)
    counters={"to_neon_bytes":0,"from_neon_bytes":0}
    lock=Lock()

    class Relay(socketserver.BaseRequestHandler):
        def handle(self):
            with socket.create_connection((api_cfg["host"],int(api_cfg.get("port",5432))),timeout=20) as remote:
                remote.settimeout(None)
                while True:
                    readable,_,_=select.select([self.request,remote],[],[],30)
                    if not readable:
                        return
                    for source in readable:
                        data=source.recv(65536)
                        if not data:
                            return
                        outgoing=source is self.request
                        target=remote if outgoing else self.request
                        with lock:
                            counters["to_neon_bytes" if outgoing else "from_neon_bytes"]+=len(data)
                        target.sendall(data)

    with socketserver.ThreadingTCPServer(("127.0.0.1",0),Relay) as relay:
        relay.daemon_threads=True
        thread=Thread(target=relay.serve_forever,daemon=True)
        thread.start()
        try:
            # Keep the original host for libpq's TLS SNI and verification. Only
            # the transport address and port point at the local relay.
            connection=api_cfg|{"hostaddr":"127.0.0.1","port":str(relay.server_address[1])}
            assert connection.get("sslmode") in {"require","verify-ca","verify-full"}
            with psycopg.connect(**connection,row_factory=dict_row) as api:
                api.execute("SELECT set_config('app.auth_subject',%s,true)",(space["user_id"],))
                assert api.pgconn.ssl_in_use
                with lock:
                    baseline=counters.copy()
                for i,(_,question,expected,filters) in enumerate(CASES):
                    request=retrieval.SearchRequest(query=question,space_ids=[space["id"]],limit=6,**filters)
                    with patch.object(retrieval,"_query_vector",return_value=vectors[i]):
                        result=retrieval.search(api,space["user_id"],request,settings,retrieval.RetrievalConfig())
                    assert bool(result["evidence"])==bool(expected)
                with lock:
                    reads=counters.copy()
                api.execute("UPDATE saved_items SET title=title WHERE id=%s RETURNING id",(item,)).fetchone()
                api.rollback()
                with lock:
                    writes=counters.copy()
                print("Neon wire measurement",json.dumps({"searches":len(CASES),"read_workload":{k:reads[k]-baseline[k] for k in reads},
                    "rollback_write_workload":{k:writes[k]-reads[k] for k in writes},"scope":"TLS bytes of isolated restricted connection; excludes billing overhead"}))
        finally:
            relay.shutdown()
            thread.join(timeout=5)


def run():
    cfg,api_cfg=config("CONTEXO_LEASE_TEST_ADMIN"),config("CONTEXO_LEASE_TEST_API")
    settings=get_settings()
    embedding=EmbeddingConfig.from_settings(settings)
    key=embedding.credential(settings)
    assert key
    usage={"requests":0,"tokens":0,"priced_requests":0,"cost_usd":0.0}
    subject=str(uuid4())
    role="quality_"+uuid4().hex[:12]
    password=secrets.token_urlsafe(32)
    refs={}
    with psycopg.connect(**cfg,autocommit=True,row_factory=dict_row) as admin:
        admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role),sql.Literal(password)))
        jobs=[]
        try:
            admin.execute(sql.SQL("GRANT contexo_derivation_scope TO {}").format(sql.Identifier(role)))
            with admin.transaction():
                admin.execute("SELECT set_config('app.auth_subject',%s,true)",(subject,))
                admin.execute("SELECT register_current_app_user()")
                space=spaces.create_space(admin,subject,"Phase 9 synthetic quality corpus",None)["id"]
                for name,(kind,text,extra) in DATA.items():
                    url="https://example.invalid/"+name
                    item=admin.execute("""INSERT INTO saved_items(user_id,category_id,content_type,title,source_url)
                        VALUES(%s,'links','link',%s,%s) RETURNING id""",(subject,name,url)).fetchone()["id"]
                    spaces.add_items(admin,space,subject,[item])
                    job=admin.execute("UPDATE extraction_jobs SET status='completed' WHERE item_id=%s RETURNING *",(item,)).fetchone()
                    admin.execute("UPDATE extraction_identities SET extraction_type=%s WHERE id=%s",(kind,job["extraction_id"]))
                    payload={"source":{"title":name,"original_url":url,"published_at":"2023-01-01" if name=='policy-old' else "2025-10-12"},"markdown":text,**extra}
                    if kind.startswith("social"):
                        payload.pop("source")
                    result=admin.execute("""INSERT INTO extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,
                        provenance_status,outcome,data,extracted_text) VALUES(%s,%s,%s,%s,%s,'legacy_unverified','completed',%s,%s) RETURNING id""",
                        (job["owner_id"],job["extraction_id"],job["input_binding_id"],item,job["content_version_id"],Jsonb(payload),text)).fetchone()["id"]
                    admin.execute("UPDATE extraction_identities SET current_result_id=%s,status='completed' WHERE id=%s",(result,job["extraction_id"]))
                    admin.execute("UPDATE space_item_extraction_states SET status='completed',stage='completed' WHERE extraction_id=%s",(job["extraction_id"],))
                    jid=admin.execute("UPDATE content_derivation_jobs SET created_at='2000-01-01' WHERE result_id=%s RETURNING id",(result,)).fetchone()["id"]
                    jobs.append(jid)
                    refs[name]={"item":item,"result":result,"url":url}
            dsn=make_conninfo(**(cfg|{"user":role,"password":password}))
            timings=[]
            def track_index(client,api_key,texts,config):
                return measured_embeddings(texts,api_key,config,usage)
            with patch.object(derivation_worker,"request_embeddings",side_effect=track_index):
                for _ in jobs:
                    assignment=derivation_worker.claim(dsn)
                    assert assignment and assignment.job_id in jobs,"Unexpected queue assignment"
                    started=perf_counter()
                    derivation_worker.process(dsn,assignment,api_key=key,embedding=embedding)
                    timings.append(perf_counter()-started)
            status=admin.execute("SELECT status,count(*) n FROM content_derivation_jobs WHERE id=ANY(%s) GROUP BY status",(jobs,)).fetchall()
            assert status==[{"status":"completed","n":len(jobs)}],status
            print("Indexing",json.dumps({"jobs":len(jobs),"median_seconds":statistics.median(timings),"failures":0,"embedding_usage":usage.copy()}))
            ids={}
            normalized=[]
            for name,ref in refs.items():
                rows=admin.execute("""SELECT c.id,c.content,c.source_locator,c.kind,c.parent_chunk_id FROM content_chunks c
                  JOIN content_derivation_jobs d ON d.chunk_set_id=c.chunk_set_id WHERE d.result_id=%s""",(ref["result"],)).fetchall()
                ids[name]=rows
                normalized.append(admin.execute("SELECT normalized_content,extracted_text FROM extraction_results WHERE id=%s",(ref["result"],)).fetchone())
            # Tune against reviewed passages, preserving locator and parent bounds.
            for chunk_config in (ChunkConfig(),ChunkConfig(1200,350,48),ChunkConfig(1800,650,80)):
                counts=[build_chunks(row["normalized_content"],row["extracted_text"],chunk_config) for row in normalized]
                assert all(ch["token_count"]<=(chunk_config.child if ch["kind"]=="child" else chunk_config.parent) for group in counts for ch in group)
                print("Chunk configuration",chunk_config.version,"children",sum(ch["kind"]=="child" for group in counts for ch in group))
            with psycopg.connect(**api_cfg,row_factory=dict_row) as api:
                api.execute("SELECT set_config('app.auth_subject',%s,true)",(subject,))
                vectors=measured_embeddings([case[1] for case in CASES],key,embedding,usage)
                totals={}
                for mode in ("lexical","vector","hybrid","hybrid_tuned"):
                    recall=[]; reciprocal=[]; latencies=[]; sizes=[]; citation_matches=0; citation_count=0; empty=None
                    for index,(label,question,expected,filters) in enumerate(CASES):
                        req=retrieval.SearchRequest(query=question,space_ids=[space],limit=6,**filters)
                        cfg_search=retrieval.RetrievalConfig(semantic_threshold=.55) if mode=="hybrid_tuned" else retrieval.RetrievalConfig()
                        def rank(lex,sem,conf):
                            return original_rank([] if mode=="vector" else lex,sem,conf)
                        original_rank=retrieval._rank
                        start=perf_counter()
                        with patch.object(retrieval,"_query_vector",return_value=None if mode=="lexical" else vectors[index]),patch.object(retrieval,"_rank",side_effect=rank):
                            reply=retrieval.search(api,subject,req,settings,cfg_search)
                        latencies.append(perf_counter()-start)
                        sizes.append(len(json.dumps(reply,default=str).encode()))
                        evidence=reply["evidence"]
                        if not expected:
                            empty=not evidence
                            continue
                        relevant={str(row["id"]) for name,phrase in expected.items() for row in ids[name] if row["kind"]=="child" and phrase.casefold() in row["content"].casefold()}
                        assert relevant,(label,"missing expected evidence")
                        hits=[str(row["evidence_id"]) in relevant for row in evidence]
                        recall.append(len({str(row["evidence_id"]) for row in evidence}&relevant)/len(relevant))
                        reciprocal.append(next((1/(i+1) for i,hit in enumerate(hits) if hit),0))
                        for row,hit in zip(evidence,hits):
                            if hit:
                                name=next(n for n,r in refs.items() if r["item"]==row["item_id"])
                                citation_count+=1
                                good=row["source"]["url"]==refs[name]["url"]
                                if label=="pdf locator":good=good and row["locator"].get("page")==7
                                if label=="OCR serial":good=good and any(b.get("origin")=="ocr" for b in row["locator"]["blocks"])
                                if label=="transcript":good=good and any(b.get("origin")=="transcribed" and b.get("start")==12 for b in row["locator"]["blocks"])
                                citation_matches+=bool(good)
                        if mode=="hybrid":
                            print("Case",label,"expected",sorted(relevant),"hits",sum(hits),"of",len(relevant),"acceptable URLs",[refs[n]["url"] for n in expected])
                    totals[mode]={"recall_at_6":round(statistics.mean(recall),3),"mrr":round(statistics.mean(reciprocal),3),"citation_match":f"{citation_matches}/{citation_count}","empty_correct":empty,"median_ms":round(statistics.median(latencies)*1000),"median_response_bytes":statistics.median(sizes)}
                print("Retrieval metrics",json.dumps(totals))
                print("Embedding usage total",json.dumps(usage))
                assert totals["hybrid"]["recall_at_6"]>=.8
                assert totals["hybrid"]["empty_correct"]
        finally:
            if jobs:
                admin.execute("""UPDATE content_derivation_jobs SET status='cancelled',processor_login=NULL,capability_digest=NULL,lease_expires_at=NULL
                    WHERE id=ANY(%s) AND status IN ('pending','running')""",(jobs,))
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


if __name__=="__main__":
    if os.environ.get("CONTEXO_PHASE9_REVIEW_ANSWERS")=="1":
        review_answers()
    elif os.environ.get("CONTEXO_PHASE9_TUNE_BATCHES")=="1":
        tune_batches()
    elif os.environ.get("CONTEXO_PHASE9_MEASURE_TRANSFER")=="1":
        measure_transfer()
    else:
        run()
