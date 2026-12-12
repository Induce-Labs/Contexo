from contextlib import contextmanager
from uuid import uuid4
import hashlib
import hmac
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.routes import provider_webhooks as hooks
from app.main import create_app


def test_google_requires_complete_headers(monkeypatch):
    events = []
    monkeypatch.setattr(hooks, "_enqueue_matching", lambda provider, notices: events.append((provider, notices)))
    with TestClient(create_app()) as client:
        assert client.post("/api/v1/webhooks/google-drive", headers={"X-Goog-Channel-ID": "channel"}).status_code == 204
        assert not events
        response = client.post("/api/v1/webhooks/google-drive", headers={"X-Goog-Channel-ID": "channel", "X-Goog-Channel-Token": "secret", "X-Goog-Resource-ID": "resource"})
        assert response.status_code == 204
        assert events == [("google_drive", [("channel", "secret", "resource")])]


def test_graph_validation_and_duplicate_notifications(monkeypatch):
    events = []
    monkeypatch.setattr(hooks, "_enqueue_matching", lambda provider, notices: events.append((provider, notices)))
    with TestClient(create_app()) as client:
        response = client.post("/api/v1/webhooks/onedrive?validationToken=hello%2Bworld")
        assert response.status_code == 200 and response.text == "hello+world"
        notification = {"subscriptionId": "subscription", "clientState": "secret"}
        response = client.post("/api/v1/webhooks/onedrive", json={"value": [notification, notification]})
        assert response.status_code == 202
        assert events == [("onedrive", [("subscription", "secret", None)])]


def test_bad_secret_and_resource_do_not_enqueue(monkeypatch):
    class Connection:
        def cursor(self): return self
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, *args): pass
        def fetchall(self): return [{"id": uuid4(), "subscription_id": "channel", "subscription_secret_hash": hooks._digest("correct"), "subscription_resource_id": "resource", "user_id": "owner"}]
        def commit(self): pass
    @contextmanager
    def database(): yield Connection()
    queued = []
    monkeypatch.setattr(hooks, "get_connection", database)
    monkeypatch.setattr(hooks.sync_queue, "enqueue", lambda conn, **kw: queued.append(kw))
    hooks._enqueue_matching("google_drive", [("channel", "wrong", "resource"), ("channel", "correct", "wrong")])
    assert not queued
    hooks._enqueue_matching("google_drive", [("channel", "correct", "resource")])
    assert len(queued) == 1 and queued[0]["user_id"] == "owner"


def test_notion_verifies_raw_body_before_enqueuing(monkeypatch):
    events = []
    monkeypatch.setattr(hooks, "get_settings", lambda: SimpleNamespace(notion_webhook_bootstrap_secret=None))
    monkeypatch.setattr(hooks, "_notion_secret", lambda candidate=None: ("webhook-secret", False))
    monkeypatch.setattr(hooks, "_enqueue_notion_workspaces", lambda workspaces: events.extend(workspaces))
    body = b'{ "workspace_id": "workspace", "type": "page.content_updated" }'
    signature = "sha256=" + hmac.new(b"webhook-secret", body, hashlib.sha256).hexdigest()
    with TestClient(create_app()) as client:
        assert client.post("/api/v1/webhooks/notion", content=body, headers={"X-Notion-Signature": "sha256=wrong"}).status_code == 401
        assert not events
        assert client.post("/api/v1/webhooks/notion", content=body, headers={"X-Notion-Signature": signature}).status_code == 200
        assert events == ["workspace"]


def test_notion_bootstrap_requires_setup_secret(monkeypatch):
    bootstrap = "a" * 32
    seen = []
    monkeypatch.setattr(hooks, "get_settings", lambda: SimpleNamespace(notion_webhook_bootstrap_secret=bootstrap))
    def secret(candidate=None):
        if candidate is not None: seen.append(candidate); return candidate, True
        return None, False
    monkeypatch.setattr(hooks, "_notion_secret", secret)
    with TestClient(create_app()) as client:
        assert client.post("/api/v1/webhooks/notion?setup=wrong", json={"verification_token": "token"}).status_code == 503
        assert not seen
        assert client.post(f"/api/v1/webhooks/notion?setup={bootstrap}", json={"verification_token": "token"}).status_code == 200
        assert seen == ["token"]
