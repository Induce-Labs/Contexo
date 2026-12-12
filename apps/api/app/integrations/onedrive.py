"""Read OneDrive Personal delta pages without advancing a stored cursor."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote, urlparse

import httpx

from app.integrations.types import CursorInvalid, ProviderUnavailable, RateLimited, RevokedAccess

_MAX_PAGES = 1000


@dataclass(frozen=True)
class DeltaBatch:
    items: list[dict]
    cursor: str


def _safe_link(value: str) -> str:
    parsed = urlparse(value)
    try:
        valid_port = parsed.port in (None, 443)
    except ValueError:
        valid_port = False
    if (parsed.scheme != "https" or parsed.hostname != "graph.microsoft.com" or not valid_port
            or parsed.username or parsed.password or parsed.fragment or not parsed.path.startswith("/v1.0/")):
        raise ProviderUnavailable("The provider returned an invalid continuation link")
    return value


class OneDriveChangeSource:
    def get_changes(self, token: str, root_id: str, cursor: str | None) -> DeltaBatch:
        """Collect all pages; the caller persists the final cursor with its changes."""
        if not isinstance(root_id, str) or not root_id or len(root_id) > 512 or root_id in (".", ".."):
            raise ValueError("root_id must identify the selected OneDrive folder")
        url = _safe_link(cursor) if cursor else f"https://graph.microsoft.com/v1.0/me/drive/items/{quote(root_id, safe='')}/delta"
        seen_links: set[str] = set()
        items: dict[str, dict] = {}
        for _ in range(_MAX_PAGES):
            if url in seen_links:
                raise ProviderUnavailable("The provider returned a repeated continuation link")
            seen_links.add(url)
            try:
                response = httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=30, trust_env=False, follow_redirects=False)
                if response.status_code == 410:
                    raise CursorInvalid("OneDrive delta cursor expired")
                if response.status_code in (401, 403):
                    raise RevokedAccess("OneDrive access is unavailable")
                if response.status_code == 429:
                    retry = response.headers.get("Retry-After", "")
                    raise RateLimited(int(retry) if retry.isdigit() else None)
                response.raise_for_status()
                page = response.json()
                if not isinstance(page, dict) or not isinstance(page.get("value"), list):
                    raise ValueError("invalid page")
                for item in page["value"]:
                    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
                        raise ValueError("invalid item")
                    items[item["id"]] = item
                next_link, delta_link = page.get("@odata.nextLink"), page.get("@odata.deltaLink")
                if next_link is not None and delta_link is not None:
                    raise ValueError("ambiguous continuation")
                if isinstance(next_link, str) and next_link:
                    url = _safe_link(next_link)
                    continue
                if isinstance(delta_link, str) and delta_link:
                    return DeltaBatch(list(items.values()), _safe_link(delta_link))
                raise ValueError("missing continuation")
            except (httpx.HTTPError, ValueError, TypeError) as exc:
                raise ProviderUnavailable("OneDrive could not return its changes") from exc
        raise ProviderUnavailable("OneDrive returned too many change pages")
