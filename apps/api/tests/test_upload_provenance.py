from __future__ import annotations

from contextlib import contextmanager
import hashlib
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api.routes import uploads
from app.services import extraction_worker


class FakeCursor:
    def __init__(self):
        self.row = None
        self.inserted_asset = None
        self.manifest_call = None
        self.content_version_id = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, sql, params=()):
        if "INSERT INTO saved_items" in sql:
            self.row = {"id": uuid4()}
        elif "SELECT source_url,metadata,content_type FROM saved_items" in sql:
            self.row = {"source_url": None, "metadata": {}, "content_type": "image"}
        elif "record_verified_uploaded_input" in sql:
            self.manifest_call = params
            self.content_version_id = uuid4()
            self.row = {"content_version_id": self.content_version_id}
        elif "INSERT INTO uploaded_assets" in sql:
            self.inserted_asset = params

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self):
        self.cursor_instance = FakeCursor()

    def cursor(self):
        return self.cursor_instance

    def commit(self):
        pass


class FakeStorage:
    def __init__(self):
        self.put = None
        self.deleted = None

    def put_object(self, **kwargs):
        self.put = kwargs

    def delete_object(self, **kwargs):
        self.deleted = kwargs


def test_uploaded_bytes_create_verified_content_version(monkeypatch):
    storage = FakeStorage()
    connection = FakeConnection()
    monkeypatch.setattr(uploads, "detect_upload_format", lambda *_: SimpleNamespace(group="images", mime="image/png"))
    monkeypatch.setattr(uploads, "get_storage_client", lambda: storage)
    monkeypatch.setattr(uploads, "get_storage_bucket", lambda: "assets")
    monkeypatch.setattr(uploads, "get_connection", lambda: contextmanager(lambda: (yield connection))())
    monkeypatch.setattr(uploads, "add_image_item_to_general_folder", lambda *args, **kwargs: None)

    body = b"exact uploaded bytes"
    result = uploads.store_file("auth-subject", "photo.png", body)

    assert result["size"] == len(body)
    assert storage.put["Body"] == body
    assert f"/sha256/{uploads.hashlib.sha256(body).hexdigest()}/" in storage.put["Key"]
    assert connection.cursor_instance.manifest_call is not None
    manifest = connection.cursor_instance.manifest_call[-1]
    assert '"content_hash": "' + uploads.hashlib.sha256(body).hexdigest() + '"' in manifest
    assert connection.cursor_instance.inserted_asset[2] == connection.cursor_instance.content_version_id


def test_worker_verifies_bytes_against_finalized_manifest(monkeypatch):
    raw = b"exact uploaded bytes"
    row = {
        "provenance_status": "verified",
        "finalized_at": object(),
        "storage_provider": "neon_object_storage",
        "bucket": "assets",
        "object_key": "owner/sha256/hash/mime/content",
        "mime_type": "image/png",
        "byte_size": len(raw),
        "hash_algorithm": "sha256",
        "content_hash": hashlib.sha256(raw).hexdigest(),
    }

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): return None
        def execute(self, *_): pass
        def fetchone(self): return row

    class Connection:
        def cursor(self): return Cursor()

    @contextmanager
    def connection(_settings, *, row_factory=None):
        yield Connection()

    monkeypatch.setattr(extraction_worker, "_worker_connect", connection)
    assert extraction_worker._verify_uploaded_input(
        SimpleNamespace(), owner_id="owner", item_id="item", content_version_id="version",
        object_key=row["object_key"], bucket="assets", mime_type="image/png", raw=raw,
    ) is True

    row["content_hash"] = "0" * 64
    with pytest.raises(extraction_worker.ExtractionError, match="no longer matches"):
        extraction_worker._verify_uploaded_input(
            SimpleNamespace(), owner_id="owner", item_id="item", content_version_id="version",
            object_key=row["object_key"], bucket="assets", mime_type="image/png", raw=raw,
        )
