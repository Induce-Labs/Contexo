"""Live retrieval evaluation on a labelled synthetic disposable-branch corpus."""
from contextlib import nullcontext
import os
import secrets
import statistics
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict,make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.api.routes import retrieval as routes
from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.services import derivation_worker,retrieval,spaces


def disposable_config(name):
    config=conninfo_to_dict(os.environ[name])
    config["host"]=config["host"].replace("-pooler.",".")
    assert config["host"].split(".")[0]=="ep-frosty-river-bix72k6g"
    return config


settings=get_settings()
embedding=retrieval.EmbeddingConfig.from_settings(settings)
key=embedding.credential(settings)
assert key
cfg=disposable_config("CONTEXO_LEASE_TEST_ADMIN")
api_cfg=disposable_config("CONTEXO_LEASE_TEST_API")
assert cfg["host"]==api_cfg["host"]
owner=str(uuid4())
stranger=str(uuid4())
role="retrieval_fixture_"+uuid4().hex[:12]
password=secrets.token_urlsafe(32)
items={}
result_ids=[]
job_ids=[]


def create_space(conn,subject,title):
    conn.execute("select set_config('app.auth_subject',%s,true)",(subject,))
    conn.execute("select register_current_app_user()")
    return spaces.create_space(conn,subject,title,None)["id"]


def fixture(conn,space,label,body,*,published="2025-10-12"):
    url=f"https://example.invalid/{label}/{uuid4().hex}"
    item=conn.execute("""insert into saved_items(user_id,category_id,content_type,title,source_url)
        values(%s,'links','link',%s,%s) returning id""",(owner,label,url)).fetchone()["id"]
    spaces.add_items(conn,space,owner,[item])
    job=conn.execute("""update extraction_jobs set status='completed' where item_id=%s
        returning id,owner_id,extraction_id,input_binding_id,content_version_id""",(item,)).fetchone()
    job_ids.append(job["id"])
    source={"title":label,"original_url":url,"author":"Fixture Author","published_at":published}
    result=conn.execute("""insert into extraction_results(owner_id,extraction_id,input_binding_id,item_id,
       content_version_id,provenance_status,outcome,data,extracted_text)
       values(%s,%s,%s,%s,%s,'legacy_unverified','completed',%s,%s) returning id""",
       (job["owner_id"],job["extraction_id"],job["input_binding_id"],item,job["content_version_id"],
        Jsonb({"source":source,"markdown":body}),body)).fetchone()["id"]
    conn.execute("update extraction_identities set current_result_id=%s,status='completed' where id=%s",
                 (result,job["extraction_id"]))
    result_ids.append(result)
    items[label]=(item,url)


def denied(call):
    try:
        call()
    except NotFoundError:
        return
    raise AssertionError("Unauthorized operation succeeded")


with psycopg.connect(**cfg,autocommit=True,row_factory=dict_row) as admin:
    admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role),sql.Literal(password)))
    try:
        admin.execute(sql.SQL("GRANT contexo_derivation_scope TO {}").format(sql.Identifier(role)))
        with admin.transaction():
            private=create_space(admin,stranger,"Retrieval fixture other owner")
            space=create_space(admin,owner,"Retrieval fixture evaluation")
            other=create_space(admin,owner,"Retrieval fixture separate Space")
            fixture(admin,space,"cedar","# Cedar Storage Audit\n\nThe exact inventory identifier is CEDAR-4827. The audit lead is Ada Nguyen.")
            fixture(admin,space,"canopy","# Cooling streets\n\nUrban tree canopies lower pavement temperature and provide shade on sidewalks during summer.")
            fixture(admin,space,"trial-a","# Riverton battery trial\n\nSensor team A measured a Riverton battery runtime of 12 hours.")
            fixture(admin,space,"trial-b","# Riverton battery trial\n\nSensor team B measured a Riverton battery runtime of 8 hours.")
            fixture(admin,space,"long","# Maintenance procedure\n\n"+"\n\n".join(
                (f"Maintenance procedure step {n}. "+"Inspect the telemetry before replacing the valve. "*50)
                for n in range(8)))
            fixture(admin,other,"hidden","# Private scope\n\nSecret alternate inventory identifier VOID-9981.")
        dsn=make_conninfo(**(cfg|{"user":role,"password":password}))
        for _ in result_ids:
            assert derivation_worker.run_once(dsn,key,embedding=embedding)
        indexed=admin.execute("""select count(*) n from content_derivation_jobs
            where result_id=any(%s) and status='completed'""",(result_ids,)).fetchone()["n"]
        assert indexed==len(result_ids)

        with psycopg.connect(**api_cfg,row_factory=dict_row) as api:
            api.execute("select set_config('app.auth_subject',%s,true)",(owner,))
            user=SimpleNamespace(user_id=owner)
            with patch.object(routes,"get_connection",lambda:nullcontext(api)):
                corpus=[
                    ("CEDAR-4827 Ada Nguyen",{"cedar"}),
                    ("How can pedestrians be kept cooler on hot streets?",{"canopy"}),
                    ("Compare the outcomes reported by both teams in the Riverton battery trial",{"trial-a","trial-b"}),
                    ("telemetry before replacing the valve",{"long"}),
                    ("What reduces heat exposure for pedestrians in a city?",{"canopy"}),
                ]
                recalls,lexical_recalls,times=[],[],[]
                cached={}
                for prompt,expected in corpus:
                    start=perf_counter()
                    response=routes.search(retrieval.SearchRequest(query=prompt,space_ids=[space],limit=3),user)
                    times.append((perf_counter()-start)*1000)
                    assert response["retrieval_mode"]=="hybrid",prompt
                    hits={hit["source"]["title"] for hit in response["evidence"]}
                    recalls.append(len(expected&hits)/len(expected))
                    assert expected<=hits,(prompt,hits)
                    cached[prompt]=response
                    with patch.object(retrieval,"_query_vector",return_value=None):
                        baseline=routes.search(retrieval.SearchRequest(query=prompt,space_ids=[space],limit=3),user)
                    assert baseline["retrieval_mode"]=="lexical"
                    lexical_hits={entry["source"]["title"] for entry in baseline["evidence"]}
                    lexical_recalls.append(len(expected&lexical_hits)/len(expected))
                paraphrase_hits=cached[corpus[-1][0]]["evidence"]
                assert any(e["source"]["title"]=="canopy" and e["match_signals"]==["semantic"]
                           for e in paraphrase_hits)
                assert lexical_recalls[-1]==0
                comparisons=cached[corpus[2][0]]
                assert comparisons["coverage"]["sources"]>=2
                assert any("12 hours" in hit["passage"] for hit in comparisons["evidence"])
                assert any("8 hours" in hit["passage"] for hit in comparisons["evidence"])
                anchor=cached[corpus[3][0]]["evidence"][0]
                assert anchor["source"]["author"]=="Fixture Author"
                assert anchor["source"]["published_at"]=="2025-10-12"
                assert anchor["evidence_kind"]=="source_passage"
                parent=routes.context(anchor["evidence_id"],[space],"parent",user)
                assert len(parent["context"])<=3500 and len(parent["context"])>=len(anchor["passage"])
                neighbors=routes.context(anchor["evidence_id"],[space],"neighbors",user)["neighbors"]
                assert neighbors and all(len(n["passage"])<=1750 for n in neighbors)
                assert routes.source(anchor["item_id"],[space],user)["source"]["title"]=="long"
                for forbidden in ([private],[space,private]):
                    denied(lambda:routes.search(retrieval.SearchRequest(query="CEDAR",space_ids=forbidden),user))
                denied(lambda:routes.context(anchor["evidence_id"],[other],"parent",user))
                denied(lambda:routes.source(anchor["item_id"],[other],user))
                no_match=routes.search(retrieval.SearchRequest(query="Jovian neutrino turbine specifications",space_ids=[space]),user)
                assert no_match["status"]=="no_evidence" and no_match["evidence"]==[]
                target=routes.search(retrieval.SearchRequest(query="battery runtime",space_ids=[space],
                    source_type="webpage",content_type="link",item_id=items["trial-a"][0],
                    source_url=items["trial-a"][1],date_from="2025-10-12",date_to="2025-10-12"),user)
                assert {e["source"]["title"] for e in target["evidence"]}=={"trial-a"}
                assert routes.search(retrieval.SearchRequest(query="battery runtime",space_ids=[space],
                    date_to="2000-01-01"),user)["status"]=="no_evidence"
                again=routes.search(retrieval.SearchRequest(query=corpus[0][0],space_ids=[space],limit=3),user)
                assert [e["evidence_id"] for e in again["evidence"]]==[e["evidence_id"] for e in cached[corpus[0][0]]["evidence"]]
                api.execute("select set_config('app.auth_subject',%s,true)",(stranger,))
                denied(lambda:routes.context(anchor["evidence_id"],[space],"parent",SimpleNamespace(user_id=stranger)))
        print(f"Live synthetic evaluation: hybrid Recall@3={statistics.mean(recalls):.2f}, "
              f"lexical Recall@3={statistics.mean(lexical_recalls):.2f}, "
              f"median search including embedding={statistics.median(times):.0f} ms")
        print("Contradictory evidence, source filters, citations, parent/neighbor budgets, empty results and Space isolation passed")
    finally:
        admin.execute("""update content_derivation_jobs set status='cancelled',processor_login=null,
            capability_digest=null,lease_expires_at=null where result_id=any(%s) and status in ('pending','running')""",(result_ids,))
        admin.execute("update extraction_jobs set status='dead' where id=any(%s) and status='pending'",(job_ids,))
        admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
