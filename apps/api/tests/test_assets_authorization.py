from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.routes import assets
from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import get_settings
from app.main import create_app


@pytest.fixture(autouse=True)
def local_storage(monkeypatch):
    """Placeholder storage settings, and the route module restored after the fakes below."""
    for name, value in {"NEON_STORAGE_ENDPOINT": "https://storage.invalid", "NEON_STORAGE_ACCESS_KEY_ID": "test-key",
                        "NEON_STORAGE_SECRET_ACCESS_KEY": "test-secret", "NEON_STORAGE_BUCKET": "contexo-private"}.items():
        monkeypatch.setenv(name, value)
    for name in ("get_connection", "get_storage_client", "get_storage_bucket", "get_presign_ttl_seconds",
                 "create_presigned_download_url"):
        monkeypatch.setattr(assets, name, getattr(assets, name))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class _FakeCursor:
    def __init__(self, row: dict[str, object] | None) -> None:
        self._row = row

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def execute(self, _query: str, _params: tuple[object, ...]) -> None:
        return None

    def fetchone(self) -> dict[str, object] | None:
        return self._row


class _FakeConnection:
    def __init__(self, row: dict[str, object] | None) -> None:
        self._row = row

    def __enter__(self) -> _FakeConnection:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._row)


@contextmanager
def _build_test_client(
    *,
    override_user: AuthenticatedUser | None = None,
    asset_row: dict[str, object] | None = None,
) -> Iterator[TestClient]:
    app = create_app()
    if override_user is not None:
        app.dependency_overrides[get_current_user] = lambda: override_user

    @contextmanager
    def fake_get_connection() -> Iterator[_FakeConnection]:
        yield _FakeConnection(asset_row)

    assets.get_connection = fake_get_connection
    assets.get_storage_client = lambda: object()
    assets.get_storage_bucket = lambda: "contexo-private"
    assets.get_presign_ttl_seconds = lambda: 900
    assets.create_presigned_download_url = (
        lambda *, client, bucket, object_key, expires_in: "https://storage.example/download"
    )

    with TestClient(app) as client:
        yield client


def test_download_url_requires_authentication() -> None:
    with _build_test_client(asset_row=None) as client:
        response = client.get(f"/api/v1/assets/{uuid4()}/download-url")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_download_url_forbidden_for_other_users_asset() -> None:
    with _build_test_client(
        override_user=AuthenticatedUser(
            user_id="user-a",
            email="a@example.com",
            name="User A",
            claims={},
        ),
        asset_row={"user_id": "user-b", "storage_key": "user-b/asset.pdf"},
    ) as client:
        response = client.get(f"/api/v1/assets/{uuid4()}/download-url")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_download_url_allowed_for_asset_owner() -> None:
    with _build_test_client(
        override_user=AuthenticatedUser(
            user_id="user-a",
            email="a@example.com",
            name="User A",
            claims={},
        ),
        asset_row={"user_id": "user-a", "storage_key": "user-a/asset.pdf"},
    ) as client:
        response = client.get(f"/api/v1/assets/{uuid4()}/download-url")
    assert response.status_code == 200
    body = response.json()
    assert body["download_url"] == "https://storage.example/download"
    assert body["expires_in_seconds"] == 900
