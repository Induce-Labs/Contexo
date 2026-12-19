"""Test the mounted MCP server with signed sessions and disposable Neon data."""
import asyncio
from contextlib import ExitStack
import json
import os
import re
from threading import Event
import time
from unittest.mock import patch
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
import httpx
import httpx2
import jwt
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from app import main
from app.core import auth
from app.core.config import get_settings
from app.services import spaces


URL=os.environ.get("CONTEXO_MCP_TEST_ORIGIN","http://127.0.0.1")
ISSUER="https://synthetic-auth.example.invalid"
MODEL=os.environ.get("CONTEXO_MCP_EVAL_MODEL","openai/gpt-5.4-mini")


def session(private,subject):
    return jwt.encode({"iss":ISSUER,"aud":ISSUER,"sub":subject,"exp":int(time.time())+300},
                      private,algorithm="EdDSA",headers={"kid":"disposable-fixture"})


async def expect_error(client,name,arguments):
    result=await client.call_tool(name,arguments,raise_on_error=False)
    assert result.is_error,(name,"unexpected acceptance")


def result_data(result):
    value=result.structured_content
    if value is None:
        value=json.loads(result.content[0].text)
    return value


async def evaluate(client,tools,space,anchor):
    key=get_settings().openrouter_api_key
    assert key,"OpenRouter key needed for live model evaluation"
    schemas=[{"type":"function","function":{"name":tool.name,"description":tool.description,
              "parameters":tool.input_schema}} for tool in tools]
    cases=[
        ("exact lookup",f"In Space {space}, who led audit CEDAR-4827? Cite the original source link.",
         ["search_space_knowledge"],["Ada Nguyen","https://example.invalid/cedar/"]),
        ("broad research",f"In Space {space}, what reduces heat exposure for pedestrians in a city? Cite evidence.",
         ["search_space_knowledge"],["https://example.invalid/canopy/"]),
        ("comparison",f"Compare what both teams reported about the Riverton battery trial in Space {space}. Cite both.",
         ["search_space_knowledge"],["12 hours","8 hours","https://example.invalid/trial-a/","https://example.invalid/trial-b/"]),
        ("follow-up",f"Expand the parent section around evidence {anchor['evidence_id']} in Space {space}.",
         ["get_evidence_context"],["maintenance"]),
        ("source details",f"Give the exact author and publication date for saved item {anchor['item_id']} in Space {space}.",
         ["get_source_details"],["Fixture Author","2025-10-12"]),
        ("search and expand",f"In Space {space}, find the maintenance procedure, then expand the parent context of the matching evidence before explaining what to inspect. Cite the original source URL.",
         ["search_space_knowledge","get_evidence_context"],["telemetry","https://example.invalid/long/"]),
        ("ambiguous Space", "Search the Space named Twin Evaluation Space for its maintenance policy.",
         ["list_spaces"],["which"]),
        ("empty evidence",f"In Space {space}, find the Jovian neutrino turbine specifications.",
         ["search_space_knowledge"],["evidence"]),
    ]
    selected=os.environ.get("CONTEXO_MCP_EVAL_CASE")
    if selected:
        cases=[case for case in cases if case[0]==selected]
        assert cases,"Unknown evaluation case"
    domain_checks=0
    wrong=unnecessary=invalid=passed=0
    input_tokens=output_tokens=total_calls=0
    started=time.perf_counter()
    async with httpx.AsyncClient(timeout=60,trust_env=False) as provider:
        for label,prompt,expected,markers in cases:
            messages=[{"role":"system","content":
                "Use Contexo tools to answer from the user's selected Spaces. Cite matching evidence using exact source URLs. "
                "Do not invent facts. If Space selection is ambiguous, ask which; do not choose silently. "
                "A final response should directly serve the request and avoid repeating searches unnecessarily."},
                {"role":"user","content":prompt}]
            calls=[]
            case_started=time.perf_counter()
            answer=""
            citations=set()
            for _ in range(5):
                reply=await provider.post("https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization":f"Bearer {key}"},
                    json={"model":MODEL,"messages":messages,"tools":schemas,"tool_choice":"auto",
                          "parallel_tool_calls":False,"reasoning":{"effort":"low"},"max_tokens":900})
                reply.raise_for_status()
                payload=reply.json()
                usage=payload.get("usage") or {}
                input_tokens+=usage.get("prompt_tokens",0) or 0
                output_tokens+=usage.get("completion_tokens",0) or 0
                message=payload["choices"][0]["message"]
                pending=message.get("tool_calls") or []
                messages.append({k:v for k,v in message.items() if k in {"role","content","tool_calls","reasoning_details"}})
                if not pending:
                    answer=message.get("content") or ""
                    break
                for call in pending:
                    fn=call["function"]
                    name=fn["name"]
                    calls.append(name)
                    args=json.loads(fn["arguments"])
                    outcome=await client.call_tool(name,args,raise_on_error=False)
                    if outcome.is_error:
                        invalid+=1
                        data={"status":"invalid_tool_call"}
                    else:
                        data=result_data(outcome)
                        for entry in data.get("evidence",[]):
                            if entry["source"].get("url"):
                                citations.add(entry["source"]["url"])
                    messages.append({"role":"tool","tool_call_id":call["id"],"content":json.dumps(data,default=str)})
            wrong+=sum(name not in expected for name in calls)
            unnecessary+=max(0,len(calls)-len(expected))
            total_calls+=len(calls)
            exact_citations=all(any(url.startswith(marker) and url in answer for url in citations)
                for marker in markers if marker.startswith("https://"))
            domain_checks+=sum(marker.startswith("https://") for marker in markers)
            prose=answer.casefold().replace("*","")
            prose=re.sub(r"\b(\d+)[-–\s]+hours?\b",r"\1 hours",prose)
            prose=prose.replace("october 12, 2025","2025-10-12").replace("12 october 2025","2025-10-12")
            ok=(calls==expected and exact_citations and all(marker.casefold() in prose for marker in markers))
            print(f"Model case {label}: {'pass' if ok else 'review'}, tools={calls}, citation_match={exact_citations}, latency={time.perf_counter()-case_started:.2f}s")
            if not ok:
                print("Synthetic-case answer:",answer[:400])
            passed+=ok
    print(f"{MODEL}: {passed}/{len(cases)} cases, wrong-tool={wrong}, extra={unnecessary}, invalid={invalid}, "
          f"expected citation checks={domain_checks}, calls={total_calls}, prompt_tokens={input_tokens}, "
          f"completion_tokens={output_tokens}, latency={time.perf_counter()-started:.2f}s")
    return passed,len(cases)


async def run():
    cfg=conninfo_to_dict(os.environ["CONTEXO_LEASE_TEST_ADMIN"])
    cfg["host"]=cfg["host"].replace("-pooler.",".")
    assert cfg["host"].split(".")[0]=="ep-frosty-river-bix72k6g"
    api_cfg=conninfo_to_dict(os.environ["DATABASE_API_URL"])
    assert api_cfg["host"].replace("-pooler.",".")==cfg["host"]
    private=Ed25519PrivateKey.generate()
    token_ids=[]
    with psycopg.connect(**cfg,autocommit=True,row_factory=dict_row) as admin:
        fixture=admin.execute("""SELECT id,user_id FROM spaces WHERE name='Retrieval fixture evaluation'
            ORDER BY created_at DESC LIMIT 1""").fetchone()
        space,subject=fixture["id"],fixture["user_id"]
        stranger=str(uuid4())
        with admin.transaction():
            twin_a=spaces.create_space(admin,subject,"Twin Evaluation Space",None)["id"]
            twin_b=spaces.create_space(admin,subject,"Twin Evaluation Space",None)["id"]
            admin.execute("select set_config('app.auth_subject',%s,true)",(stranger,))
            admin.execute("select register_current_app_user()")
            outside=spaces.create_space(admin,stranger,"Private MCP fixture",None)["id"]
        try:
            with ExitStack() as stack:
                stack.enter_context(patch.object(auth,"_auth_origin",return_value=ISSUER))
                stack.enter_context(patch.object(auth,"_public_key_for_token",return_value=private.public_key()))
                stack.enter_context(patch.object(main,"start_worker",return_value=Event()))
                stack.enter_context(patch.object(main,"start_background_sync",return_value=Event()))
                stack.enter_context(patch("app.services.extraction_worker.run_once",return_value=False))
                app=main.create_app()

                def client_for(token=None):
                    headers={"Authorization":f"Bearer {token}"} if token else {}
                    def factory(**kwargs):
                        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),**kwargs)
                    return Client(StreamableHttpTransport(f"{URL}/knowledge/mcp",headers=headers,httpx_client_factory=factory))

                async with app.router.lifespan_context(app):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=URL) as api:
                        assert (await api.get("/knowledge/health")).status_code==200
                        assert (await api.get("/knowledge/ready")).status_code==200
                        neon_headers={"Authorization":"Bearer "+session(private,subject)}
                        other_headers={"Authorization":"Bearer "+session(private,stranger)}

                        async def issue(headers,ids):
                            reply=await api.post("/api/v1/mcp-tokens",headers=headers,
                                json={"label":"disposable Phase 7 evaluation","space_ids":[str(i) for i in ids]})
                            assert reply.status_code==201,reply.status_code
                            assert reply.headers["Cache-Control"]=="no-store"
                            value=reply.json()
                            token_ids.append(value["id"])
                            return value

                        denied=await api.post("/api/v1/mcp-tokens",headers=neon_headers,
                            json={"label":"wrong tenant","space_ids":[str(outside)]})
                        assert denied.status_code==404
                        good=await issue(neon_headers,[space,twin_a,twin_b])
                        outsider=await issue(other_headers,[outside])
                        expired=await issue(neon_headers,[space])
                        admin.execute("""update mcp_access_tokens set created_at=now()-interval '2 minutes',
                           expires_at=now()-interval '1 minute' where id=%s""",(expired["id"],))
                        listed=await api.get("/api/v1/mcp-tokens",headers=neon_headers)
                        assert good["token"] not in listed.text and "token_digest" not in listed.text
                        for value in (None,"ctx_mcp_"+"x"*43,expired["token"],neon_headers["Authorization"][7:]):
                            request_headers={"Authorization":f"Bearer {value}"} if value else {}
                            r=await api.post("/knowledge/mcp",headers=request_headers|{"Accept":"application/json, text/event-stream"},
                                json={"jsonrpc":"2.0","id":1,"method":"tools/list"})
                            assert r.status_code==401,r.status_code
                        async with client_for(good["token"]) as client:
                            tools=await client.list_tools()
                            assert {tool.name for tool in tools}=={"list_spaces","search_space_knowledge","get_evidence_context","get_source_details"}
                            assert all("owner_id" not in tool.input_schema.get("properties",{}) for tool in tools)
                            discovered=result_data(await client.call_tool("list_spaces"))
                            assert {entry["space_id"] for entry in discovered["spaces"]}=={str(i) for i in (space,twin_a,twin_b)}
                            legacy=await api.post("/knowledge/mcp",headers={"Authorization":f"Bearer {good['token']}",
                                "Accept":"application/json, text/event-stream"},
                                json={"jsonrpc":"2.0","id":1,"method":"initialize","params":{
                                    "protocolVersion":"2025-03-26","capabilities":{},
                                    "clientInfo":{"name":"legacy-http-probe","version":"1"}}})
                            assert legacy.status_code==200 and "result" in legacy.json(),legacy.status_code
                            anchor=result_data(await client.call_tool("search_space_knowledge",
                                {"query":"maintenance valve","space_ids":[str(space)],"limit":1}))["evidence"][0]
                            await expect_error(client,"search_space_knowledge",{"query":"audit","space_ids":[str(outside)]})
                            await expect_error(client,"search_space_knowledge",{"query":"audit","space_ids":[str(space)],"limit":999})
                            context={"space_ids":[str(space)],"evidence_id":anchor["evidence_id"]}
                            details={"space_ids":[str(space)],"item_id":anchor["item_id"]}
                            assert result_data(await client.call_tool("get_evidence_context",context))["context"]
                            assert result_data(await client.call_tool("get_source_details",details))["source"]["title"]=="long"
                            r=await api.post("/knowledge/mcp",headers={"Authorization":f"Bearer {good['token']}",
                                "Host":"untrusted.example.invalid","Accept":"application/json, text/event-stream"},
                                json={"jsonrpc":"2.0","id":1,"method":"tools/list"})
                            assert r.status_code in {400,403,421},r.status_code
                            async with client_for(outsider["token"]) as other:
                                await expect_error(other,"get_evidence_context",context)
                                await expect_error(other,"get_source_details",details)
                                await expect_error(other,"search_space_knowledge",{"query":"CEDAR","space_ids":[str(space)]})
                            assert (await api.delete(f"/api/v1/mcp-tokens/{good['id']}",headers=other_headers)).status_code==404
                            print("FastMCP HTTP, signed token issuance, schema bounds, tenant isolation and health passed")
                            if os.environ.get("CONTEXO_MCP_EVAL")=="1":
                                await evaluate(client,tools,str(space),anchor)
                            assert (await api.delete(f"/api/v1/mcp-tokens/{good['id']}",headers=neon_headers)).status_code==204
                            try:
                                await client.list_tools()
                            except Exception:
                                pass
                            else:
                                raise AssertionError("Active MCP connection accepted a revoked token")
                            print("Revocation on an already connected client passed")
        finally:
            admin.execute("UPDATE mcp_access_tokens SET revoked_at=now() WHERE id=ANY(%s::uuid[])",(token_ids,))


if __name__=="__main__":
    asyncio.run(run())
