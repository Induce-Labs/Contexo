import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from unittest.mock import patch

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app.services.scoped_extraction import Assignment, process
from app.core.config import get_settings
from app.services import spaces

config = conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_ADMIN"])
assert config["host"].split(".")[0].removesuffix("-pooler") == "ep-frosty-river-bix72k6g"
config["host"] = config["host"].replace("-pooler.", ".")
if os.environ.get("CONTEXO_LEASE_TEST_API"):
    api_config = conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_API"])
    assert api_config["host"].replace("-pooler.", ".") == config["host"]
    api_config["host"] = config["host"]
    # The fixture impersonates one subject across transactions, so this
    # harness uses a direct session. Production binds auth per transaction.
    os.environ["CONTEXO_LEASE_TEST_API"] = make_conninfo(**api_config)
admin = psycopg.connect(**config, autocommit=True)
roles = ["lease_dispatch_" + uuid4().hex[:8], "lease_a_" + uuid4().hex[:8], "lease_b_" + uuid4().hex[:8]]
passwords = [secrets.token_urlsafe(36) for _ in roles]
jobs = []
connections = []
restricted_dsns = []
live_url = "https://example.com/?contexo=scoped-ingestion-live-job" if os.environ.get("CONTEXO_LEASE_LIVE_ANYAPI") == "1" else None
source_urls = {}

def query(conn, statement, args=()):
    cur = conn.execute(statement, args)
    return cur.fetchall() if cur.description else None

def denied(conn, statement, args=()):
    try:
        query(conn, statement, args)
    except psycopg.errors.InsufficientPrivilege:
        return
    raise AssertionError("Expected permission denial")

def fixture(marker, mode, *, runtime_url=None, storage_object=None):
    subject = str(uuid4())
    url = runtime_url or (live_url if marker == "owner-b" and live_url else "https://example.invalid/" + marker)
    source_urls[marker] = url
    with admin.transaction():
        query(admin, "select set_config('app.auth_subject',%s,true)", (subject,))
        query(admin, "select register_current_app_user()")
        kind = "document" if storage_object else "webpage"
        category, content_type = ("pdfs", "file") if storage_object else ("links", "link")
        item = query(admin, """insert into saved_items(user_id,category_id,content_type,title,source_url)
          values(%s,%s,%s,%s,%s) returning id""", (subject,category,content_type,marker,url))[0][0]
        if storage_object:
            from psycopg.types.json import Jsonb
            from app.services.extraction_identity import FINGERPRINT_ALGORITHM, input_fingerprint

            bucket, object_key, size, digest = storage_object
            stored = {"ordinal": 0, "storage_provider": "neon_object_storage",
                      "bucket": bucket, "object_key": object_key, "byte_size": size,
                      "mime_type": "text/plain", "hash_algorithm": "sha256",
                      "content_hash": digest, "content_addressed": True}
            fingerprint = input_fingerprint(provenance_status="verified", content_type=content_type,
                                            source_url=url, provider=None, provider_version=None, objects=[stored])
            manifest = {"source_url": url, "content_type": content_type, "objects": [stored],
                        "fingerprint_algorithm": FINGERPRINT_ALGORITHM, "input_fingerprint": fingerprint}
            query(admin, """select record_verified_uploaded_input(%s,'neon_object_storage',%s,%s,
                'text/plain',%s,'sha256',%s,%s,%s,%s)""",
                (item, bucket, object_key, size, digest, FINGERPRINT_ALGORITHM, fingerprint, Jsonb(manifest)))
        if runtime_url or (marker == "owner-b" and live_url):
            assert query(admin, "select count(*) from extraction_jobs where item_id=%s", (item,)) == [(0,)]
            admin.row_factory = dict_row
            try:
                space_id = spaces.create_space(admin, subject, "Scoped URL verification", None)["id"]
                spaces.add_items(admin, space_id, subject, [item])
            finally:
                admin.row_factory = psycopg.rows.tuple_row
            job, owner = query(admin, """update extraction_jobs set processing_mode=%s
               where item_id=%s and status='pending' returning id,owner_id""", (mode,item))[0]
            jobs.append(job)
            return job, owner
        identity = query(admin, """insert into extraction_identities(user_id,source_item_id,source_key,source_url,extraction_type)
          values(%s,%s,%s,%s,%s) returning id""", (subject,item,marker,url,kind))[0][0]
        version, owner = query(admin, "select id,owner_id from content_versions where item_id=%s order by version_no desc limit 1", (item,))[0]
        binding = query(admin, """insert into extraction_input_bindings(extraction_id,item_id,content_version_id,owner_id)
          values(%s,%s,%s,%s) returning id""", (identity,item,version,owner))[0][0]
        query(admin, """insert into item_extraction_heads(owner_id,item_id,extraction_type,recipe_family,desired_binding_id)
          values(%s,%s,%s,%s,%s)""", (owner,item,kind,kind,binding))
        job = query(admin, """insert into extraction_jobs(extraction_id,input_binding_id,item_id,content_version_id,processing_mode,owner_id)
          values(%s,%s,%s,%s,%s,%s) returning id""", (identity,binding,item,version,mode,owner))[0][0]
    jobs.append(job)
    return job, owner


def verify_restricted_non_extraction_workflows(worker):
    """Exercise the existing queue and import/webhook entry points with real DB roles."""
    from contextlib import nullcontext
    from types import SimpleNamespace
    from app.api.routes import import_jobs, provider_webhooks
    from app.services import sync_queue, sync_suggestions
    from app.core.errors import NotFoundError

    api_dsn = os.environ["CONTEXO_LEASE_TEST_API"]
    subject, other_subject = str(uuid4()), str(uuid4())
    channel, secret, resource = uuid4().hex, secrets.token_urlsafe(32), uuid4().hex
    root_id = None
    import_id = None
    try:
        with psycopg.connect(api_dsn,row_factory=dict_row) as api, psycopg.connect(api_dsn,row_factory=dict_row) as other:
            for conn, owner in ((api,subject),(other,other_subject)):
                conn.execute("select set_config('app.auth_subject',%s,false)",(owner,))
                conn.execute("select register_current_app_user()")
                conn.commit()
            account_id = api.execute("""insert into connected_accounts(user_id,provider,status)
                values(%s,'google_drive','connected') returning id""",(subject,)).fetchone()["id"]
            root_id = api.execute("""insert into provider_sync_roots(connected_account_id,root_external_id,
                subscription_id,subscription_secret_hash,subscription_resource_id)
                values(%s,%s,%s,%s,%s) returning id""",
                (account_id,uuid4().hex,channel,provider_webhooks._digest(secret),resource)).fetchone()["id"]
            api.commit()
            assert other.execute("select id from provider_sync_roots where id=%s",(root_id,)).fetchone() is None
            other.commit()
            with patch.object(provider_webhooks,"get_worker_connection",lambda: nullcontext(worker)):
                provider_webhooks._enqueue_matching("google_drive",[(channel,"incorrect",resource)])
                assert query(admin,"select count(*) from provider_sync_jobs where root_id=%s",(root_id,)) == [(0,)]
                provider_webhooks._enqueue_matching("google_drive",[(channel,secret,"incorrect")])
                assert query(admin,"select count(*) from provider_sync_jobs where root_id=%s",(root_id,)) == [(0,)]
                provider_webhooks._enqueue_matching("google_drive",[(channel,secret,resource)])
                provider_webhooks._enqueue_matching("google_drive",[(channel,secret,resource)])
                assert query(admin,"select count(*) from provider_sync_jobs where root_id=%s",(root_id,)) == [(1,)]
            with worker.transaction():
                claimed = sync_queue.claim(worker,providers=("google_drive",))
                assert claimed and claimed["root_id"] == root_id
                assert not sync_queue.complete(worker,job_id=claimed["id"],lease_token=uuid4())
                assert sync_queue.lock_lease(worker,job_id=claimed["id"],lease_token=claimed["lease_token"])
                assert sync_queue.complete(worker,job_id=claimed["id"],lease_token=claimed["lease_token"])

            with patch.object(import_jobs,"get_connection",lambda: nullcontext(api)):
                import_id = import_jobs.enqueue(subject,"notion",[{"id":uuid4().hex,"type":"page","name":"Permission fixture"}])
                assert any(str(row["id"])==import_id for row in import_jobs.list_jobs(SimpleNamespace(user_id=subject))["items"])
                api.commit()
            with patch.object(import_jobs,"get_connection",lambda: nullcontext(other)):
                assert import_jobs.list_jobs(SimpleNamespace(user_id=other_subject))["items"] == []
                try:
                    import_jobs.cancel_job(import_id,SimpleNamespace(user_id=other_subject))
                except NotFoundError:
                    pass
                else:
                    raise AssertionError("Another tenant cancelled an import")
                other.rollback()
            # Exercise the worker claim and tenant-scoped cancellation/finalize paths
            # without sending a synthetic Notion identity to the provider.
            api.execute("update import_jobs set cancel_requested=true where id=%s",(import_id,))
            api.commit()
            with patch.object(import_jobs,"get_worker_connection",lambda: nullcontext(worker)), \
                 patch.object(import_jobs,"get_connection",lambda: nullcontext(api)), \
                 patch.object(sync_suggestions,"baseline_after_import"):
                import_jobs._run(import_id)
            assert query(admin,"select status from import_jobs where id=%s",(import_id,)) == [("cancelled",)]
            print("Restricted API and worker sync, authenticated webhook enqueue, import claim/cancellation and cross-owner denial passed")
    finally:
        if root_id:
            query(admin,"""update provider_sync_jobs set status='dead',lease_token=null,lease_expires_at=null
                where root_id=%s and status in ('pending','running')""",(root_id,))
            query(admin,"update provider_sync_roots set status='paused' where id=%s",(root_id,))
        if import_id:
            query(admin,"update import_jobs set status='cancelled',cancel_requested=true where id=%s and status in ('queued','running')",(import_id,))

try:
    for index, role in enumerate(roles):
        group = "contexo_dispatch_scope" if index == 0 else "contexo_processor_scope"
        query(admin, sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role),sql.Literal(passwords[index])))
        query(admin, sql.SQL("GRANT {} TO {}").format(sql.Identifier(group),sql.Identifier(role)))
        if index:
            query(admin, "INSERT INTO extraction_lease.processors VALUES(%s)", (role,))
        options = config | {"user":role,"password":passwords[index],"host":config["host"].replace(".", "-pooler.",1)}
        connections.append(psycopg.connect(**options,autocommit=True,prepare_threshold=None))
        restricted_dsns.append(make_conninfo(**options))
    d,a,b = connections
    if os.environ.get("CONTEXO_LEASE_RUNTIME") == "1":
        from verify_scoped_runtime import run

        run(admin, config, roles, passwords, fixture, get_settings().anyapi_api_key, jobs)
        raise SystemExit(0)
    for c,role in zip(connections,roles):
        assert query(c,"select session_user,current_user")==[(role,role)]
        for table in ("saved_items","extraction_jobs","input_objects","extraction_results","connected_account_secrets"):
            denied(c, "select * from public."+table+" limit 1")
        denied(c, "update saved_items set title='blocked' where false")
        denied(c, "set role contexo_lease_owner")
        denied(c, "select public.set_owner_id_from_subject()")
    denied(a,"select * from extraction_lease.claim_jobs(%s)",(roles[1],))
    denied(b,"select * from extraction_lease.claim_jobs(%s)",(roles[2],))
    denied(d,"select * from extraction_lease.claim_jobs('contexo_worker')")
    print("Restricted login, tenant table, trigger, role and claim permission checks passed")

    legacy, _ = fixture("legacy", "legacy")
    one, owner_a = fixture("owner-a", "scoped")
    two, owner_b = fixture("owner-b", "scoped")
    assert owner_a != owner_b
    sql_claim = "select * from extraction_lease.claim_jobs(%s)"
    if live_url:
        (ca,) = query(d, sql_claim, (roles[1],))
        (cb,) = query(d, sql_claim, (roles[2],))
    else:
        with psycopg.connect(**(config | {"user":roles[0],"password":passwords[0]}),autocommit=True) as d2:
            with ThreadPoolExecutor(2) as pool:
                claims = [pool.submit(query,c,sql_claim,(login,)) for c,login in [(d,roles[1]),(d2,roles[2])]]
                (ca,), (cb,) = [x.result() for x in claims]
    assert {ca[0],cb[0]} == {one,two}
    assert query(d,sql_claim,(roles[1],)) == []
    print("Two-owner claims and scoped-to-legacy exclusion passed" if live_url
          else "Two-owner concurrent claims and scoped-to-legacy exclusion passed")

    get = "select * from extraction_lease.get_extraction_inputs(%s,%s,%s)"
    progress = "select extraction_lease.update_progress(%s,%s,%s,'extracting_text')"
    renew = "select extraction_lease.renew_job_lease(%s,%s,%s)"
    finish = "select extraction_lease.finish_job(%s,%s,%s,'{}'::jsonb,'fixture result')"
    fail = "select extraction_lease.fail_job(%s,%s,%s,true)"
    xa,xb = ca[:3],cb[:3]
    with ThreadPoolExecutor(2) as pool:
        checks = [pool.submit(query,c,get,x) for c,x in [(a,xa),(b,xb)]]
        assert {f.result()[0][1] for f in checks} == {source_urls["owner-a"],source_urls["owner-b"]}
    for c,own,other in ((a,xa,xb),(b,xb,xa)):
        for op in (get,progress,renew,finish,fail):
            denied(c,op,other)
            denied(c,op,(own[0],own[1],other[2]))
        query(c,progress,own)
        assert query(c,renew,own)[0][0] is not None
    print("Concurrent input reads, progress, renewal and cross-processor capability fencing passed")

    if live_url:
        assert query(b, get, xb)[0][1] == live_url
        process(restricted_dsns[2], Assignment(xb[0], xb[1], bytes(xb[2])),
                anyapi_key=get_settings().anyapi_api_key)
    else:
        with patch("app.services.scoped_extraction._extract",
                   return_value=({"markdown":"Controlled webpage evidence"}, [{"sku":"web.scrape","succeeded":True}])):
            process(restricted_dsns[2], Assignment(xb[0], xb[1], bytes(xb[2])), anyapi_key="controlled")
    result_b, provenance, evidence_id = query(admin, """select id,provenance_status,provider_evidence_id
        from extraction_results where job_id=%s""", (xb[0],))[0]
    assert provenance == "provider_unverified" and evidence_id is not None
    if live_url:
        assert query(admin, """select e.provider='AnyAPI' and e.request_record->>'source_url'=%s
            and e.response_at>=e.request_at and length(e.response_record->>'output_sha256')=64
            and e.response_record->>'output_sha256'=encode(sha256(convert_to(r.data::text,'UTF8')),'hex')
            from extraction_results r join provider_execution_evidence e on e.id=r.provider_evidence_id
            where r.id=%s""", (live_url, result_b)) == [(True,)]
        observed = query(admin, """SELECT j.status,s.status,r.owner_id,r.content_version_id=j.content_version_id,
          r.input_binding_id=j.input_binding_id, e.source_url, r.data
          FROM extraction_jobs j JOIN extraction_results r ON r.job_id=j.id
          JOIN extraction_identities e ON e.id=j.extraction_id
          JOIN space_item_extraction_states s ON (s.owner_id,s.item_id,s.extraction_id)=(j.owner_id,j.item_id,j.extraction_id)
          WHERE j.id=%s""", (xb[0],))[0]
        assert observed[:6] == ("completed","completed",owner_b,True,True,live_url)
        payload = observed[6].get("data", observed[6])
        assert payload["markdown"].strip()
        print("Live AnyAPI Space result and owner/version/binding/source links verified.")

    query(admin,"update extraction_jobs set lease_expires_at=clock_timestamp()-interval '1 second' where id=%s",(xa[0],))
    for op in (get,progress,renew,finish,fail):
        denied(a,op,xa)
    (replacement,) = query(d,sql_claim,(roles[2],))
    xc = replacement[:3]
    assert xc[0] == xa[0] and xc[1] > xa[1] and xc[2] != xa[2]
    denied(b,finish,xa)
    denied(a,finish,xc)
    fail_with_code = "select extraction_lease.fail_job(%s,%s,%s,%s,%s)"
    try:
        query(b,fail_with_code,(*xc,True,"arbitrary_error"))
    except psycopg.errors.InvalidParameterValue:
        pass
    else:
        raise AssertionError("Unvalidated error code was accepted")
    assert query(b,fail_with_code,(*xc,True,"storage_download_failed"))==[("pending",)]
    assert query(admin,"""select j.last_error,e.stage,a.error_code,a.finished_at IS NOT NULL
        from extraction_jobs j join extraction_identities e on e.id=j.extraction_id
        join extraction_job_attempts a on a.job_id=j.id and a.attempt_no=j.attempts
        where j.id=%s""",(xc[0],))==[("storage_download_failed","queued","storage_download_failed",True)]
    assert query(d,sql_claim,(roles[2],))==[]
    query(admin,"update extraction_jobs set available_at=clock_timestamp() where id=%s",(xc[0],))
    (retry,) = query(d,sql_claim,(roles[1],))
    xr = retry[:3]
    denied(a,finish,xc)
    result_a = query(a,finish,xr)[0][0]
    denied(a,finish,xr)
    assert result_a != result_b
    assert query(admin,"select count(*) from extraction_results where job_id=any(%s)",([one,two],))==[(2,)]
    print("Expiry, reclaim, retry, atomic completion and replay rejection passed")

    # A new refresh may fail, but it must leave the prior successful result
    # and the current item head readable. Concurrent enqueue is coalesced.
    refresh_sql = """INSERT INTO extraction_jobs(extraction_id,input_binding_id,item_id,content_version_id,owner_id,processing_mode)
        SELECT extraction_id,input_binding_id,item_id,content_version_id,owner_id,processing_mode
        FROM extraction_jobs WHERE id=%s ON CONFLICT DO NOTHING RETURNING id"""
    with psycopg.connect(**config,autocommit=True) as second_admin:
        with ThreadPoolExecutor(2) as pool:
            enqueues = [pool.submit(query,c,refresh_sql,(xr[0],)) for c in (admin,second_admin)]
            inserted = [row for future in enqueues for row in future.result()]
    assert len(inserted) == 1
    refresh_job = inserted[0][0]
    jobs.append(refresh_job)
    (refresh_assignment,) = query(d,sql_claim,(roles[1],))
    assert refresh_assignment[0] == refresh_job
    assert query(admin,refresh_sql,(xr[0],)) == []
    assert query(a,"select extraction_lease.fail_job(%s,%s,%s,false)",refresh_assignment[:3]) == [("dead",)]
    denied(a,finish,refresh_assignment[:3])
    assert query(admin,"""select h.successful_result_id,e.current_result_id
        from extraction_jobs j join item_extraction_heads h on (h.owner_id,h.item_id)=(j.owner_id,j.item_id)
        join extraction_identities e on e.id=j.extraction_id where j.id=%s""",(refresh_job,)) == [(result_a,result_a)]
    assert query(admin,"select count(*) from extraction_results where job_id=%s",(refresh_job,)) == [(0,)]
    print("Concurrent enqueue, running-job deduplication, failed-refresh retention and stale completion passed")

    if os.environ.get("CONTEXO_LEASE_TEST_API"):
        from types import SimpleNamespace
        from app.api.routes import spaces as space_routes
        route_job, _ = fixture("refresh-route", "scoped", runtime_url="https://example.invalid/" + uuid4().hex)
        (assigned,) = query(d,sql_claim,(roles[1],))
        assert assigned[0] == route_job
        query(a,finish,assigned[:3])
        subject, space_id, item_id = query(admin,"""select i.user_id,s.space_id,i.id
            from extraction_jobs j join saved_items i on i.id=j.item_id
            join space_item_extraction_states s on s.item_id=i.id where j.id=%s""",(route_job,))[0]
        with psycopg.connect(os.environ["CONTEXO_LEASE_TEST_API"],row_factory=dict_row) as api:
            api.execute("select set_config('app.auth_subject',%s,false)",(subject,))
            api.commit()
            user = SimpleNamespace(user_id=subject)
            from contextlib import nullcontext
            with patch.object(space_routes,"get_connection",lambda: nullcontext(api)):
                assert space_routes.refresh_extraction(space_id,item_id,user) == {"status":"pending"}
                assert space_routes.refresh_extraction(space_id,item_id,user) == {"status":"pending"}
                api.commit()
                assert space_routes.get_extraction_content(space_id,item_id,user)["text"] == "fixture result"
                api.commit()

                # A saved item is still needed while any Space contains it.
                second_space = spaces.create_space(api,subject,"Second cancellation Space",None)["id"]
                spaces.add_items(api,second_space,subject,[item_id])
                api.commit()
                assert space_routes.refresh_extraction(space_id,item_id,user) == {"status":"pending"}
                api.commit()
                (cancel_assignment,) = query(d,sql_claim,(roles[1],))
                jobs.append(cancel_assignment[0])
                spaces.remove_item(api,space_id,item_id,subject)
                api.commit()
                assert query(admin,"select status from extraction_jobs where id=%s",(cancel_assignment[0],)) == [("running",)]
                assert query(a,get,cancel_assignment[:3])
                spaces.delete_space(api,second_space,subject)
                api.commit()
                assert query(admin,"""select status,last_error,scoped_capability_digest is null,lease_expires_at is null
                    from extraction_jobs where id=%s""",(cancel_assignment[0],)) == [
                    ("dead","no_space_membership",True,True)]
                assert query(admin,"""select status,error_code,finished_at is not null
                    from extraction_job_attempts where job_id=%s""",(cancel_assignment[0],)) == [
                    ("cancelled","no_space_membership",True)]
                for op in (get,progress,renew,finish,fail):
                    denied(a,op,cancel_assignment[:3])
                assert query(admin,"select count(*) from extraction_results where job_id=%s",(cancel_assignment[0],)) == [(0,)]
                assert query(admin,"select count(*) from extraction_results where job_id=%s",(route_job,)) == [(1,)]
                spaces.add_items(api,space_id,subject,[item_id])
                api.commit()
                assert space_routes.get_extraction_content(space_id,item_id,user)["text"] == "fixture result"
                api.commit()
                assert query(d,sql_claim,(roles[1],)) == []
                print("Last membership cancellation, multiple Spaces, stale worker denial and retained result passed")

                if os.environ.get("CONTEXO_TEST_DERIVATION") == "1":
                    from app.services import content_derivation
                    from app.core.errors import NotFoundError
                    result_id = query(admin,"select id from extraction_results where job_id=%s",(route_job,))[0][0]
                    initial_jobs = query(admin,"select count(*) from extraction_jobs where item_id=%s",(item_id,))
                    first_set = content_derivation.rechunk(api,result_id,max_chars=1600)
                    assert content_derivation.rechunk(api,result_id,max_chars=1600) == first_set
                    second_set = content_derivation.rechunk(api,result_id,max_chars=800)
                    assert second_set != first_set
                    assert query(admin,"select count(*) from content_chunk_sets where result_id=%s",(result_id,)) == [(2,)]
                    key = get_settings().openrouter_api_key
                    assert key, "OpenRouter key required for live derivation test"
                    # Use an invalid token to exercise a real provider failure.
                    import httpx
                    try:
                        content_derivation.reembed(api,first_set,api_key="invalid-test-key")
                    except httpx.HTTPStatusError as exc:
                        assert exc.response.status_code in {401,403}
                    else:
                        raise AssertionError("OpenRouter accepted an invalid test key")
                    assert query(admin,"""select count(*) from chunk_embeddings e join content_chunks c on c.id=e.chunk_id
                        where c.chunk_set_id=%s""",(first_set,)) == [(0,)]
                    assert content_derivation.reembed(api,first_set,api_key=key) == 1
                    assert content_derivation.reembed(api,first_set,api_key=key) == 0
                    assert content_derivation.reembed(api,first_set,api_key=key,embedding_version="openrouter-v2-test") == 1
                    assert query(admin,"""select count(*),min(vector_dims(e.embedding)),max(vector_dims(e.embedding))
                        from chunk_embeddings e join content_chunks c on c.id=e.chunk_id where c.chunk_set_id=%s""",
                        (first_set,)) == [(2,1536,1536)]
                    assert query(admin,"select count(*) from extraction_jobs where item_id=%s",(item_id,)) == initial_jobs
                    with psycopg.connect(os.environ["CONTEXO_LEASE_TEST_API"],row_factory=dict_row) as outsider:
                        outsider.execute("select set_config('app.auth_subject',%s,false)",(str(uuid4()),))
                        outsider.execute("select register_current_app_user()")
                        outsider.commit()
                        assert outsider.execute("select id from content_chunk_sets where id=%s",(first_set,)).fetchone() is None
                        outsider.commit()
                        for operation in (lambda:content_derivation.rechunk(outsider,result_id),
                                          lambda:content_derivation.reembed(outsider,first_set,api_key=key)):
                            try:
                                operation()
                            except NotFoundError:
                                pass
                            else:
                                raise AssertionError("Cross-owner derivation succeeded")
                    print("Live OpenRouter embeddings, independent chunk/model versions, failure retry, reuse and owner isolation passed")
                assert space_routes.refresh_extraction(space_id,item_id,user) == {"status":"pending"}
                (assigned,) = query(d,sql_claim,(roles[2],))
                jobs.append(assigned[0])
                assert assigned[0] != route_job
                process(restricted_dsns[2], Assignment(assigned[0],assigned[1],bytes(assigned[2])),anyapi_key=None)
                assert query(admin,"select status,last_error from extraction_jobs where id=%s",(assigned[0],)) == [
                    ("dead","provider_or_input_unavailable")]
                assert space_routes.get_extraction_content(space_id,item_id,user)["text"] == "fixture result"
        print("Restricted API refresh coalescing and successful-content access during and after failed refresh passed")

        pending_job, _ = fixture("cancel-pending", "scoped", runtime_url="https://example.invalid/" + uuid4().hex)
        subject, space_id, item_id = query(admin,"""select i.user_id,s.space_id,i.id
            from extraction_jobs j join saved_items i on i.id=j.item_id
            join space_item_extraction_states s on s.item_id=i.id where j.id=%s""",(pending_job,))[0]
        with psycopg.connect(os.environ["CONTEXO_LEASE_TEST_API"],row_factory=dict_row) as api:
            api.execute("select set_config('app.auth_subject',%s,false)",(subject,))
            second_space = spaces.create_space(api,subject,"Concurrent removal Space",None)["id"]
            spaces.add_items(api,second_space,subject,[item_id])
            api.commit()

            def remove_membership(target_space):
                with psycopg.connect(os.environ["CONTEXO_LEASE_TEST_API"],row_factory=dict_row) as connection:
                    connection.execute("select set_config('app.auth_subject',%s,false)",(subject,))
                    spaces.remove_item(connection,target_space,item_id,subject)

            with ThreadPoolExecutor(2) as pool:
                list(pool.map(remove_membership,(space_id,second_space)))
            assert query(admin,"select status,last_error from extraction_jobs where id=%s",(pending_job,)) == [
                ("dead","no_space_membership")]
            assert query(d,sql_claim,(roles[1],)) == []
            spaces.add_items(api,space_id,subject,[item_id])
            api.commit()
            (new_job,) = query(d,sql_claim,(roles[1],))
            jobs.append(new_job[0])
            assert new_job[0] != pending_job
            spaces.remove_item(api,space_id,item_id,subject)
            api.commit()
            denied(a,finish,new_job[:3])
        print("Queued cancellation, concurrent last removals and fresh scoped job after re-add passed")

    legacy_login = "lease_legacy_" + uuid4().hex[:8]
    legacy_password = secrets.token_urlsafe(36)
    query(admin, sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(legacy_login),sql.Literal(legacy_password)))
    try:
        query(admin, sql.SQL("GRANT contexo_worker TO {}").format(sql.Identifier(legacy_login)))
        with psycopg.connect(**(config | {"user":legacy_login,"password":legacy_password}),autocommit=True) as worker:
            assert query(worker,"select id from extraction_jobs where id=any(%s)",([legacy,one,two],))==[(legacy,)]
            assert query(worker,"update extraction_jobs set status='running',lease_token=gen_random_uuid(),lease_expires_at=now()+interval '1 minute' where id=%s returning id",(legacy,))==[(legacy,)]
            assert query(worker,"update extraction_jobs set status='completed',lease_token=null,lease_expires_at=null where id=%s returning id",(legacy,))==[(legacy,)]
            if os.environ.get("CONTEXO_LEASE_TEST_API"):
                legacy_cancel, _ = fixture("cancel-legacy", "legacy", runtime_url="https://example.invalid/" + uuid4().hex)
                subject, space_id, item_id = query(admin,"""select i.user_id,s.space_id,i.id
                    from extraction_jobs j join saved_items i on i.id=j.item_id
                    join space_item_extraction_states s on s.item_id=i.id where j.id=%s""",(legacy_cancel,))[0]
                token = uuid4()
                query(worker,"""update extraction_jobs set status='running',attempts=1,
                    lease_token=%s,lease_expires_at=now()+interval '10 minutes' where id=%s""",(token,legacy_cancel))
                query(worker,"""insert into extraction_job_attempts(owner_id,extraction_id,job_id,attempt_no,status,lease_token,lease_expires_at)
                    select owner_id,extraction_id,id,1,'running',lease_token,lease_expires_at from extraction_jobs where id=%s""",
                    (legacy_cancel,))
                with psycopg.connect(os.environ["CONTEXO_LEASE_TEST_API"],row_factory=dict_row) as api:
                    api.execute("select set_config('app.auth_subject',%s,false)",(subject,))
                    spaces.remove_item(api,space_id,item_id,subject)
                assert query(worker,"select status,lease_token from extraction_jobs where id=%s",(legacy_cancel,)) == [("dead",None)]
                assert query(worker,"select status,error_code from extraction_job_attempts where job_id=%s",(legacy_cancel,)) == [
                    ("cancelled","no_space_membership")]
                assert query(worker,"""select id from extraction_jobs where id=%s and status='running' and lease_token=%s""",
                             (legacy_cancel,token)) == []
                print("Legacy running-job cancellation clears its lease and cancels the attempt")
                worker.row_factory = dict_row
                verify_restricted_non_extraction_workflows(worker)
    finally:
        query(admin, sql.SQL("DROP ROLE {}").format(sql.Identifier(legacy_login)))
    print("Legacy RLS exclusion and UUID lease transition passed")
finally:
    for conn in connections:
        conn.close()
    with admin.transaction():
        if query(admin,"select to_regclass('public.content_derivation_jobs')")[0][0]:
            query(admin,"""update content_derivation_jobs set status='cancelled',processor_login=null,
              capability_digest=null,lease_expires_at=null
              where result_id in (select id from extraction_results where job_id=any(%s))
                and status in ('pending','running')""",(jobs,))
        query(admin, """update extraction_job_attempts set status='abandoned',lease_token=null,
          lease_expires_at=null,finished_at=now() where job_id=any(%s) and status='running'""", (jobs,))
        query(admin, """update extraction_jobs set status='dead',scoped_capability_digest=null,
          scoped_processor_login=null,lease_token=null,lease_expires_at=null
          where id=any(%s) and status in ('pending','running')""", (jobs,))
    for role in roles:
        query(admin,"DELETE FROM extraction_lease.processors WHERE login=%s",(role,))
        query(admin,sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
    admin.close()
