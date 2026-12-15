from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.auth import AuthenticatedUser, get_current_user
from app.main import create_app
from app.services import sync_suggestions as sync


def test_diff_finds_new_and_updated_but_not_unknown_baselines():
    item_a, item_b = uuid4(), uuid4()
    found = [
        {"id": "new-page", "title": "New", "version": "v1"},
        {"id": "edited", "title": "Edited", "version": "v2"},
        {"id": "same", "title": "Same", "version": "v1"},
        {"id": "no-baseline", "title": "First check", "version": "v9"},
    ]
    known = {"edited": (item_a, "v1"), "same": (item_b, "v1"), "no-baseline": (uuid4(), None)}
    changes = sync.diff_entries(found, known)
    assert [(change, entry["id"]) for change, entry, _ in changes] == [("new", "new-page"), ("updated", "edited")]
    assert changes[1][2] == item_a  # the update points at the Contexo item to refresh


def test_drive_files_have_no_versions_so_only_new_files_are_suggested():
    found = [{"id": "f1", "title": "a.png", "version": None}, {"id": "f2", "title": "b.png", "version": None}]
    assert [entry["id"] for _, entry, _ in sync.diff_entries(found, {"f1": (uuid4(), None)})] == ["f2"]


def test_sync_routes_require_auth_and_validate_scope(monkeypatch):
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/sync/updates").status_code == 401
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="owner", email=None, name=None, claims={})
    calls = []
    monkeypatch.setattr(sync, "check", lambda user_id, **kw: calls.append((user_id, kw)))
    monkeypatch.setattr(sync, "list_updates", lambda user_id: [{"provider": "notion", "target": "page", "id": "x", "name": "SHEEMA", "new_count": 1, "updated_count": 2}])
    with TestClient(app) as client:
        assert client.get("/api/v1/sync/updates").json()["total"] == 3
        assert client.post("/api/v1/sync/check", json={}).status_code == 200
        assert client.get("/api/v1/sync/suggestions").status_code == 400
        assert client.post("/api/v1/sync/apply", json={}).status_code == 400
    assert calls == [("owner", {"folder_id": None, "item_id": None, "include_pages": True})]


def test_only_importable_drive_files_are_suggested():
    assert sync.importable_drive_file("notes.pdf", "application/pdf", 3_000_000)
    assert sync.importable_drive_file("Plan", "application/vnd.google-apps.document", None)
    assert not sync.importable_drive_file("big.pdf", "application/pdf", 40_000_000)
    assert not sync.importable_drive_file("Index.tsx", "application/octet-stream", 400)
    assert not sync.importable_drive_file("clip.mp4", "video/mp4", 1_000)
    assert not sync.importable_drive_file("Form", "application/vnd.google-apps.form", None)


class _Cur:
    def __init__(self): self.calls = []
    def execute(self, sql, params=()): self.calls.append(("execute", sql, params))
    def executemany(self, sql, rows): self.calls.append(("executemany", sql, list(rows)))


def test_first_check_skips_what_was_already_there_later_checks_suggest_additions():
    changes = [("new", {"id": "FILE2", "title": "FILE2"}, None)]
    first = _Cur()
    sync._apply_diff(first, "u", "google_drive", "file", changes, baselined=False, folder_id="f")
    # Baseline: FILE2 existed at import but wasn't picked -> remembered as ignored, nothing suggested.
    assert len(first.calls) == 1 and "'ignored'" in first.calls[0][1] and first.calls[0][2][0][2] == "FILE2"
    later = _Cur()
    sync._apply_diff(later, "u", "google_drive", "file", [("new", {"id": "FILE4", "title": "FILE4"}, None)], baselined=True, folder_id="f")
    # After the baseline, FILE4 (added later) becomes a pending suggestion.
    assert len(later.calls) == 1 and later.calls[0][0] == "execute" and later.calls[0][2][3] == "FILE4"
