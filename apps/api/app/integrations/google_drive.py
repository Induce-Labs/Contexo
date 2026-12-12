"""Google Drive change feed primitives; scope filtering belongs to the adapter."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.integrations.types import CursorInvalid, ProviderUnavailable, RateLimited, TokenExpired

_BASE = "https://www.googleapis.com/drive/v3/"
_MAX_PAGES = 1000


@dataclass(frozen=True)
class ChangeBatch:
    changes: list[dict]
    cursor: str


def _get(path: str, token: str, params: dict[str, str]) -> dict:
    try:
        response = httpx.get(_BASE + path, headers={"Authorization": f"Bearer {token}"}, params=params,
                             timeout=30, trust_env=False, follow_redirects=False)
        if response.status_code == 410:
            raise CursorInvalid("Google Drive change cursor is invalid")
        if response.status_code == 401:
            raise TokenExpired("Google Drive authorization expired")
        if response.status_code == 429:
            retry = response.headers.get("Retry-After", "")
            raise RateLimited(int(retry) if retry.isdigit() else None)
        response.raise_for_status()
        value = response.json()
        if not isinstance(value, dict):
            raise ValueError("invalid response")
        return value
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise ProviderUnavailable("Google Drive could not return its changes") from exc


class GoogleDriveChangeSource:
    def start_cursor(self, token: str) -> str:
        """Call before listing a selected folder's initial tree."""
        result = _get("changes/startPageToken", token, {"supportsAllDrives": "true"})
        cursor = result.get("startPageToken")
        if not isinstance(cursor, str) or not cursor:
            raise ProviderUnavailable("Google Drive returned no start cursor")
        return cursor

    def get_changes(self, token: str, root_id: str, cursor: str | None) -> ChangeBatch:
        """Read the account feed; the caller must restrict changes to the selected root."""
        if not root_id or not cursor:
            raise ValueError("A selected root and saved cursor are required")
        current = cursor
        seen: set[str] = set()
        changes: list[dict] = []
        for _ in range(_MAX_PAGES):
            if current in seen:
                raise ProviderUnavailable("Google Drive returned a repeated page token")
            seen.add(current)
            page = _get("changes", token, {"pageToken": current, "pageSize": "1000",
                "supportsAllDrives": "true", "includeItemsFromAllDrives": "true", "includeRemoved": "true",
                "fields": "nextPageToken,newStartPageToken,changes(changeType,driveId,fileId,removed,file(id,name,mimeType,parents,trashed,modifiedTime,size,webViewLink))"})
            rows = page.get("changes")
            if not isinstance(rows, list) or any(not isinstance(row, dict) or
                    not (isinstance(row.get("fileId"), str) or
                         (row.get("changeType") == "drive" and isinstance(row.get("driveId"), str))) for row in rows):
                raise ProviderUnavailable("Google Drive returned invalid changes")
            changes.extend(rows)
            next_page = page.get("nextPageToken")
            if isinstance(next_page, str) and next_page:
                current = next_page
                continue
            new_cursor = page.get("newStartPageToken")
            if not isinstance(new_cursor, str) or not new_cursor:
                raise ProviderUnavailable("Google Drive returned no continuation cursor")
            return ChangeBatch(changes, new_cursor)
        raise ProviderUnavailable("Google Drive returned too many change pages")
