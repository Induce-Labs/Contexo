"""Real public URL through authenticated capture, scoped extraction, indexing and MCP."""
import asyncio
from contextlib import ExitStack
import os
import secrets
from threading import Event
from unittest.mock import patch
from uuid import uuid4

import httpx
import httpx2
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict,make_conninfo
from psycopg.rows import dict_row
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from app import main
from app.core import auth
from app.core.config import get_settings
from app.services import derivation_worker, scoped_extraction
from app.services.embeddings import EmbeddingConfig
from app.services.hierarchical_chunking import ChunkConfig
from scripts.verify_phase7_mcp import ISSUER,session,result_data,expect_error


async def run():
    cfg=conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_ADMIN"])
    api_cfg=conninfo_to_dict(os.environ["DATABASE_API_URL"])
    cfg["host"]=cfg["host"].replace("-pooler.",".")
    assert cfg["host"].split(".")[0]=="ep-frosty-river-bix72k6g"
    assert api_cfg["host"].replace("-pooler.",".")==cfg["host"]
    settings=get_settings()
    embedding=EmbeddingConfig.from_settings(settings)
    assert settings.anyapi_api_key and embedding.credential(settings)
    origin=os.environ["CONTEXO_MCP_TEST_ORIGIN"]
    owner,other=str(uuid4()),str(uuid4())
    private=Ed25519PrivateKey.generate()
    headers={"Authorization":"Bearer "+session(private,owner)}
    other_headers={"Authorization":"Bearer "+session(private,other)}
    role_names=[]
    job_id=None
    derivation_id=None
    token_ids=[]
    with psycopg.connect(**cfg,autocommit=True,row_factory=dict_row) as admin:
        def login(group):
            name="vertical_"+uuid4().hex[:12]
            password=secrets.token_urlsafe(32)
            admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(name),sql.Literal(password)))
            role_names.append(name)
            admin.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group),sql.Identifier(name)))
            return name,make_conninfo(**(cfg|{"user":name,"password":password}))
        try:
            _,dispatcher=login("contexo_dispatch_scope")
            processor_name,processor=login("contexo_processor_scope")
            admin.execute("INSERT INTO extraction_lease.processors VALUES(%s)",(processor_name,))
            _,deriver=login("contexo_derivation_scope")
            with ExitStack() as stack:
                stack.enter_context(patch.object(auth,"_auth_origin",return_value=ISSUER))
                stack.enter_context(patch.object(auth,"_public_key_for_token",return_value=private.public_key()))
                stack.enter_context(patch.object(main,"start_worker",return_value=Event()))
                stack.enter_context(patch.object(main,"start_background_sync",return_value=Event()))
                stack.enter_context(patch("app.services.extraction_worker.run_once",return_value=False))
                app=main.create_app()
                async with app.router.lifespan_context(app):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=origin) as api:
                        async def post(path,body,h=headers,status=201):
                            reply=await api.post("/api/v1"+path,headers=h,json=body)
                            assert reply.status_code==status,(path,reply.status_code)
                            return reply.json() if reply.content else None
                        first=(await post("/spaces",{"name":"Real ingestion vertical fixture"}))["id"]
                        second=(await post("/spaces",{"name":"Real ingestion reuse fixture"}))["id"]
                        outside=(await post("/spaces",{"name":"Real ingestion unrelated owner"},other_headers))["id"]
                        assert (await post("/items",{"title":"Vertical captured note","extracted_text":"A synthetic note.","content_type_hint":"text","has_selected_text":True}))["content_type"]=="text"
                        url="https://www.iana.org/domains/reserved"
                        item=await post("/items",{"title":"Vertical IANA public webpage","source_url":url})
                        item_id=item["id"]
                        assert item["content_type"]=="link" and item["source_url"]==url and item["extracted_text"] is None
                        assert admin.execute("SELECT count(*) n FROM extraction_jobs WHERE item_id=%s",(item_id,)).fetchone()["n"]==0
                        assert (await api.get(f"/api/v1/spaces/{first}/extractions",headers=headers)).json()=={"items":[]}
                        await post(f"/spaces/{first}/items",{"item_ids":[item_id]},status=204)
                        job=admin.execute("UPDATE extraction_jobs SET processing_mode='scoped' WHERE item_id=%s RETURNING *",(item_id,)).fetchone()
                        assert job and job["status"]=="pending"
                        job_id=job["id"]
                        assignment=scoped_extraction.claim(dispatcher,processor_name)
                        assert assignment and assignment.job_id==job_id
                        await asyncio.to_thread(scoped_extraction.process,processor,assignment,anyapi_key=settings.anyapi_api_key)
                        result=admin.execute("""SELECT r.*,p.provider,p.request_record,p.response_record,p.request_at,p.response_at,
                            encode(sha256(convert_to(r.data::text,'UTF8')),'hex') AS computed_digest
                            FROM extraction_results r JOIN provider_execution_evidence p ON p.id=r.provider_evidence_id WHERE r.job_id=%s""",(job_id,)).fetchone()
                        assert result and result["provider"]=="AnyAPI" and result["provenance_status"]=="provider_unverified"
                        assert result["request_record"]["source_url"]==url and result["response_record"]["output_sha256"]==result["computed_digest"]
                        assert result["response_at"]>=result["request_at"] and result["normalized_content"]["source"]["original_url"]==url
                        assert str(result["content_version_id"])==result["normalized_content"]["content_version_id"]
                        assert result["owner_id"]==job["owner_id"] and result["input_binding_id"]==job["input_binding_id"]
                        derivation=admin.execute("UPDATE content_derivation_jobs SET created_at='2000-01-01' WHERE result_id=%s RETURNING *",(result["id"],)).fetchone()
                        assert derivation and derivation["status"]=="pending"
                        derivation_id=derivation["id"]
                        assigned=derivation_worker.claim(deriver)
                        assert assigned and assigned.job_id==derivation_id
                        # Small, explicitly versioned test chunks ensure this real page has
                        # parent/child structure even if the source has short sections.
                        await asyncio.to_thread(derivation_worker.process,deriver,assigned,api_key=embedding.credential(settings),config=ChunkConfig(500,100,16),embedding=embedding)
                        done=admin.execute("SELECT * FROM content_derivation_jobs WHERE id=%s",(derivation_id,)).fetchone()
                        assert done["status"]=="completed" and done["stage"]=="indexed"
                        counts=admin.execute("""SELECT count(*) FILTER(WHERE c.kind='child') AS children,
                            count(*) FILTER(WHERE c.kind='parent') AS parents,
                            count(e.chunk_id) AS vectors FROM content_chunks c LEFT JOIN chunk_embeddings e ON (e.owner_id,e.chunk_id)=(c.owner_id,c.id)
                            WHERE c.chunk_set_id=%s""",(done["chunk_set_id"],)).fetchone()
                        assert counts["parents"]>0 and counts["children"]==counts["vectors"]
                        assert admin.execute("""SELECT count(*) n FROM pg_index x JOIN pg_class c ON c.oid=x.indexrelid
                          WHERE c.relname IN ('content_chunks_lexical_idx','chunk_embeddings_cosine_idx') AND x.indisvalid AND x.indisready""").fetchone()["n"]==2
                        status=(await api.get(f"/api/v1/spaces/{first}/extractions",headers=headers)).json()["items"][0]
                        assert status["status"]=="completed" and status["indexing_status"]=="completed"
                        content=(await api.get(f"/api/v1/spaces/{first}/items/{item_id}/extraction/content",headers=headers)).json()
                        assert content["text"]==result["extracted_text"] and content["provenance_warning"]
                        def search_args(space):return {"query":"IANA reserved example domains", "space_ids":[space],"limit":6}
                        searched=await post("/retrieval/search",search_args(first),status=200)
                        evidence=searched["evidence"]
                        assert evidence and all(row["item_id"]==item_id and row["source"]["url"]==url for row in evidence)
                        anchor=evidence[0]
                        context_path=f"/api/v1/retrieval/evidence/{anchor['evidence_id']}/context?space_ids={first}"
                        assert (await api.get(context_path,headers=headers)).json()["context"]
                        assert (await api.get(context_path,headers=other_headers)).status_code==404
                        assert (await api.post("/api/v1/retrieval/search",headers=other_headers,json=search_args(first))).status_code==404
                        token=await post("/mcp-tokens",{"label":"vertical fixture","space_ids":[first,second]})
                        token_ids.append(token["id"])
                        def factory(**kwargs):return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),**kwargs)
                        async with Client(StreamableHttpTransport(origin+"/knowledge/mcp",headers={"Authorization":"Bearer "+token["token"]},httpx_client_factory=factory)) as mcp:
                            names={tool.name for tool in await mcp.list_tools()}
                            assert names=={"list_spaces","search_space_knowledge","get_evidence_context","get_source_details"}
                            mcp_result=result_data(await mcp.call_tool("search_space_knowledge",search_args(first)))
                            assert mcp_result["evidence"][0]["evidence_id"]==anchor["evidence_id"]
                            assert result_data(await mcp.call_tool("get_evidence_context",{"space_ids":[first],"evidence_id":anchor["evidence_id"]}))["context"]
                            await expect_error(mcp,"search_space_knowledge",search_args(outside))
                            await post(f"/spaces/{second}/items",{"item_ids":[item_id]},status=204)
                            second_result=result_data(await mcp.call_tool("search_space_knowledge",search_args(second)))
                            assert second_result["evidence"][0]["evidence_id"]==anchor["evidence_id"]
                            assert (await api.delete(f"/api/v1/spaces/{first}/items/{item_id}",headers=headers)).status_code==204
                            assert result_data(await mcp.call_tool("search_space_knowledge",search_args(first)))["status"]=="no_evidence"
                            assert (await api.get(context_path,headers=headers)).status_code==404
                            assert result_data(await mcp.call_tool("search_space_knowledge",search_args(second)))["evidence"]
                            assert (await api.delete(f"/api/v1/spaces/{second}/items/{item_id}",headers=headers)).status_code==204
                            await post(f"/spaces/{second}/items",{"item_ids":[item_id]},status=204)
                            assert result_data(await mcp.call_tool("search_space_knowledge",search_args(second)))["evidence"][0]["evidence_id"]==anchor["evidence_id"]
                        assert admin.execute("SELECT count(*) n FROM extraction_jobs WHERE item_id=%s",(item_id,)).fetchone()["n"]==1
                        assert admin.execute("SELECT count(*) n FROM extraction_results WHERE item_id=%s",(item_id,)).fetchone()["n"]==1
                        assert admin.execute("SELECT count(*) n FROM content_derivation_jobs WHERE result_id=%s",(result["id"],)).fetchone()["n"]==1
                        print(f"PASS: real IANA webpage {len(content['text'])} chars, {counts['parents']} parents, {counts['children']} child embeddings, authorized API/MCP search, context and identical evidence after membership removal/re-add")
        finally:
            if token_ids:admin.execute("UPDATE mcp_access_tokens SET revoked_at=now() WHERE id=ANY(%s::uuid[])",(token_ids,))
            if derivation_id:admin.execute("UPDATE content_derivation_jobs SET status='cancelled',processor_login=NULL,capability_digest=NULL,lease_expires_at=NULL WHERE id=%s AND status IN ('pending','running')",(derivation_id,))
            if job_id:
                admin.execute("UPDATE extraction_job_attempts SET status='abandoned',lease_token=NULL,lease_expires_at=NULL,finished_at=now() WHERE job_id=%s AND status='running'",(job_id,))
                admin.execute("UPDATE extraction_jobs SET status='dead',scoped_processor_login=NULL,scoped_capability_digest=NULL,lease_expires_at=NULL WHERE id=%s AND status IN ('pending','running')",(job_id,))
            for name in role_names:
                admin.execute("DELETE FROM extraction_lease.processors WHERE login=%s",(name,))
                admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))


if __name__=="__main__":
    asyncio.run(run())
