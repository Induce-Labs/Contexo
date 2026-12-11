from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.auth import AuthenticatedUser, get_current_user
from app.main import create_app


NOW = datetime.now(timezone.utc)


class _FakeCursor:
    def __init__(self, rows: list[dict[str, object]] | None, row: dict[str, object] | None) -> None:
        self._rows = rows or []
        self._row = row
        self.rowcount = 0
        self._last_query = ""

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def execute(self, query: str, params: tuple[object, ...] | None = None) -> None:
        self._last_query = query
        self.rowcount = 1 if self._row is not None or self._rows else 0
        # Simulate ownership-filtered deletes.
        if "DELETE FROM" in query and params and self._row is not None:
            if "user_id" in query and len(params) >= 2 and str(self._row.get("user_id")) != str(params[1]):
                self.rowcount = 0

    def fetchone(self) -> dict[str, object] | None:
        return self._row

    def fetchall(self) -> list[dict[str, object]]:
        return list(self._rows)


class _FakeConnection:
    def __init__(self, row: dict[str, object] | None = None, rows: list[dict[str, object]] | None = None) -> None:
        self._row = row
        self._rows = rows or []

    def __enter__(self) -> _FakeConnection:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._rows, self._row)

    def commit(self) -> None:
        return None


def _user(user_id: str = "user-a") -> AuthenticatedUser:
    return AuthenticatedUser(user_id=user_id, email=f"{user_id}@example.com", name=user_id, claims={})


@contextmanager
def _client(
    *,
    override_user: AuthenticatedUser | None = None,
    row: dict[str, object] | None = None,
    rows: list[dict[str, object]] | None = None,
) -> Iterator[TestClient]:
    from app.api.routes import assets, connections, folders, items

    app = create_app()
    if override_user is not None:
        app.dependency_overrides[get_current_user] = lambda: override_user

    @contextmanager
    def fake_get_connection() -> Iterator[_FakeConnection]:
        yield _FakeConnection(row=row, rows=rows)

    from contextlib import ExitStack
    with ExitStack() as stack:
        for module in (items, folders, assets):
            stack.enter_context(patch.object(module, "get_connection", fake_get_connection))
        stack.enter_context(patch.object(connections, "db_connection", fake_get_connection))
        stack.enter_context(patch.object(assets, "get_storage_client", lambda: object()))
        stack.enter_context(patch.object(assets, "get_storage_bucket", lambda: "contexo-private"))
        stack.enter_context(patch.object(assets, "get_presign_ttl_seconds", lambda: 900))
        stack.enter_context(patch.object(assets, "create_presigned_download_url", lambda **kwargs: "https://storage.example/download"))
        with TestClient(app) as client:
            yield client


def test_protected_endpoints_require_authentication() -> None:
    paths = [
        "/api/v1/items",
        "/api/v1/recents",
        f"/api/v1/items/{uuid4()}",
        "/api/v1/search?q=hello",
        "/api/v1/folders",
        f"/api/v1/folders/{uuid4()}",
        "/api/v1/connections",
        f"/api/v1/connections/{uuid4()}",
        "/api/v1/assets",
        f"/api/v1/assets/{uuid4()}/download-url",
        "/api/v1/me",
    ]
    with _client() as client:
        for path in paths:
            response = client.get(path)
            assert response.status_code == 401, path
            assert response.json()["error"]["code"] == "unauthorized"


def test_item_get_forbidden_for_other_user() -> None:
    item_id = uuid4()
    with _client(
        override_user=_user("user-a"),
        row={
            "id": item_id,
            "user_id": "user-b",
            "category_id": "links",
            "content_type": "link",
            "title": "Other",
            "source_url": "https://example.com",
            "source_domain": "example.com",
            "source_section": "websites",
            "created_at": NOW,
            "updated_at": NOW,
        },
    ) as client:
        response = client.get(f"/api/v1/items/{item_id}")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_item_get_allowed_for_owner() -> None:
    item_id = uuid4()
    with _client(
        override_user=_user("user-a"),
        row={
            "id": item_id,
            "user_id": "user-a",
            "category_id": "links",
            "content_type": "link",
            "title": "Mine",
            "source_url": "https://example.com",
            "source_domain": "example.com",
            "source_section": "websites",
            "created_at": NOW,
            "updated_at": NOW,
        },
    ) as client:
        response = client.get(f"/api/v1/items/{item_id}")
    assert response.status_code == 200
    assert response.json()["title"] == "Mine"


def test_folder_get_forbidden_for_other_user() -> None:
    folder_id = uuid4()
    with _client(
        override_user=_user("user-a"),
        row={
            "id": folder_id,
            "user_id": "user-b",
            "category_id": "links",
            "parent_folder_id": None,
            "name": "Secret",
            "created_at": NOW,
            "updated_at": NOW,
        },
    ) as client:
        response = client.get(f"/api/v1/folders/{folder_id}")
    assert response.status_code == 403


def test_connection_get_forbidden_and_never_returns_secrets() -> None:
    connection_id = uuid4()
    with _client(
        override_user=_user("user-a"),
        row={
            "id": connection_id,
            "user_id": "user-b",
            "provider": "google_drive",
            "provider_account_id": "acct",
            "status": "connected",
            "display_name": "Drive",
            "connected_at": NOW,
            "updated_at": NOW,
            "disconnected_at": None,
            "encrypted_payload": "should-never-leak",
        },
    ) as client:
        response = client.get(f"/api/v1/connections/{connection_id}")
    assert response.status_code == 403
    body = response.json()
    assert "encrypted_payload" not in body
    assert "secret" not in str(body).lower()


def test_connection_owner_response_excludes_secrets() -> None:
    connection_id = uuid4()
    with _client(
        override_user=_user("user-a"),
        row={
            "id": connection_id,
            "user_id": "user-a",
            "provider": "google_drive",
            "provider_account_id": "acct",
            "status": "connected",
            "display_name": "Drive",
            "connected_at": NOW,
            "updated_at": NOW,
            "disconnected_at": None,
        },
    ) as client:
        response = client.get(f"/api/v1/connections/{connection_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "google_drive"
    assert "encrypted_payload" not in body
    assert "token" not in body


def test_search_requires_authentication() -> None:
    with _client() as client:
        response = client.get("/api/v1/search?q=notes")
    assert response.status_code == 401


def test_asset_download_forbidden_for_other_user() -> None:
    with _client(
        override_user=_user("user-a"),
        row={"user_id": "user-b", "storage_key": "user-b/a.pdf"},
    ) as client:
        response = client.get(f"/api/v1/assets/{uuid4()}/download-url")
    assert response.status_code == 403
