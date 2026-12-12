from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest

from app.core.errors import AppError
from app.services import provider_resources


class Connection:
    def __init__(self):
        self.queries = []
        self.commits = 0

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, query, params=None):
        self.queries.append(query)

    def fetchone(self):
        return {"status": "connected"}

    def commit(self):
        self.commits += 1


def configure(monkeypatch, credentials):
    monkeypatch.setattr(provider_resources.connections_service, "get_connection_for_user", lambda *a, **k: {"status": "connected", "provider": "google_drive"})
    values = iter(credentials)
    monkeypatch.setattr(provider_resources.connections_service, "get_provider_credentials_for_user", lambda *a, **k: next(values))
    monkeypatch.setattr(provider_resources, "provider_config", lambda provider: {"token": "https://example.test/token", "client_id": "id", "client_secret": "secret", "scopes": []})


def test_refresh_rechecks_credentials_after_lock(monkeypatch):
    fresh = {"access_token": "new", "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
    configure(monkeypatch, [{"refresh_token": "old"}, fresh])
    monkeypatch.setattr(provider_resources.httpx, "post", lambda *a, **k: pytest.fail("Should reuse the token refreshed by the other request"))
    conn = Connection()
    _, token = provider_resources._account_and_token(conn, connection_id=uuid4(), user_id="user")
    assert token == "new"
    assert any("FOR UPDATE" in query for query in conn.queries)


def test_refresh_persists_rotated_credentials(monkeypatch):
    configure(monkeypatch, [{"refresh_token": "old"}, {"refresh_token": "old"}])
    sent = []
    monkeypatch.setattr(provider_resources.httpx, "post", lambda url, **kw: httpx.Response(200, json={"access_token": "new", "refresh_token": "rotated", "expires_in": 3600}, request=httpx.Request("POST", url)))
    monkeypatch.setattr(provider_resources, "encrypt_provider_credentials", lambda value: sent.append(value.copy()) or "encrypted")
    conn = Connection()
    _, token = provider_resources._account_and_token(conn, connection_id=uuid4(), user_id="user")
    assert token == "new"
    assert sent[0]["refresh_token"] == "rotated"
    assert any("UPDATE connected_account_secrets" in query for query in conn.queries)


@pytest.mark.parametrize(("status", "body", "expected", "commits"), [
    (400, {"error": "invalid_grant"}, "provider_reauthorization_required", 1),
    (429, {}, "provider_rate_limited", 0),
    (503, {}, "provider_unavailable", 0),
])
def test_refresh_failure_only_marks_revoked_grants(monkeypatch, status, body, expected, commits):
    configure(monkeypatch, [{"refresh_token": "old"}, {"refresh_token": "old"}])
    monkeypatch.setattr(provider_resources.httpx, "post", lambda url, **kw: httpx.Response(status, json=body, request=httpx.Request("POST", url)))
    conn = Connection()
    with pytest.raises(AppError) as error:
        provider_resources._account_and_token(conn, connection_id=uuid4(), user_id="user")
    assert error.value.code == expected
    assert conn.commits == commits
    assert any("UPDATE connected_accounts" in query for query in conn.queries) == bool(commits)
