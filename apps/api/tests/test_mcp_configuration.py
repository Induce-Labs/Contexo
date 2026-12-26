from types import SimpleNamespace
from unittest.mock import Mock
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import ValidationError

from app.api.routes.mcp_oauth_grants import GrantRequest
from app.mcp_server import create_mcp_app, _verify_oauth_token
from app.core import auth as api_auth
from app.core.config import Settings
from app.core.errors import UnauthorizedError
from app.services import mcp_tokens
from app import mcp_server
from fastmcp import FastMCP


def test_mcp_cannot_enable_with_broad_database_connection():
    with pytest.raises(RuntimeError,match="RLS_ENABLED"):
        create_mcp_app(SimpleNamespace(rls_enabled=False,database_api_url=None))


@pytest.mark.parametrize("url",[
    "http://example.com/knowledge/mcp",
    "https://example.com/mcp",
    "https://alice:secret@example.com/knowledge/mcp",
    "https://example.com/knowledge/mcp?token=x",
])
def test_mcp_public_endpoint_must_be_https_and_exact_path(url):
    with pytest.raises(ValueError,match="MCP_PUBLIC_URL"):
        create_mcp_app(SimpleNamespace(rls_enabled=True,database_api_url="restricted",mcp_public_url=url))


def test_malformed_token_does_not_access_database(monkeypatch):
    connection=Mock()
    monkeypatch.setattr(mcp_tokens,"get_connection",connection)
    assert mcp_tokens.resolve("wrong-format") is None
    connection.assert_not_called()


def test_oauth_requires_exact_resource_issuer_client_and_live_grant(monkeypatch):
    private_key = Ed25519PrivateKey.generate()
    monkeypatch.setattr("app.mcp_server._public_key_for_token", lambda _: private_key.public_key())
    subject, other = str(uuid4()), str(uuid4())
    space = uuid4()
    client_id = "https://example.com/oauth-client"
    resolve = Mock(return_value=[space])
    monkeypatch.setattr("app.mcp_server.mcp_oauth_grants.resolve", resolve)
    settings = SimpleNamespace(neon_auth_base_url="https://auth.example.com/neondb/auth",
        mcp_public_url="https://api.example.com/knowledge/mcp",is_staging=True,staging_subjects={subject},
        permits_staging_subject=lambda value: value == subject)
    claims = {"iss":settings.neon_auth_base_url,"aud":settings.mcp_public_url,"sub":subject,
        "azp":client_id,"exp":datetime.now(timezone.utc)+timedelta(minutes=5)}

    def token(**overrides):
        return jwt.encode({**claims,**overrides},private_key,algorithm="EdDSA")

    result = _verify_oauth_token(token(),settings)
    assert result and result.scopes == [mcp_tokens.SCOPE] and result.claims["space_ids"] == [str(space)]
    resolve.assert_called_once_with(subject,client_id)
    resolve.reset_mock()
    for invalid in (token(iss="https://other.example.com"), token(aud="https://other.example.com"),
                    token(sub=other), token(azp=None), token(client_id="different"),
                    token(exp=datetime.now(timezone.utc)-timedelta(seconds=1))):
        assert _verify_oauth_token(invalid,settings) is None
    resolve.assert_not_called()
    resolve.return_value=[]
    result = _verify_oauth_token(token(),settings)
    assert result and result.claims["space_ids"] == []
    resolve.return_value=None
    assert _verify_oauth_token(token(),settings) is None


def test_oauth_grant_requires_explicit_scope():
    client_id = "https://example.com/oauth-client"
    space = uuid4()
    assert GrantRequest(client_id=client_id, all_spaces=True).space_ids is None
    assert GrantRequest(client_id=client_id, space_ids=[space]).space_ids == [space]
    for invalid in ({}, {"space_ids": []}, {"all_spaces": True, "space_ids": [space]}):
        with pytest.raises(ValidationError):
            GrantRequest(client_id=client_id, **invalid)


def test_self_hosted_web_token_rejects_wrong_issuer_and_mcp_audience(monkeypatch):
    origin = "https://contexo-seven.vercel.app"
    issuer = origin + "/api/auth-prototype"
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(api_auth, "get_settings", lambda: Settings(NEON_AUTH_BASE_URL=issuer))
    monkeypatch.setattr(api_auth, "_auth_origin", lambda: origin)
    monkeypatch.setattr(api_auth, "_public_key_for_token", lambda _: key.public_key())
    claims = dict(iss=issuer, aud=origin, sub=str(uuid4()), exp=datetime.now(timezone.utc)+timedelta(minutes=5))
    def signed(**changes):
        return jwt.encode({**claims, **changes}, key, algorithm="EdDSA")
    assert api_auth.verify_access_token(signed()).user_id == claims["sub"]
    for token in (signed(iss=origin), signed(aud="https://api-development-6311b4bd.up.railway.app/knowledge/mcp")):
        with pytest.raises(UnauthorizedError):
            api_auth.verify_access_token(token)


def test_conversational_search_defaults_to_every_authorized_space(monkeypatch):
    functions={}
    register=FastMCP.tool

    def capture(server,**kwargs):
        decorator=register(server,**kwargs)

        def tool(function):
            functions[function.__name__]=function
            return decorator(function)

        return tool

    monkeypatch.setattr(FastMCP,"tool",capture)
    monkeypatch.setattr(FastMCP,"http_app",lambda server,**kwargs:server)
    settings=SimpleNamespace(rls_enabled=True,database_api_url="restricted",
                             mcp_public_url="https://api.example.com/knowledge/mcp")
    server=create_mcp_app(settings)
    schema=server._get_tool_input_schema("search_space_knowledge")
    assert schema["required"]==["query"]
    assert schema["properties"]["space_ids"]["default"] is None
    assert "every authorized Space" in schema["properties"]["space_ids"]["description"]
    first,second=uuid4(),uuid4()
    conn=Mock()
    conn.execute.return_value.fetchall.return_value=[{"id":first,"name":"Research"},
                                                     {"id":second,"name":"Other"}]
    monkeypatch.setattr(mcp_server,"_request",lambda *args:nullcontext((conn,"owner",[first,second])))
    monkeypatch.setattr(mcp_server.retrieval.RetrievalConfig,"from_settings",lambda settings:None)
    search=Mock(return_value={"status":"ok"})
    monkeypatch.setattr(mcp_server.retrieval,"search_granted_spaces",search)
    listed=functions["list_spaces"]()
    assert listed["default_search_scope"]=="all_authorized_spaces"
    assert "No Space selection is needed" in listed["search_guidance"]
    functions["search_space_knowledge"]("Why do products struggle to attract customers?")
    assert search.call_args.args[2]==[first,second]
    functions["search_space_knowledge"]("What did I save?",space_ids=[second])
    assert search.call_args.args[2]==[second]

    inventory=Mock(return_value={"status":"ok","sources":[]})
    monkeypatch.setattr(mcp_server.retrieval,"list_space_sources",inventory)
    functions["list_space_sources"]()
    assert inventory.call_args.args==(conn,"owner",[first,second],50,0)
    functions["list_space_sources"](space_ids=[second],limit=2,offset=3)
    assert inventory.call_args.args==(conn,"owner",[second],2,3)

    read=Mock(return_value={"status":"ok","text":"saved content"})
    monkeypatch.setattr(mcp_server.retrieval,"read_space_source",read)
    item=uuid4()
    functions["read_space_source"](second,item,offset=10)
    assert read.call_args.args==(conn,"owner",second,item,10,None)
