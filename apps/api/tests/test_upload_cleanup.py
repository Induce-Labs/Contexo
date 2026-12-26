"""A failed upload must never remove a stored file that an existing item refers to.

Uploads by one user share an object key when the bytes and type match, so a failed upload leaves the object
alone. No real storage, provider or database is used except in the last test, which needs a disposable one.
"""
from __future__ import annotations

import io
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.api.routes import cloud_imports, uploads
from app.services import telegram

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

PDF = b"%PDF-1.4\n% synthetic upload fixture\n"


class Storage:
    def __init__(self):
        self.objects: dict[tuple[str, str], bytes] = {}
        self.deleted: list[str] = []

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = Body

    def delete_object(self, Bucket, Key):
        self.deleted.append(Key)
        self.objects.pop((Bucket, Key), None)


class DatabaseDown(RuntimeError):
    pass


@pytest.fixture
def storage(monkeypatch):
    fake = Storage()
    monkeypatch.setattr(uploads, "get_storage_client", lambda: fake)
    monkeypatch.setattr(uploads, "get_storage_bucket", lambda: "images")
    monkeypatch.setattr(uploads, "get_documents_bucket", lambda: "documents")
    return fake


def _database_down(monkeypatch):
    @contextmanager
    def down():
        raise DatabaseDown("database unavailable")
        yield
    monkeypatch.setattr(uploads, "get_connection", down)


def _earlier_upload(storage, user, data=PDF, name="a.pdf"):
    """Put the object an earlier successful upload of these bytes would have left."""
    import hashlib
    mime = uploads.detect_upload_format(name, data).mime
    key = (f"{user}/sha256/{hashlib.sha256(data).hexdigest()}/"
           f"{hashlib.sha256(mime.encode()).hexdigest()[:12]}/content")
    storage.objects[("documents", key)] = data
    return ("documents", key)


def test_failed_manual_reupload_keeps_the_earlier_file(storage, monkeypatch):
    existing = _earlier_upload(storage, "user-1")
    _database_down(monkeypatch)
    with pytest.raises(DatabaseDown):
        uploads.store_file("user-1", "a.pdf", PDF)
    assert existing in storage.objects and storage.deleted == []


@pytest.mark.parametrize("fail_at", ["execute", "commit"])
def test_failure_during_the_database_work_keeps_the_file(storage, monkeypatch, fail_at):
    existing = _earlier_upload(storage, "user-1")

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def execute(self, *_):
            if fail_at == "execute":
                raise DatabaseDown("lost connection")
        def fetchone(self):
            return {"id": uuid4(), "content_version_id": uuid4(), "source_url": None,
                    "metadata": {}, "content_type": "pdf"}

    class Connection:
        def cursor(self): return Cursor()
        def commit(self):
            raise DatabaseDown("commit outcome unknown")

    @contextmanager
    def connection():
        yield Connection()
    monkeypatch.setattr(uploads, "get_connection", connection)
    with pytest.raises(DatabaseDown):
        uploads.store_file("user-1", "a.pdf", PDF)
    assert existing in storage.objects and storage.deleted == []


def test_failed_drive_import_keeps_the_earlier_file(storage, monkeypatch):
    existing = _earlier_upload(storage, "user-1")
    _database_down(monkeypatch)

    class NoneFound:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def cursor(self): return self
        def execute(self, *_): pass
        def fetchone(self): return None

    class Download:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def raise_for_status(self): pass
        def iter_bytes(self): yield PDF

    monkeypatch.setattr(cloud_imports, "get_connection", lambda: NoneFound())
    monkeypatch.setattr(cloud_imports, "_drive_headers", lambda user: {})
    monkeypatch.setattr(cloud_imports, "_drive_json",
                        lambda path, headers, params: {"id": "file1", "name": "a.pdf", "mimeType": "application/pdf"})
    monkeypatch.setattr(cloud_imports.httpx, "stream", lambda *a, **k: Download())
    result = cloud_imports.import_drive_files(cloud_imports.ImportDriveFiles(file_ids=["file1"]),
                                              SimpleNamespace(user_id="user-1"))
    assert result["imported"] == 0 and len(result["failed"]) == 1
    assert existing in storage.objects and storage.deleted == []


def test_failed_telegram_save_keeps_the_earlier_file(storage, monkeypatch):
    existing = _earlier_upload(storage, "user-1")
    _database_down(monkeypatch)
    monkeypatch.setattr(telegram, "get_bot", lambda: SimpleNamespace(download=lambda *a, **k: PDF))
    candidate = {"chat_id": 1, "message_id": 2, "telegram_user_id": 3, "message_date": None}
    with pytest.raises(DatabaseDown):
        telegram._save_item(None, "user-1", candidate, {"file": {"file_id": "f", "name": "a.pdf"}})
    assert existing in storage.objects and storage.deleted == []


@pytest.mark.skipif(not os.environ.get("CONTEXO_VERIFY_DATABASE"),
                    reason="CONTEXO_VERIFY_DATABASE is unset; a disposable database is required")
def test_identical_uploads_share_one_file_and_a_failed_third_keeps_it(storage, monkeypatch):
    from verify_brain_persistence import target
    with psycopg.connect(target(), row_factory=dict_row, autocommit=True) as conn, conn.transaction(force_rollback=True):
        conn.execute("GRANT contexo_api TO CURRENT_USER WITH SET TRUE")  # rolled back with the rest
        user = f"upload-fixture-{uuid4()}"
        conn.execute("INSERT INTO app_users(auth_subject) VALUES(%s)", (user,))

        @contextmanager
        def acting():
            with conn.transaction():
                conn.execute("SELECT set_config('app.auth_subject',%s,true)", (user,))
                conn.execute("SET LOCAL ROLE contexo_api")

                class Api:  # store_file commits; here the surrounding transaction is rolled back instead.
                    def cursor(self): return conn.cursor()
                    def commit(self): pass
                yield Api()
                conn.execute("RESET ROLE")

        monkeypatch.setattr(uploads, "get_connection", acting)
        first = uploads.store_file(user, "a.pdf", PDF)
        second = uploads.store_file(user, "copy.pdf", PDF)
        assert first["item_id"] != second["item_id"] and first["format"] == "pdfs" and first["size"] == len(PDF)
        keys = [r["storage_key"] for r in conn.execute(
            "SELECT storage_key FROM uploaded_assets WHERE item_id=ANY(%s::uuid[])",
            ([first["item_id"], second["item_id"]],)).fetchall()]
        assert len(keys) == 2 and keys[0] == keys[1] and len(storage.objects) == 1
        _database_down(monkeypatch)
        with pytest.raises(DatabaseDown):
            uploads.store_file(user, "third.pdf", PDF)
        assert ("documents", keys[0]) in storage.objects and storage.deleted == []
