from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.core.errors import ForbiddenError
from app.services.connections import assert_sync_allowed, disconnect_connection_for_user


NOW = datetime.now(timezone.utc)


class _Cursor:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows
        self.rowcount = 0
        self._result: dict | None = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, query: str, params=None):
        if "FROM connected_accounts" in query and "UPDATE" not in query:
            self._result = self._rows[0] if self._rows else None
            return
        if "UPDATE connected_accounts" in query:
            row = dict(self._rows[0])
            row["status"] = "disconnected"
            row["disconnected_at"] = NOW
            self._result = row
            self.rowcount = 1
            return
        if "FROM sync_selections" in query:
            # params: connection_id, external_id
            external_id = params[1] if params else None
            matches = [r for r in self._rows[1:] if r.get("external_id") == external_id]
            self._result = matches[0] if matches else None
            return
        self._result = None

    def fetchone(self):
        return self._result


class _Conn:
    def __init__(self, rows: list[dict]):
        self._rows = rows

    def cursor(self):
        return _Cursor(self._rows)

    def commit(self):
        return None


def test_assert_sync_allowed_requires_selection() -> None:
    connection_id = uuid4()
    conn = _Conn(
        [
            {
                "id": connection_id,
                "user_id": "user-a",
                "provider": "google_drive",
                "status": "connected",
            },
            {"external_id": "folder-1"},
        ]
    )
    assert_sync_allowed(conn, connection_id=connection_id, user_id="user-a", external_id="folder-1")
    with pytest.raises(ForbiddenError):
        assert_sync_allowed(conn, connection_id=connection_id, user_id="user-a", external_id="folder-2")


def test_assert_sync_blocked_when_disconnected() -> None:
    connection_id = uuid4()
    conn = _Conn(
        [
            {
                "id": connection_id,
                "user_id": "user-a",
                "provider": "google_drive",
                "status": "disconnected",
            }
        ]
    )
    with pytest.raises(ForbiddenError):
        assert_sync_allowed(conn, connection_id=connection_id, user_id="user-a", external_id="folder-1")


def test_assert_sync_blocked_for_another_users_connection() -> None:
    connection_id = uuid4()
    conn = _Conn(
        [{"id": connection_id, "user_id": "user-b", "provider": "google_drive", "status": "connected"}]
    )
    with pytest.raises(ForbiddenError):
        assert_sync_allowed(conn, connection_id=connection_id, user_id="user-a", external_id="folder-1")


def test_disconnect_preserves_account_row_and_stops_sync() -> None:
    connection_id = uuid4()
    conn = _Conn(
        [
            {
                "id": connection_id,
                "user_id": "user-a",
                "provider": "google_drive",
                "provider_account_id": "acct",
                "status": "connected",
                "display_name": "Drive",
                "connected_at": NOW,
                "updated_at": NOW,
                "disconnected_at": None,
            }
        ]
    )
    row = disconnect_connection_for_user(conn, connection_id=connection_id, user_id="user-a")
    assert row["status"] == "disconnected"
    assert row["disconnected_at"] is not None
