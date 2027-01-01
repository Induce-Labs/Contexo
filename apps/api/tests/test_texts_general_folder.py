from uuid import uuid4

import pytest

from app.core.errors import ForbiddenError
from app.services.folders import (
    GENERAL_FOLDER_NAME,
    TEXTS_GENERAL_FOLDER_NAME,
    delete_folder_for_user,
    ensure_texts_general_folder_for_user,
    ensure_texts_general_folder_with_orphans,
    list_folders_for_user,
)


class _FakeCursor:
    def __init__(self, conn: "_FakeConn") -> None:
        self.conn = conn
        self._result = None
        self.rowcount = 0

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: tuple | list | None = None) -> None:
        query = " ".join(sql.split())
        params = tuple(params or ())
        if "pg_advisory_xact_lock" in query:
            self._result = None
            return
        if "FROM collection_folders" in query and "WHERE id = %s" in query and "COUNT" not in query:
            folder_id = params[0]
            for folder in self.conn.folders:
                if folder["id"] == folder_id:
                    self._result = folder
                    return
            self._result = None
            return
        if "FROM collection_folders" in query and "lower(name)" in query:
            for folder in self.conn.folders:
                if (
                    folder["user_id"] == params[0]
                    and folder["category_id"] == params[1]
                    and folder["parent_folder_id"] is None
                    and folder["name"].lower() == str(params[2]).lower()
                ):
                    self._result = folder
                    return
            self._result = None
            return
        if query.startswith("INSERT INTO collection_folders"):
            # (user_id, category_id, name) for General ensure
            # or (user_id, category_id, parent_folder_id, name) for create
            if len(params) == 3:
                user_id, category_id, name = params
                parent = None
            else:
                user_id, category_id, parent, name = params
            row = {
                "id": uuid4(),
                "user_id": user_id,
                "category_id": category_id,
                "parent_folder_id": parent,
                "name": name,
                "created_at": "now",
                "updated_at": "now",
            }
            self.conn.folders.append(row)
            self._result = row
            return
        if query.startswith("INSERT INTO collection_folder_items") and "SELECT" in query:
            folder_id, user_id, category_id = params
            for item in self.conn.items:
                if item["user_id"] != user_id or item["category_id"] != category_id:
                    continue
                already = any(ref["item_id"] == item["id"] for ref in self.conn.folder_items)
                if already:
                    continue
                self.conn.folder_items.append({"folder_id": folder_id, "item_id": item["id"]})
            self._result = None
            return
        if query.startswith("INSERT INTO collection_folder_items"):
            self.conn.folder_items.append({"folder_id": params[0], "item_id": params[1]})
            self._result = None
            return
        if query.startswith("DELETE FROM collection_folders"):
            folder_id, user_id = params
            before = len(self.conn.folders)
            self.conn.folders = [
                folder
                for folder in self.conn.folders
                if not (folder["id"] == folder_id and folder["user_id"] == user_id)
            ]
            self.rowcount = before - len(self.conn.folders)
            self._result = None
            return
        if "FROM collection_folders f" in query and "item_count" in query:
            user_id = params[0]
            # Simplified list for tests: return all folders for the user/category.
            rows = []
            for folder in self.conn.folders:
                if folder["user_id"] != user_id:
                    continue
                if folder["category_id"] != params[2]:
                    continue
                count = sum(
                    1 for ref in self.conn.folder_items if ref["folder_id"] == folder["id"]
                )
                rows.append({**folder, "item_count": count})
            rows.sort(
                key=lambda row: (
                    0 if row["name"].lower() == GENERAL_FOLDER_NAME.lower() else 1,
                    row["created_at"],
                )
            )
            self._result = rows
            return
        raise AssertionError(f"Unexpected SQL in fake cursor: {query}")

    def fetchone(self):
        if isinstance(self._result, list):
            return None
        return self._result

    def fetchall(self):
        if isinstance(self._result, list):
            return self._result
        return []


class _FakeConn:
    def __init__(self) -> None:
        self.folders: list[dict] = []
        self.items: list[dict] = []
        self.folder_items: list[dict] = []

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)


def test_ensure_texts_general_creates_once() -> None:
    conn = _FakeConn()
    first = ensure_texts_general_folder_for_user(conn, user_id="user-1")
    second = ensure_texts_general_folder_for_user(conn, user_id="user-1")
    assert first["name"] == TEXTS_GENERAL_FOLDER_NAME
    assert first["id"] == second["id"]
    assert len(conn.folders) == 1


def test_orphans_create_general_and_attach() -> None:
    conn = _FakeConn()
    item_id = uuid4()
    conn.items.append(
        {"id": item_id, "user_id": "user-1", "category_id": "texts"},
    )
    folder = ensure_texts_general_folder_with_orphans(conn, user_id="user-1")
    assert folder is not None
    assert folder["name"] == TEXTS_GENERAL_FOLDER_NAME
    assert any(ref["item_id"] == item_id for ref in conn.folder_items)


def test_empty_category_still_gets_general_folder() -> None:
    conn = _FakeConn()
    rows = list_folders_for_user(
        conn, user_id="user-1", limit=50, offset=0, category_id="texts"
    )
    assert len(conn.folders) == 1
    assert conn.folders[0]["name"] == GENERAL_FOLDER_NAME
    assert rows[0]["name"] == GENERAL_FOLDER_NAME


def test_cannot_delete_general_folder() -> None:
    conn = _FakeConn()
    folder = ensure_texts_general_folder_for_user(conn, user_id="user-1")
    with pytest.raises(ForbiddenError, match="General folder cannot be removed"):
        delete_folder_for_user(conn, folder_id=folder["id"], user_id="user-1")
    assert len(conn.folders) == 1
