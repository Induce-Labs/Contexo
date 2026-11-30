from uuid import uuid4

from app.services.folders import (
    TEXTS_GENERAL_FOLDER_NAME,
    ensure_texts_general_folder_for_user,
    ensure_texts_general_folder_with_orphans,
)


class _FakeCursor:
    def __init__(self, conn: "_FakeConn") -> None:
        self.conn = conn
        self._result = None

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: tuple | list | None = None) -> None:
        query = " ".join(sql.split())
        params = tuple(params or ())
        if "FROM saved_items" in query and "COUNT(*)" in query:
            count = sum(
                1
                for item in self.conn.items
                if item["user_id"] == params[0] and item["category_id"] == "texts"
            )
            self._result = {"count": count}
            return
        if "FROM folders" in query and "lower(name)" in query:
            for folder in self.conn.folders:
                if (
                    folder["user_id"] == params[0]
                    and folder["category_id"] == "texts"
                    and folder["parent_folder_id"] is None
                    and folder["name"].lower() == str(params[1]).lower()
                ):
                    self._result = folder
                    return
            self._result = None
            return
        if query.startswith("INSERT INTO folders"):
            row = {
                "id": uuid4(),
                "user_id": params[0],
                "category_id": "texts",
                "parent_folder_id": None,
                "name": params[1],
                "created_at": "now",
                "updated_at": "now",
            }
            self.conn.folders.append(row)
            self._result = row
            return
        if query.startswith("INSERT INTO folder_items") and "SELECT" in query:
            folder_id, user_id = params
            for item in self.conn.items:
                if item["user_id"] != user_id or item["category_id"] != "texts":
                    continue
                already = any(ref["item_id"] == item["id"] for ref in self.conn.folder_items)
                if already:
                    continue
                self.conn.folder_items.append({"folder_id": folder_id, "item_id": item["id"]})
            self._result = None
            return
        if query.startswith("INSERT INTO folder_items"):
            self.conn.folder_items.append({"folder_id": params[0], "item_id": params[1]})
            self._result = None
            return
        raise AssertionError(f"Unexpected SQL in fake cursor: {query}")

    def fetchone(self):
        return self._result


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


def test_no_texts_means_no_general_folder() -> None:
    conn = _FakeConn()
    folder = ensure_texts_general_folder_with_orphans(conn, user_id="user-1")
    assert folder is None
    assert conn.folders == []
