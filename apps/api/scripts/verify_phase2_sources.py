"""Disposable-branch source adapter integration checks with real providers."""
import os
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict,make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.config import get_settings
from app.services import spaces
from app.services.scoped_extraction import claim,process

config=conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_ADMIN"])
config["host"]=config["host"].replace("-pooler.",".")
assert config["host"].split(".")[0]=="ep-frosty-river-bix72k6g"
api_config=conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_API"])
assert api_config["host"].replace("-pooler.",".")==config["host"]
api_config["host"]=config["host"]
admin=psycopg.connect(**config,autocommit=True,row_factory=dict_row)
roles=[]
jobs=[]
key=get_settings().anyapi_api_key
assert key


def login(group):
    name="phase2_"+uuid4().hex[:12]
    password=secrets.token_urlsafe(32)
    admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(name),sql.Literal(password)))
    roles.append(name)
    admin.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group),sql.Identifier(name)))
    if group=="contexo_processor_scope":
        admin.execute("insert into extraction_lease.processors values(%s)",(name,))
    return name,make_conninfo(**(config|{"user":name,"password":password}))


def fixture(label,url=None,*,text=None):
    subject=str(uuid4())
    with psycopg.connect(**api_config,row_factory=dict_row) as api:
        api.execute("select set_config('app.auth_subject',%s,true)",(subject,))
        api.execute("select register_current_app_user()")
        item=api.execute("""insert into saved_items(user_id,category_id,content_type,title,source_url,extracted_text,metadata)
            values(%s,%s,%s,%s,%s,%s,%s) returning id""",
            (subject,"texts" if text else "links","text" if text else "link",label,url,text,Jsonb({"context":"fixture note"}))).fetchone()["id"]
        assert api.execute("select count(*) n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]==0
        space=spaces.create_space(api,subject,label,None)["id"]
        spaces.add_items(api,space,subject,[item])
        job=api.execute("update extraction_jobs set processing_mode='scoped' where item_id=%s returning id",(item,)).fetchone()["id"]
        jobs.append(job)
        api.commit()
    return subject,item,space,job


def result(job):
    return admin.execute("""select j.status,j.last_error,r.data,r.extracted_text,r.provenance_status
        from extraction_jobs j left join extraction_results r on r.job_id=j.id where j.id=%s""",(job,)).fetchone()


def execute(dispatcher,processors):
    assigned=[]
    for name,dsn in processors:
        assignment=claim(dispatcher,name)
        if assignment:
            assert assignment.job_id in jobs
            assigned.append((dsn,assignment))
    with ThreadPoolExecutor(len(assigned) or 1) as pool:
        futures=[pool.submit(process,dsn,assignment,anyapi_key=key) for dsn,assignment in assigned]
        for f in futures:
            f.result()


try:
    text_only="--text-only" in sys.argv
    _,dispatcher=login("contexo_dispatch_scope")
    processors=[login("contexo_processor_scope") for _ in range(2 if text_only else 6)]
    text="Original pasted note with a durable version."
    subject,item,space,text_job=fixture("Phase 2 pasted text",text=text)
    with psycopg.connect(**api_config,row_factory=dict_row) as api:
        api.execute("select set_config('app.auth_subject',%s,true)",(subject,))
        api.execute("update saved_items set extracted_text='Later revision' where id=%s",(item,))
        revisions=api.execute("select id from extraction_jobs where item_id=%s and id<>%s",(item,text_job)).fetchall()
        jobs.extend(row["id"] for row in revisions)
    webpage=None if text_only else fixture("Phase 2 webpage","https://www.iana.org/domains/reserved")[3]
    social_jobs={} if text_only else {
        "linkedin":fixture("Phase 2 LinkedIn","https://www.linkedin.com/in/satyanadella/")[3],
        "x":fixture("Phase 2 X","https://x.com/NASA")[3],
        "instagram":fixture("Phase 2 Instagram","https://www.instagram.com/nasa/")[3],
    }
    execute(dispatcher,processors)
    captured=result(text_job)
    assert captured["status"]=="completed" and captured["extracted_text"]==text
    assert captured["data"]["source"]["title"]=="Phase 2 pasted text"
    assert captured["data"]["source"]["context"]["context"]=="fixture note"
    assert len(revisions)==1
    revision_job=revisions[0]["id"]
    assert result(revision_job)["extracted_text"]=="Later revision"
    with psycopg.connect(**api_config,row_factory=dict_row) as api:
        api.execute("select set_config('app.auth_subject',%s,true)",(subject,))
        second_space=spaces.create_space(api,subject,"Phase 2 second text Space",None)["id"]
        count=api.execute("select count(*) n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]
        spaces.add_items(api,second_space,subject,[item])
        assert api.execute("select count(*) n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]==count
        spaces.remove_item(api,space,item,subject)
        spaces.remove_item(api,second_space,item,subject)
        count=api.execute("select count(*) n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]
        api.execute("update saved_items set extracted_text='Collection-only revision' where id=%s",(item,))
        assert api.execute("select count(*) n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]==count
        spaces.add_items(api,space,subject,[item])
        added=api.execute("""select id,processing_mode from extraction_jobs where item_id=%s
            and status='pending'""",(item,)).fetchone()
        assert added and added["processing_mode"]=="scoped"
        jobs.append(added["id"])
    print("Pasted text bound to immutable capture version, context retained, no Collection-only job")
    if text_only:
        raise SystemExit(0)
    page=result(webpage)
    if page["status"]=="completed":
        source=page["data"]["source"]
        assert source["title"] and source["canonical_url"] and source["original_url"]
        assert page["extracted_text"] and "example" in page["extracted_text"].lower()
        print("Real webpage extraction and source metadata passed")
    else:
        print("Webpage provider outcome:",page["status"],page["last_error"])
    post_jobs={}
    for platform,job in social_jobs.items():
        row=result(job)
        if row["status"]!="completed":
            print(platform,"profile outcome:",row["status"],row["last_error"])
            continue
        normalized=row["data"].get("normalized_social",{})
        posts=normalized.get("posts",[])
        print(platform,"profile:",bool(normalized.get("profile")),"posts:",len(posts),
              "metrics:",sum(bool(post.get("metrics")) for post in posts),
              "transcript:",sum(bool(post.get("transcript")) for post in posts))
        candidate=next((post["url"] for post in posts if post.get("url") and
            (("linkedin.com/posts/" in post["url"] or "linkedin.com/feed/update/" in post["url"]) if platform=="linkedin" else
             ("/status/" in post["url"]) if platform=="x" else
             ("/p/" in post["url"] or "/reel/" in post["url"]))),None)
        if candidate:
            post_jobs[platform]=fixture("Phase 2 "+platform+" post",candidate)[3]
    if post_jobs:
        execute(dispatcher,processors[:len(post_jobs)])
    for platform,job in post_jobs.items():
        row=result(job)
        if row["status"]=="completed":
            post=row["data"]["normalized_social"]["posts"][0]
            print(platform,"post:",bool(post.get("url")),"author:",bool(post.get("author")),"metrics:",bool(post.get("metrics")))
        else:
            print(platform,"post outcome:",row["status"],row["last_error"])
finally:
    admin.execute("""update content_derivation_jobs set status='cancelled',processor_login=null,capability_digest=null,
        lease_expires_at=null where result_id in (select id from extraction_results where job_id=any(%s))
        and status in ('pending','running')""",(jobs,))
    admin.execute("""update extraction_job_attempts set status='abandoned',lease_token=null,lease_expires_at=null,finished_at=now()
        where job_id=any(%s) and status='running'""",(jobs,))
    admin.execute("""update extraction_jobs set status='dead',scoped_capability_digest=null,scoped_processor_login=null,
        lease_token=null,lease_expires_at=null where id=any(%s) and status in ('pending','running')""",(jobs,))
    for name in roles:
        admin.execute("delete from extraction_lease.processors where login=%s",(name,))
        admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(name)))
    admin.close()
