"""Verify real disposable storage input and scoped document/OCR extraction."""
import hashlib
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict,make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.services import spaces,scoped_extraction
from app.services.extraction_identity import FINGERPRINT_ALGORITHM,input_fingerprint
from app.services.upload_formats import detect_upload_format


def prepare():
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tests"))
    from test_document_extraction import text_pdf,scanned_pdf,_png_text_test,archive
    docx=archive({"[Content_Types].xml":"<Types/>","word/document.xml":'''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Phase 2 DOCX</w:t></w:r></w:p><w:p><w:r><w:t>Stored report.</w:t></w:r></w:p></w:body></w:document>'''})
    fixtures=[("native.pdf",text_pdf(),"Native PDF text"),("scan.pdf",scanned_pdf("SCANNED PAGE"),"SCANNED PAGE"),
              ("report.docx",docx,"Phase 2 DOCX"),("notes.txt",b"Phase 2 TXT\nStored plain text.","Phase 2 TXT"),
              ("label.png",_png_text_test(),"TEST")]
    root=Path(tempfile.mkdtemp(prefix=".contexo-phase2-docs-",dir=Path.cwd()))
    plan=[]
    for filename,raw,expected in fixtures:
        path=root/filename
        path.write_bytes(raw)
        subject=str(uuid4())
        mime=detect_upload_format(filename,raw).mime
        digest=hashlib.sha256(raw).hexdigest()
        plan.append({"path":str(path),"filename":filename,"subject":subject,"mime":mime,
                     "expected":expected,"sha256":digest,"byte_size":len(raw),
                     "object_key":f"{subject}/sha256/{digest}/phase2/content"})
    print(json.dumps(plan))


def verify():
    plan=json.loads(os.environ["CONTEXO_PHASE2_STORAGE_PLAN"])
    cfg=conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_ADMIN"])
    cfg["host"]=cfg["host"].replace("-pooler.",".")
    assert cfg["host"].split(".")[0]=="ep-frosty-river-bix72k6g"
    api_cfg=conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_API"])
    assert api_cfg["host"].replace("-pooler.",".")==cfg["host"]
    api_cfg["host"]=cfg["host"]
    admin=psycopg.connect(**cfg,autocommit=True,row_factory=dict_row)
    roles=[]
    jobs=[]
    bucket="scoped-ingestion-fixtures"

    def login(group):
        name="phase2_doc_"+uuid4().hex[:10]
        password=secrets.token_urlsafe(32)
        admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(name),sql.Literal(password)))
        roles.append(name)
        admin.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group),sql.Identifier(name)))
        if group=="contexo_processor_scope":
            admin.execute("insert into extraction_lease.processors values(%s)",(name,))
        return name,make_conninfo(**(cfg|{"user":name,"password":password}))

    try:
        _,dispatcher=login("contexo_dispatch_scope")
        processor_name,processor=login("contexo_processor_scope")
        _,broker=login("contexo_broker_scope")
        for entry in plan:
            raw=Path(entry["path"]).read_bytes()
            subject=entry["subject"]
            mime=entry["mime"]
            response=httpx.put(entry["put"]["url"],headers=entry["put"]["headers"],content=raw,timeout=45,trust_env=False)
            response.raise_for_status()
            kind="image" if mime.startswith("image/") else "pdf" if mime=="application/pdf" else "file"
            with psycopg.connect(**api_cfg,row_factory=dict_row) as api:
                api.execute("select set_config('app.auth_subject',%s,true)",(subject,))
                api.execute("select register_current_app_user()")
                api.execute("select set_config('app.skip_initial_content_version','true',true)")
                row=api.execute("""insert into saved_items(user_id,category_id,content_type,title)
                    values(%s,%s,%s,%s) returning id""",
                    (subject,"images" if kind=="image" else "pdfs",kind,entry["filename"])).fetchone()
                item=row["id"]
                obj={"ordinal":0,"storage_provider":"neon_object_storage","bucket":bucket,
                     "object_key":entry["object_key"],"mime_type":mime,"byte_size":len(raw),
                     "hash_algorithm":"sha256","content_hash":entry["sha256"],"content_addressed":True}
                fingerprint=input_fingerprint(provenance_status="verified",source_url=None,provider=None,
                    provider_version=None,content_type=kind,objects=[obj])
                manifest={"source_url":None,"content_type":kind,"objects":[obj],
                          "fingerprint_algorithm":FINGERPRINT_ALGORITHM,"input_fingerprint":fingerprint}
                version=api.execute("""select record_verified_uploaded_input(%s,'neon_object_storage',%s,%s,%s,%s,
                    'sha256',%s,%s,%s,%s) as id""",(item,bucket,entry["object_key"],mime,len(raw),entry["sha256"],
                    FINGERPRINT_ALGORITHM,fingerprint,Jsonb(manifest))).fetchone()["id"]
                api.execute("""insert into uploaded_assets(user_id,item_id,content_version_id,storage_key,mime_type,byte_size,metadata)
                    values(%s,%s,%s,%s,%s,%s,%s)""",(subject,item,version,entry["object_key"],mime,len(raw),
                    Jsonb({"original_filename":entry["filename"],"storage_bucket":bucket})))
                assert api.execute("select count(*) n from extraction_jobs where item_id=%s",(item,)).fetchone()["n"]==0
                assert api.execute("select count(*) n from content_versions where item_id=%s",(item,)).fetchone()["n"]==1
                space=spaces.create_space(api,subject,"Phase 2 document fixture",None)["id"]
                spaces.add_items(api,space,subject,[item])
                job=api.execute("update extraction_jobs set processing_mode='scoped' where item_id=%s returning id",(item,)).fetchone()["id"]
                jobs.append(job)
            assignment=scoped_extraction.claim(dispatcher,processor_name)
            assert assignment.job_id==job

            def authorized_download(task, _url):
                # The broker authorization is real. The connector supplies a
                # branch-specific signed URL for the fixture bucket.
                storage=scoped_extraction.query(broker,"select * from extraction_lease.get_storage_input(%s,%s,%s,%s)",
                                                (*task.params,processor_name))
                assert storage[:2]==(bucket,entry["object_key"])
                downloaded=httpx.get(entry["get"]["url"],headers=entry["get"]["headers"],timeout=45,trust_env=False)
                downloaded.raise_for_status()
                assert len(downloaded.content)==storage[4] and hashlib.sha256(downloaded.content).hexdigest()==storage[5]
                return downloaded.content,{"filename":entry["filename"],"mime_type":mime,
                                           "sha256":storage[5],"byte_size":storage[4]}

            with patch.object(scoped_extraction,"download_input",authorized_download):
                scoped_extraction.process(processor,assignment,anyapi_key=None,broker_url="https://fixture-broker.invalid")
            result=admin.execute("select data,extracted_text from extraction_results where job_id=%s",(job,)).fetchone()
            assert result and entry["expected"].casefold() in result["extracted_text"].casefold(),entry["filename"]
            assert result["data"]["document"]["filename"]==entry["filename"]
            assert result["data"]["document"]["metadata"]["input_reference"]["manifest_id"]
            if entry["filename"] in {"scan.pdf","label.png"}:
                assert any(block.get("origin")=="ocr" for block in result["data"]["content"])
            print(entry["filename"],"real storage hash, Space job, scoped result and searchable text passed")
    finally:
        admin.execute("""update content_derivation_jobs set status='cancelled',processor_login=null,capability_digest=null,
            lease_expires_at=null where result_id in (select id from extraction_results where job_id=any(%s))
            and status in ('pending','running')""",(jobs,))
        admin.execute("""update extraction_job_attempts set status='abandoned',lease_token=null,lease_expires_at=null,finished_at=now()
            where job_id=any(%s) and status='running'""",(jobs,))
        admin.execute("""update extraction_jobs set status='dead',scoped_capability_digest=null,scoped_processor_login=null,
            lease_token=null,lease_expires_at=null where id=any(%s) and status in ('pending','running')""",(jobs,))
        for role in roles:
            admin.execute("delete from extraction_lease.processors where login=%s",(role,))
            admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
        admin.close()
        for entry in plan:
            Path(entry["path"]).unlink(missing_ok=True)
        if plan and Path(plan[0]["path"]).parent.is_dir():
            Path(plan[0]["path"]).parent.rmdir()


if __name__=="__main__":
    if "--prepare" in sys.argv:
        prepare()
    else:
        verify()
