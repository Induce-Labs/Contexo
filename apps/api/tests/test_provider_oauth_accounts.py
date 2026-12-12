from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.core.errors import AppError, NotFoundError
from app.services import provider_oauth


def test_new_provider_account_does_not_reuse_old_credentials(monkeypatch):
    new_id = uuid4()
    class Database:
        def __init__(self): self.rows = iter([None, None, {"id": new_id}]); self.queries = []
        def cursor(self): return self
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, sql, params=None): self.queries.append(sql)
        def fetchone(self): return next(self.rows)
        def commit(self): pass
    conn = Database()
    monkeypatch.setattr(provider_oauth, "provider_config", lambda provider: {"client_id":"id", "client_secret":"secret", "redirect_uri":"https://example.test", "token":"https://example.test/token", "jwks":"https://example.test/keys"})
    monkeypatch.setattr(provider_oauth, "_consume_state", lambda *a, **kw: ("owner", {"verifier":"verifier", "nonce":"nonce"}))
    monkeypatch.setattr(provider_oauth.httpx, "post", lambda url, **kw: httpx.Response(200, request=httpx.Request("POST", url), json={"access_token":"new", "id_token":"identity"}))
    monkeypatch.setattr(provider_oauth, "PyJWKClient", lambda *a, **kw: SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key="key")))
    monkeypatch.setattr(provider_oauth.jwt, "decode", lambda *a, **kw: {"iss":"https://accounts.google.com", "sub":"new-account", "nonce":"nonce"})
    seen = []
    def credentials(conn, *, connection_id, user_id):
        seen.append(connection_id)
        raise NotFoundError("No credentials")
    monkeypatch.setattr(provider_oauth.connections_service, "get_provider_credentials_for_user", credentials)
    monkeypatch.setattr(provider_oauth.connections_service, "store_provider_credentials_for_user", lambda *a, **kw: seen.append(kw["credentials"]))
    with pytest.raises(AppError) as exc:
        provider_oauth.finish_oauth(conn, provider="google_drive", state="state", code="code")
    assert exc.value.code == "provider_reauthorization_required"
    assert seen[0] == new_id
    assert len(seen) == 1
    assert any("INSERT INTO connected_accounts" in query for query in conn.queries)
