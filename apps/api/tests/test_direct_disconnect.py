from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
from fastapi import Response

from app.api.routes import cloud_imports, connections, notion


def test_disconnected_direct_accounts_do_not_reactivate_old_connection(monkeypatch):
    account_id = uuid4()
    monkeypatch.setattr(cloud_imports, "_direct_account", lambda user, provider: {"id": account_id, "status": "disconnected"})
    result = cloud_imports.google_drive_status(Response(), SimpleNamespace(user_id="owner"))
    assert result == {"connected": False, "needs_reauthorization": False, "direct": True, "connection_id": str(account_id)}
    monkeypatch.setattr(notion, "_direct_account", lambda user: {"id": account_id, "status": "disconnected"})
    assert notion.notion_status(Response(), SimpleNamespace(user_id="owner"))["connected"] is False


def test_notion_disconnect_keeps_local_disconnect_if_remote_revoke_fails(monkeypatch):
    account_id = uuid4()
    class Conn:
        def commit(self): pass
    @contextmanager
    def database(): yield Conn()
    monkeypatch.setattr(connections, "db_connection", database)
    monkeypatch.setattr(connections.connections_service, "get_connection_for_user", lambda *a, **kw: {"provider": "notion"})
    monkeypatch.setattr(connections.connections_service, "get_provider_credentials_for_user", lambda *a, **kw: {"access_token": "token"})
    monkeypatch.setattr(connections, "get_settings", lambda: SimpleNamespace(notion_oauth_client_id="client", notion_oauth_client_secret="secret"))
    monkeypatch.setattr(connections.httpx, "post", lambda *a, **kw: (_ for _ in ()).throw(httpx.ConnectError("offline")))
    now = datetime.now(timezone.utc)
    called = []
    def disconnect(conn, **kwargs):
        called.append(kwargs)
        return {"id": account_id, "provider": "notion", "status": "disconnected", "connected_at": now, "updated_at": now}
    monkeypatch.setattr(connections.connections_service, "disconnect_connection_for_user", disconnect)
    result = connections.disconnect_connection(account_id, SimpleNamespace(user_id="owner"))
    assert result.status == "disconnected" and called[0]["user_id"] == "owner"
