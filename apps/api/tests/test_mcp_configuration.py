from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.mcp_server import create_mcp_app
from app.services import mcp_tokens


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
