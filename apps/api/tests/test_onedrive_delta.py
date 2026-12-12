import httpx
import pytest

from app.integrations.onedrive import OneDriveChangeSource
from app.integrations.types import CursorInvalid, ProviderUnavailable, RateLimited


def response(url, status, body, headers=None):
    return httpx.Response(status, json=body, headers=headers, request=httpx.Request("GET", url))


def test_delta_follows_all_pages_and_uses_last_item_state(monkeypatch):
    urls = []
    def get(url, **kwargs):
        urls.append(url)
        assert kwargs["headers"] == {"Authorization": "Bearer access"}
        if len(urls) == 1:
            return response(url, 200, {"value": [{"id": "a", "name": "old"}], "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/drive/delta?page=2"})
        return response(url, 200, {"value": [{"id": "a", "name": "new"}, {"id": "b", "deleted": {}}], "@odata.deltaLink": "https://graph.microsoft.com/v1.0/me/drive/delta?token=next"})
    monkeypatch.setattr("app.integrations.onedrive.httpx.get", get)
    batch = OneDriveChangeSource().get_changes("access", "selected-folder", None)
    assert urls[0] == "https://graph.microsoft.com/v1.0/me/drive/items/selected-folder/delta"
    assert [item["id"] for item in batch.items] == ["a", "b"]
    assert batch.items[0]["name"] == "new"
    assert batch.cursor.endswith("token=next")


def test_delta_rejects_untrusted_continuation_before_sending_token(monkeypatch):
    def get(url, **kwargs):
        return response(url, 200, {"value": [], "@odata.nextLink": "https://evil.example/steal"})
    monkeypatch.setattr("app.integrations.onedrive.httpx.get", get)
    with pytest.raises(ProviderUnavailable):
        OneDriveChangeSource().get_changes("access", "selected-folder", None)


@pytest.mark.parametrize(("status", "error"), [(410, CursorInvalid), (429, RateLimited)])
def test_delta_propagates_expiry_and_throttling(monkeypatch, status, error):
    monkeypatch.setattr("app.integrations.onedrive.httpx.get", lambda url, **kw: response(url, status, {}, {"Retry-After": "9"}))
    with pytest.raises(error) as exc:
        OneDriveChangeSource().get_changes("access", "selected-folder", None)
    if status == 429:
        assert exc.value.retry_after == 9
