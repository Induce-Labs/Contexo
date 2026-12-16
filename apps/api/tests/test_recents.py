from __future__ import annotations

from datetime import datetime, timezone

from app.services.items import list_recent_items_for_user


class _Cursor:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.query = ""
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, query: str, params=None):
        self.query = query
        self.params = params

    def fetchall(self):
        return self.rows


class _Connection:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor

    def cursor(self):
        return self._cursor


def test_recents_query_is_owner_scoped_and_uses_user_activity_order() -> None:
    now = datetime.now(timezone.utc)
    cursor = _Cursor([{"id": "item-1", "user_id": "user-a", "activity_at": now}])

    rows = list_recent_items_for_user(_Connection(cursor), user_id="user-a", limit=25, offset=10)

    assert rows[0]["user_id"] == "user-a"
    assert "WHERE i.user_id = %s AND i.activity_at IS NOT NULL" in cursor.query
    assert "f.user_id = i.user_id" in cursor.query
    assert "FROM provider_imported_folders f WHERE f.user_id = %s" in cursor.query
    assert "ORDER BY activity_at DESC, created_at DESC" in cursor.query
    assert cursor.params == ("user-a", "user-a", 25, 10)
