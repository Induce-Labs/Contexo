import httpx
import pytest

from app.integrations.google_drive import GoogleDriveChangeSource
from app.integrations.types import CursorInvalid, ProviderUnavailable


def test_drive_collects_pages_and_returns_cursor_only_after_final_page(monkeypatch):
    calls = []
    def get(url, **kwargs):
        calls.append((url, kwargs["params"]))
        if url.endswith("startPageToken"):
            body = {"startPageToken": "start"}
        elif kwargs["params"]["pageToken"] == "start":
            body = {"changes": [{"fileId": "a"}], "nextPageToken": "page2"}
        else:
            body = {"changes": [{"fileId": "b", "removed": True}], "newStartPageToken": "next"}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))
    monkeypatch.setattr("app.integrations.google_drive.httpx.get", get)
    source = GoogleDriveChangeSource()
    cursor = source.start_cursor("access")
    batch = source.get_changes("access", "selected-folder", cursor)
    assert [change["fileId"] for change in batch.changes] == ["a", "b"]
    assert batch.cursor == "next"
    assert calls[0][0].endswith("changes/startPageToken")


def test_drive_rejects_repeated_page_tokens(monkeypatch):
    monkeypatch.setattr("app.integrations.google_drive.httpx.get", lambda url, **kw: httpx.Response(200, json={"changes": [], "nextPageToken": "same"}, request=httpx.Request("GET", url)))
    with pytest.raises(ProviderUnavailable):
        GoogleDriveChangeSource().get_changes("access", "selected-folder", "same")


def test_drive_expired_cursor_is_reported_without_data_changes(monkeypatch):
    monkeypatch.setattr("app.integrations.google_drive.httpx.get", lambda url, **kw: httpx.Response(410, request=httpx.Request("GET", url)))
    with pytest.raises(CursorInvalid):
        GoogleDriveChangeSource().get_changes("access", "selected-folder", "old")
