"""Live disposable-branch verification for automatic downstream indexing."""

import os
import secrets
import subprocess
import sys
import statistics
from time import perf_counter
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict,make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.config import get_settings
from app.api.routes import spaces as space_routes
from app.services import spaces,derivation_worker,content_derivation
from app.services.embeddings import EmbeddingConfig,PartialEmbeddingBatch
from app.services.scoped_extraction import claim as extraction_claim,process as extract,query

config = conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_ADMIN"])
assert config["host"].replace("-pooler.",".").split(".")[0] == "ep-frosty-river-bix72k6g"
config["host"] = config["host"].replace("-pooler.",".")
api_config = conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_API"])
assert api_config["host"].replace("-pooler.",".")==config["host"]
api_config["host"]=config["host"]
settings = get_settings()
assert settings.openrouter_api_key and settings.anyapi_api_key
admin = psycopg.connect(**config,autocommit=True,row_factory=dict_row)
roles = []
result_ids = []
extraction_jobs = []


def login(group):
    name = "derive_test_"+uuid4().hex[:12]
    password = secrets.token_urlsafe(32)
    admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(name),sql.Literal(password)))
    roles.append(name)
    admin.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group),sql.Identifier(name)))
    return name,make_conninfo(**(config|{"user":name,"password":password}))


def fixture(dispatcher,processor,processor_name,*,live=False,text=None):
    subject = str(uuid4())
    with admin.transaction():
        admin.execute("select set_config('app.auth_subject',%s,true)",(subject,))
        owner = admin.execute("select register_current_app_user() as id").fetchone()["id"]
        item = admin.execute("""insert into saved_items(user_id,category_id,content_type,title,source_url)
            values(%s,'links','link','Automatic derivation fixture',%s) returning id""",
            (subject,"https://example.com/?derivation="+uuid4().hex)).fetchone()["id"]
        assert admin.execute("select count(*) as n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]==0
        space = spaces.create_space(admin,subject,"Automatic derivation fixture",None)["id"]
        spaces.add_items(admin,space,subject,[item])
        job = admin.execute("update extraction_jobs set processing_mode='scoped' where item_id=%s returning id",(item,)).fetchone()["id"]
        extraction_jobs.append(job)
    assignment = extraction_claim(dispatcher,processor_name)
    assert assignment.job_id==job
    if live:
        extract(processor,assignment,anyapi_key=settings.anyapi_api_key)
    else:
        query(processor,"select extraction_lease.finish_job(%s,%s,%s,%s,%s)",
              (*assignment.params,Jsonb({"markdown":text}),text))
    result = admin.execute("select id from extraction_results where job_id=%s",(job,)).fetchone()["id"]
    result_ids.append(result)
    status = admin.execute("select id,status,stage from content_derivation_jobs where result_id=%s",(result,)).fetchone()
    assert status["status"]=="pending" and status["stage"]=="chunking"
    return subject,owner,item,space,result,status["id"]


def worker_once(dsn,key,*args):
    env = {name:os.environ[name] for name in ("SYSTEMROOT","PATH","TEMP","TMP","WINDIR") if name in os.environ}
    env.update({"DERIVATION_DATABASE_URL":dsn,"OPENROUTER_API_KEY":key,"PYTHONPATH":"."})
    result = subprocess.run([sys.executable,"-m","app.services.derivation_worker","--once",*args],
                            env=env,capture_output=True,text=True,timeout=120)
    if result.returncode:
        raise AssertionError("Derivation subprocess exited unsuccessfully")


def job(job_id):
    return admin.execute("select * from content_derivation_jobs where id=%s",(job_id,)).fetchone()


def denied(dsn,statement,params=()):
    try:
        query(dsn,statement,params)
    except psycopg.errors.InsufficientPrivilege:
        return
    raise AssertionError("Expected permission denial")


try:
    assert admin.execute("""select count(*) as n from content_derivation_jobs
        where status='pending' and available_at<=now() or status='running' and lease_expires_at<=now()""").fetchone()["n"]==0
    _,dispatcher = login("contexo_dispatch_scope")
    processor_name,processor = login("contexo_processor_scope")
    admin.execute("insert into extraction_lease.processors values(%s)",(processor_name,))
    _,a = login("contexo_derivation_scope")
    _,b = login("contexo_derivation_scope")
    for dsn in (a,b):
        denied(dsn,"select * from saved_items limit 1")
        denied(dsn,"select * from content_derivation_jobs limit 1")
        denied(dsn,"select * from content_chunks limit 1")
        denied(dsn,"select * from extraction_lease.claim_jobs('invalid')")
    denied(processor,"select * from extraction_lease.claim_derivation()")

    subject,owner,item,space,result,job_id = fixture(dispatcher,processor,processor_name,live=True)
    normalized = admin.execute("select normalized_content from extraction_results where id=%s",
                               (result,)).fetchone()["normalized_content"]
    assert normalized["owner_id"] == str(owner) and normalized["item_id"] == str(item)
    assert normalized["provenance"]["result_status"] == "provider_unverified"
    assert normalized["provenance"]["provider_evidence_id"]
    assert normalized["blocks"][0]["kind"] == "markdown"
    # Two workers compete for a single automatically dispatched job. Only one
    # can claim it; the expired assignment is then recovered by a real process.
    with ThreadPoolExecutor(2) as pool:
        claims = list(pool.map(derivation_worker.claim,(a,b)))
    assert sum(assignment is not None for assignment in claims)==1
    index = 0 if claims[0] else 1
    assignment = claims[index]
    first,other = (a,b) if index==0 else (b,a)
    assert assignment.job_id==job_id
    denied(other,"select * from extraction_lease.derivation_input(%s,%s,%s)",assignment.params)
    admin.execute("update content_derivation_jobs set lease_expires_at=clock_timestamp()-interval '1 second' where id=%s",(job_id,))
    denied(first,"select extraction_lease.finish_derivation(%s,%s,%s)",assignment.params)
    worker_once(other,settings.openrouter_api_key)
    assert job(job_id)["status"]=="completed" and job(job_id)["stage"]=="indexed" and job(job_id)["attempts"]==2
    set_id = job(job_id)["chunk_set_id"]
    assert admin.execute("""select count(*) as n from content_chunks where chunk_set_id=%s""",(set_id,)).fetchone()["n"]>0
    indexed = admin.execute("""select count(*) as n,min(vector_dims(e.embedding)) as dimensions
        from content_chunks c join chunk_embeddings e on (e.owner_id,e.chunk_id)=(c.owner_id,c.id)
        where c.chunk_set_id=%s and e.model='openai/text-embedding-3-small'""",(set_id,)).fetchone()
    assert indexed["n"]>0 and indexed["dimensions"]==1536
    # The live provider may return a different revision of the public page.
    # Select a lexeme present in the captured content for the index assertion.
    lexeme = admin.execute("""select term from content_chunks
        cross join lateral unnest(tsvector_to_array(to_tsvector('simple',content))) as words(term)
        where chunk_set_id=%s and term ~ '^[a-zA-Z]{3,}$'
        order by ordinal limit 1""",(set_id,)).fetchone()["term"]
    assert admin.execute("""select count(*) as n from content_chunks where chunk_set_id=%s
        and to_tsvector('simple',content) @@ quote_literal(%s::text)::tsquery""",(set_id,lexeme)).fetchone()["n"]>0
    assert admin.execute("""select count(*) as n from content_chunk_sets s
        join extraction_results r on (r.owner_id,r.extraction_id,r.id)=(s.owner_id,s.extraction_id,s.result_id)
        where s.id=%s and r.normalized_content->>'content_version_id'=r.content_version_id::text
          and r.normalized_content->>'input_binding_id'=r.input_binding_id::text""",(set_id,)).fetchone()["n"]==1
    assert admin.execute("""select e.embedding <=> e.embedding as distance from chunk_embeddings e
        join content_chunks c on (e.owner_id,e.chunk_id)=(c.owner_id,c.id) where c.chunk_set_id=%s limit 1""",(set_id,)).fetchone()["distance"]<1e-6
    assert admin.execute("""select count(*) as n from pg_index x join pg_class c on c.oid=x.indexrelid
        where c.relname in ('content_chunks_lexical_idx','chunk_embeddings_cosine_idx','chunk_embeddings_model_idx')
          and x.indisvalid and x.indisready""").fetchone()["n"]==3
    with psycopg.connect(**api_config,row_factory=dict_row) as api:
        api.execute("select set_config('app.auth_subject',%s,true)",(subject,))
        assert api.execute("select status from content_derivation_jobs where id=%s",(job_id,)).fetchone()["status"]=="completed"
        assert api.execute("select normalized_content from extraction_results where id=%s",(result,)).fetchone()
        with patch.object(space_routes,"get_connection",lambda:nullcontext(api)):
            status = space_routes._space_extraction_status(space,subject)["items"][0]
            assert status["indexing_status"]=="completed" and status["indexing_stage"]=="indexed"
            assert "data" not in status and "extracted_text" not in status and "embedding" not in status
        api.execute("select set_config('app.auth_subject',%s,true)",(str(uuid4()),))
        assert api.execute("select id from content_derivation_jobs where id=%s",(job_id,)).fetchone() is None
        assert api.execute("select normalized_content from extraction_results where id=%s",(result,)).fetchone() is None
        assert api.execute("select id from content_chunks where chunk_set_id=%s",(set_id,)).fetchall()==[]
    worker_once(a,settings.openrouter_api_key)
    assert job(job_id)["attempts"]==2
    print("Live URL extraction automatically dispatched, concurrent claim fenced, recovered lease and indexed real OpenRouter vectors")

    alternate = EmbeddingConfig("openrouter","openai/text-embedding-3-large",512,"phase5-live")
    assert admin.execute("select count(*) n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]==1
    with psycopg.connect(**api_config,row_factory=dict_row) as api:
        api.execute("select set_config('app.auth_subject',%s,true)",(subject,))
        assert content_derivation.reembed(api,set_id,api_key=settings.openrouter_api_key,config=alternate)==indexed["n"]
        assert content_derivation.reembed(api,set_id,api_key="unused-key",config=alternate)==0
        vector = api.execute("""select e.embedding::text as vector from chunk_embeddings e
            join content_chunks c on (c.owner_id,c.id)=(e.owner_id,e.chunk_id)
            where c.chunk_set_id=%s and e.model=%s and e.dimensions=%s limit 1""",
                             (set_id,alternate.model,alternate.dimensions)).fetchone()["vector"]
        vector_query="select * from public.space_vector_index(%s,%s,%s,%s,%s,%s,%s::vector,10)"
        assert api.execute(vector_query,(owner,space,*alternate.key,vector)).fetchone()["distance"]<1e-6
        assert api.execute(vector_query,(owner,space,"openai",*alternate.key[1:],vector)).fetchall()==[]
        assert api.execute(vector_query,(owner,uuid4(),*alternate.key,vector)).fetchall()==[]
        try:
            with api.transaction():
                api.execute(vector_query,(owner,space,alternate.provider,alternate.model,1536,alternate.version,vector))
        except psycopg.errors.InvalidParameterValue:
            pass
        else:
            raise AssertionError("Accepted mismatched query dimensions")
        queries = {
            "lexical":("select * from public.space_lexical_index(%s,%s,%s,10)",(owner,space,lexeme)),
            "vector":(vector_query,(owner,space,*alternate.key,vector)),
        }
        for label,(statement,params) in queries.items():
            elapsed=[]
            for _ in range(7):
                start=perf_counter()
                cur=api.execute(statement,params)
                rows=cur.fetchall()
                elapsed.append((perf_counter()-start)*1000)
            assert rows and all(set(row)<={"chunk_id","item_id","distance","score"} for row in rows)
            wire_values=sum(len(cur.pgresult.get_value(i,k) or b"")
                for i in range(cur.pgresult.ntuples) for k in range(cur.pgresult.nfields))
            print(f"Neon {label}: median {statistics.median(elapsed):.1f} ms, {len(rows)} rows, {wire_values} value bytes")
        api.execute("select set_config('app.auth_subject',%s,true)",(str(uuid4()),))
        assert api.execute(vector_query,(owner,space,*alternate.key,vector)).fetchall()==[]
        assert api.execute(*queries["lexical"]).fetchall()==[]
    assert admin.execute("select count(*) n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]==1
    print("Live alternate model and dimension, owner/Space scoping and compact index responses passed")
    sizes=admin.execute("""select c.relname,pg_relation_size(c.oid) as bytes from pg_class c
      where c.relname in ('content_chunks_child_lexical_idx','chunk_embeddings_cosine_idx',
        'chunk_embeddings_configuration_idx','space_extraction_result_scope_idx') order by c.relname""").fetchall()
    print("Neon index sizes:",", ".join(f"{row['relname']}={row['bytes']}" for row in sizes))

    # Force actual provider failure and checkpoint a successful batch, then
    # expire its lease. The replacement must reuse both chunks and vectors.
    synthetic_text = "\n\n".join(f"Section {i}. " + "Index retry fixture information. " * 80
                                   for i in range(20))
    subject,owner,item,space,result,job_id = fixture(dispatcher,processor,processor_name,text=synthetic_text)
    worker_once(a,"invalid-test-key")
    pending = job(job_id)
    assert pending["status"]=="pending" and pending["stage"]=="embedding" and pending["chunk_set_id"]
    set_id = pending["chunk_set_id"]
    assert admin.execute("""select count(*) as n from chunk_embeddings e join content_chunks c on c.id=e.chunk_id
        where c.chunk_set_id=%s""",(set_id,)).fetchone()["n"]==0
    admin.execute("update content_derivation_jobs set available_at=clock_timestamp() where id=%s",(job_id,))
    assignment = derivation_worker.claim(a)
    batch = derivation_worker._batch(a,assignment)
    assert len(batch)==16
    with httpx.Client(timeout=45,trust_env=False) as client:
        vectors = content_derivation._request_embeddings(client,settings.openrouter_api_key,[r[1] for r in batch])
    payload = Jsonb([{"chunk_id":str(row[0]),"embedding":vector} for row,vector in zip(batch,vectors)])
    query(a,"select extraction_lease.store_derivation_embeddings(%s,%s,%s,%s)",(*assignment.params,payload))
    query(a,"select extraction_lease.store_derivation_embeddings(%s,%s,%s,%s)",(*assignment.params,payload))
    first_count = admin.execute("""select count(*) as n from chunk_embeddings e join content_chunks c on c.id=e.chunk_id
        where c.chunk_set_id=%s""",(set_id,)).fetchone()["n"]
    assert first_count==16
    admin.execute("update content_derivation_jobs set lease_expires_at=clock_timestamp()-interval '1 second' where id=%s",(job_id,))
    denied(a,"select extraction_lease.store_derivation_embeddings(%s,%s,%s,%s)",(*assignment.params,payload))
    worker_once(b,settings.openrouter_api_key)
    assert job(job_id)["status"]=="completed" and job(job_id)["chunk_set_id"]==set_id
    chunk_count = admin.execute("select count(*) as n from content_chunks where chunk_set_id=%s and kind='child'",(set_id,)).fetchone()["n"]
    embedding_count = admin.execute("""select count(*) as n from chunk_embeddings e join content_chunks c on c.id=e.chunk_id
        where c.chunk_set_id=%s""",(set_id,)).fetchone()["n"]
    assert embedding_count==chunk_count and chunk_count>16
    parents = admin.execute("""select count(*) as n from content_chunks c
        join content_chunks p on (p.owner_id,p.chunk_set_id,p.id)=(c.owner_id,c.chunk_set_id,c.parent_chunk_id)
        where c.chunk_set_id=%s and p.kind='parent' and c.kind='child'
        and c.token_count<=500 and p.token_count<=1500
        and c.content_sha256=encode(sha256(convert_to(c.content,'UTF8')),'hex')""",(set_id,)).fetchone()["n"]
    assert parents==chunk_count
    assert admin.execute("select count(*) as n from content_chunk_sets where result_id=%s",(result,)).fetchone()["n"]==1
    assert admin.execute("select count(*) as n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]==1
    print("Live provider failure, batch checkpoint/replay, stale embedding write rejection and resumed indexing passed")

    before_ids = admin.execute("select id from content_chunks where chunk_set_id=%s order by ordinal",(set_id,)).fetchall()
    with psycopg.connect(**api_config) as api:
        api.execute("select set_config('app.auth_subject',%s,true)",(str(uuid4()),))
        assert api.execute("select extraction_lease.requeue_hierarchical_derivation(%s)",(result,)).fetchone()==(False,)
        api.execute("select set_config('app.auth_subject',%s,true)",(subject,))
        assert api.execute("select extraction_lease.requeue_hierarchical_derivation(%s)",(result,)).fetchone()==(True,)
        assert api.execute("select extraction_lease.requeue_hierarchical_derivation(%s)",(result,)).fetchone()==(False,)
    worker_once(b,"invalid-key-should-not-be-called")
    assert job(job_id)["status"]=="completed" and job(job_id)["chunk_set_id"]==set_id
    assert admin.execute("select id from content_chunks where chunk_set_id=%s order by ordinal",(set_id,)).fetchall()==before_ids
    assert admin.execute("select count(*) as n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]==1
    print("Stable parent/child identifiers and stored-result rechunk reuse passed")

    subject,owner,item,space,result,job_id = fixture(dispatcher,processor,processor_name,text="Unique phase five deduplication fixture "+uuid4().hex)
    assignment=derivation_worker.claim(a)
    rate_response=httpx.Response(429,headers={"Retry-After":"180"})
    rate_error=httpx.HTTPStatusError("rate limited",request=httpx.Request("POST","https://example.invalid"),response=rate_response)
    with patch.object(derivation_worker,"request_embeddings",side_effect=rate_error):
        derivation_worker.process(a,assignment,api_key="test-key")
    assert admin.execute("""select status,last_error,available_at-updated_at>=interval '179 seconds' as backoff
        from content_derivation_jobs where id=%s""",(job_id,)).fetchone()=={
        "status":"pending","last_error":"embedding_rate_limited","backoff":True}
    admin.execute("update content_derivation_jobs set available_at=now() where id=%s",(job_id,))
    assignment=derivation_worker.claim(a)
    valid_vector=[0.5]+[0.0]*1535
    with patch.object(derivation_worker,"request_embeddings",side_effect=PartialEmbeddingBatch({0:valid_vector})):
        derivation_worker.process(a,assignment,api_key="test-key")
    assert job(job_id)["status"]=="pending"
    admin.execute("update content_derivation_jobs set available_at=now() where id=%s",(job_id,))
    worker_once(b,"invalid-key-checkpoint-must-be-reused")
    assert job(job_id)["status"]=="completed"
    prior_set=job(job_id)["chunk_set_id"]
    with psycopg.connect(**api_config) as api:
        api.execute("select set_config('app.auth_subject',%s,true)",(subject,))
        assert api.execute("select extraction_lease.requeue_hierarchical_derivation(%s)",(result,)).fetchone()==(True,)
    worker_once(b,"invalid-key-identical-content-must-be-reused","--child-tokens","450")
    assert job(job_id)["status"]=="completed" and job(job_id)["chunk_set_id"]!=prior_set
    print("429 Retry-After, partial response checkpoint and same-owner exact-text reuse across chunk sets passed")

    subject,owner,item,space,result,job_id = fixture(dispatcher,processor,processor_name,text="Cancellation fixture")
    assignment = derivation_worker.claim(a)
    with psycopg.connect(**api_config,row_factory=dict_row) as api:
        api.execute("select set_config('app.auth_subject',%s,false)",(subject,))
        spaces.remove_item(api,space,item,subject)
        api.commit()
        assert job(job_id)["status"]=="cancelled"
        denied(a,"select * from extraction_lease.derivation_input(%s,%s,%s)",assignment.params)
        spaces.add_items(api,space,subject,[item])
        api.commit()
    assert job(job_id)["status"]=="pending"
    worker_once(b,settings.openrouter_api_key)
    assert job(job_id)["status"]=="completed"
    print("Last-membership cancellation and automatic downstream requeue on re-add passed")
finally:
    admin.execute("""update content_derivation_jobs set status='cancelled',processor_login=null,
      capability_digest=null,lease_expires_at=null where result_id=any(%s) and status in ('pending','running')""",(result_ids,))
    admin.execute("""update extraction_job_attempts set status='abandoned',lease_token=null,lease_expires_at=null,finished_at=now()
      where job_id=any(%s) and status='running'""",(extraction_jobs,))
    admin.execute("""update extraction_jobs set status='dead',scoped_capability_digest=null,scoped_processor_login=null,
      lease_token=null,lease_expires_at=null where id=any(%s) and status in ('pending','running')""",(extraction_jobs,))
    for role in roles:
        admin.execute("delete from extraction_lease.processors where login=%s",(role,))
        admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
    admin.close()
