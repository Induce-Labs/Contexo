from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.errors import AppError
from app.main import create_app
from app.services import notion_oauth


class Database:
    def __init__(self, rows=()):
        self.rows = iter(rows)
        self.queries = []
        self.commits = 0

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, sql, params=None):
        self.queries.append((sql, params))

    def fetchone(self):
        return next(self.rows)

    def commit(self):
        self.commits += 1


@pytest.fixture(autouse=True)
def configure(monkeypatch):
    settings = SimpleNamespace(notion_oauth_client_id="client", notion_oauth_client_secret="secret",
        notion_oauth_redirect_uri="https://example.test/callback", provider_token_encryption_key="configured", rls_enabled=False)
    monkeypatch.setattr(notion_oauth, "get_settings", lambda: settings)
    monkeypatch.setattr(notion_oauth, "bind_provider_callback_subject", lambda *args: None)


def test_start_stores_only_state_hash_and_binds_user():
    conn = Database()
    params = parse_qs(urlparse(notion_oauth.begin(conn, user_id="owner")).query)
    stored = conn.queries[-1][1]
    assert params["owner"] == ["user"]
    assert stored[1] == "owner"
    assert stored[0] != params["state"][0]


def test_popup_authorization_marks_callback_without_exposing_state():
    from app.api.routes import notion_direct
    conn = Database()
    params = parse_qs(urlparse(notion_oauth.begin(conn, user_id="owner", popup=True)).query)
    state = params["state"][0]
    assert state.startswith("popup.")
    assert conn.queries[-1][1][0] != state
    response = notion_direct.callback(state=state, code=None, error="access_denied")
    assert "notion_popup=1" in response.headers["location"]


def test_invalid_state_never_exchanges_code(monkeypatch):
    monkeypatch.setattr(notion_oauth, "_exchange", lambda *args: pytest.fail("unexpected token request"))
    with pytest.raises(AppError) as exc:
        notion_oauth.finish(Database([None]), state="replayed", code="code")
    assert exc.value.code == "invalid_oauth_state"


def test_finish_consumes_state_and_stores_provider_tokens(monkeypatch):
    connection_id = uuid4()
    conn = Database([{"user_id": "owner"}, None, None, {"id": connection_id}])
    captured = []
    def post(url, **kwargs):
        assert url == "https://api.notion.com/v1/oauth/token"
        assert kwargs["auth"] == ("client", "secret")
        assert kwargs["json"]["grant_type"] == "authorization_code"
        return httpx.Response(200, request=httpx.Request("POST", url), json={"access_token": "access", "refresh_token": "refresh", "workspace_id": "workspace", "bot_id": "bot"})
    monkeypatch.setattr(notion_oauth.httpx, "post", post)
    monkeypatch.setattr(notion_oauth.connections, "store_provider_credentials_for_user", lambda conn, **kw: captured.append(kw))
    assert notion_oauth.finish(conn, state="state", code="code") == "owner"
    assert conn.commits == 1
    assert captured[0]["connection_id"] == connection_id
    assert captured[0]["credentials"]["refresh_token"] == "refresh"


def test_refresh_reuses_token_after_competing_refresh(monkeypatch):
    monkeypatch.setattr(notion_oauth.connections, "get_provider_credentials_for_user", lambda *a, **kw: {"access_token": "new"})
    monkeypatch.setattr(notion_oauth, "_exchange", lambda *args: pytest.fail("unexpected token refresh"))
    assert notion_oauth.refresh(Database([{"status": "connected"}]), connection_id=uuid4(), user_id="owner", rejected_token="old") == "new"


def test_refresh_stores_both_rotated_tokens(monkeypatch):
    monkeypatch.setattr(notion_oauth.connections, "get_provider_credentials_for_user", lambda *a, **kw: {"access_token": "old", "refresh_token": "old-refresh"})
    monkeypatch.setattr(notion_oauth, "_exchange", lambda body: {"access_token": "new", "refresh_token": "new-refresh"})
    stored = []
    monkeypatch.setattr(notion_oauth.connections, "store_provider_credentials_for_user", lambda conn, **kw: stored.append(kw["credentials"]))
    assert notion_oauth.refresh(Database([{"status": "connected"}]), connection_id=uuid4(), user_id="owner", rejected_token="old") == "new"
    assert stored[0]["refresh_token"] == "new-refresh"


def test_direct_start_requires_authentication():
    with TestClient(create_app()) as client:
        assert client.post("/api/v1/connections/notion-direct/start").status_code == 401
