from types import SimpleNamespace

import pytest

from app.core import db


def settings(**overrides):
    values = dict(database_url="postgresql://owner:secret@localhost/db", database_api_url="postgresql://api:secret@localhost/db", database_worker_url="postgresql://worker:secret@localhost/db", extraction_dispatcher_database_url=None, extraction_processor_database_url=None)
    values.update(overrides)
    return SimpleNamespace(**values)


def test_extraction_credentials_fail_closed(monkeypatch):
    monkeypatch.setattr(db, "get_settings", lambda: settings())
    for role in ("dispatcher", "processor"):
        with pytest.raises(db.DatabaseNotConfiguredError):
            db.get_extraction_database_url(role)


@pytest.mark.parametrize("url", ["postgresql://owner:other@localhost/db", "postgresql://worker:other@localhost/db", "postgresql://api:other@localhost/db", "invalid"])
def test_extraction_rejects_broad_roles(monkeypatch, url):
    monkeypatch.setattr(db, "get_settings", lambda: settings(extraction_dispatcher_database_url=url))
    with pytest.raises(db.DatabaseNotConfiguredError):
        db.get_extraction_database_url("dispatcher")


def test_separate_roles_and_distinct_credentials(monkeypatch):
    dispatcher = "postgresql://dispatch:secret@localhost/db"
    processor = "postgresql://process:secret@localhost/db"
    monkeypatch.setattr(db, "get_settings", lambda: settings(extraction_dispatcher_database_url=dispatcher, extraction_processor_database_url=processor))
    assert db.get_extraction_database_url("dispatcher") == dispatcher
    assert db.get_extraction_database_url("processor") == processor
    monkeypatch.setattr(db, "get_settings", lambda: settings(extraction_dispatcher_database_url=dispatcher, extraction_processor_database_url=dispatcher))
    with pytest.raises(db.DatabaseNotConfiguredError):
        db.get_extraction_database_url("processor")
