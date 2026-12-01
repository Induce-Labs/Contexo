"""Classify saved content into Phase 1 categories and Links source sections."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse


from app.services.taxonomy import CATEGORY_BY_CONTENT_TYPE, CONTENT_TYPES

_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".heic"}
_PDF_EXTENSIONS = {".pdf"}
_LINKEDIN_HOSTS = {"linkedin.com", "www.linkedin.com"}
_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
_X_HOSTS = {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}
_INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com", "instagr.am"}
_INSTAGRAM_POST_PATH = re.compile(r"/p/([A-Za-z0-9_-]+)")
_INSTAGRAM_REEL_PATH = re.compile(r"/(?:reel|reels)/([A-Za-z0-9_-]+)")


@dataclass(frozen=True)
class Classification:
    content_type: str
    category_id: str
    source_domain: str | None
    source_section: str | None


def _normalize_host(host: str | None) -> str | None:
    if not host:
        return None
    return host.lower().strip().rstrip(".")


def detect_source_section(source_url: str | None) -> tuple[str | None, str | None]:
    """Return (source_domain, source_section) for Links items.

    Unknown websites are never given their own section; they go to `websites`
    when the URL is a normal http(s) page, otherwise `others`.
    """
    if not source_url or not source_url.strip():
        return None, "others"
    try:
        parsed = urlparse(source_url.strip())
    except ValueError:
        return None, "others"
    host = _normalize_host(parsed.netloc)
    if not host:
        return None, "others"
    if host in _LINKEDIN_HOSTS or host.endswith(".linkedin.com"):
        return host, "linkedin"
    if host in _YOUTUBE_HOSTS or host.endswith(".youtube.com"):
        return host, "youtube"
    if host in _X_HOSTS or host.endswith(".twitter.com"):
        return host, "x"
    if host in _INSTAGRAM_HOSTS or host.endswith(".instagram.com"):
        return host, "instagram"
    if parsed.scheme in {"http", "https"}:
        return host, "websites"
    return host, "others"


def is_instagram_post_url(source_url: str | None) -> bool:
    """True for Instagram photo posts (/p/{code} and /{user}/p/{code}), not reels."""
    if not source_url or not source_url.strip():
        return False
    try:
        parsed = urlparse(source_url.strip())
    except ValueError:
        return False
    host = _normalize_host(parsed.netloc)
    if not host or not (host in _INSTAGRAM_HOSTS or host.endswith(".instagram.com")):
        return False
    return _INSTAGRAM_POST_PATH.search(parsed.path) is not None


def is_instagram_reel_url(source_url: str | None) -> bool:
    """True for Instagram reel URLs (/reel/{code} and /reels/{code})."""
    if not source_url or not source_url.strip():
        return False
    try:
        parsed = urlparse(source_url.strip())
    except ValueError:
        return False
    host = _normalize_host(parsed.netloc)
    if not host or not (host in _INSTAGRAM_HOSTS or host.endswith(".instagram.com")):
        return False
    return _INSTAGRAM_REEL_PATH.search(parsed.path) is not None


def classify_saved_item(
    *,
    source_url: str | None = None,
    mime_type: str | None = None,
    content_type_hint: str | None = None,
    has_selected_text: bool = False,
) -> Classification:
    """Automatically classify a capture/upload into a content format category."""
    if content_type_hint in CONTENT_TYPES:
        content_type = content_type_hint
    elif has_selected_text:
        content_type = "text"
    elif mime_type:
        lowered = mime_type.lower()
        if lowered == "application/pdf" or lowered.endswith("/pdf"):
            content_type = "pdf"
        elif lowered.startswith("image/"):
            content_type = "image"
        elif lowered.startswith("text/") and not source_url:
            content_type = "text"
        else:
            content_type = "link"
    else:
        path = ""
        if source_url:
            try:
                path = urlparse(source_url).path.lower()
            except ValueError:
                path = ""
        if any(path.endswith(ext) for ext in _PDF_EXTENSIONS):
            content_type = "pdf"
        elif any(path.endswith(ext) for ext in _IMAGE_EXTENSIONS):
            content_type = "image"
        else:
            content_type = "link"

    # Reels must stay Links even if a client wrongly sends content_type_hint=image.
    if is_instagram_reel_url(source_url):
        content_type = "link"
    # Photo posts belong in Images. Selected text on a post page keeps the text hint.
    elif content_type == "link" and is_instagram_post_url(source_url):
        content_type = "image"

    category_id = CATEGORY_BY_CONTENT_TYPE[content_type]
    source_domain = None
    source_section = None
    if content_type == "link":
        source_domain, source_section = detect_source_section(source_url)
    elif source_url:
        try:
            source_domain = _normalize_host(urlparse(source_url).netloc)
        except ValueError:
            source_domain = None

    return Classification(
        content_type=content_type,
        category_id=category_id,
        source_domain=source_domain,
        source_section=source_section,
    )

