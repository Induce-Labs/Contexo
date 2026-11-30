"""Link/image URL duplicate handling with placeholder title / thumbnail upgrades.

Kept separate from generic item create so platform UX rules do not grow inside
`create_item_for_user`'s main path.
"""

from __future__ import annotations

from typing import Any

import psycopg

from app.core.errors import ConflictError

_PLACEHOLDER_TITLES = {
    "",
    "youtube",
    "youtube video",
    "youtube channel",
    "youtube playlist",
    "linkedin",
    "instagram",
    "link",
}


def try_upgrade_or_conflict_existing_url_item(
    cur: psycopg.Cursor,
    *,
    user_id: str,
    content_type: str,
    source_url: str,
    title: str | None,
    extracted_text: str | None,
) -> dict[str, Any] | None:
    """If a same-type URL item exists, optionally upgrade title/thumb or raise Conflict.

    Returns the updated row when an upgrade was applied; None when no existing row.
    """
    cur.execute(
        """
        SELECT id, title, extracted_text, content_type
        FROM saved_items
        WHERE user_id = %s
          AND content_type = %s
          AND source_url = %s
        LIMIT 1
        """,
        (user_id, content_type, source_url),
    )
    existing = cur.fetchone()
    if not existing:
        return None

    incoming = (title or "").strip()
    stored = (existing.get("title") or "").strip()
    incoming_thumb = (extracted_text or "").strip()
    stored_text = (existing.get("extracted_text") or "").strip()
    stored_lower = stored.lower()
    title_is_placeholder = (
        stored_lower in _PLACEHOLDER_TITLES
        or stored_lower.startswith("http://")
        or stored_lower.startswith("https://")
    )
    title_is_real = bool(
        incoming
        and incoming.lower() not in _PLACEHOLDER_TITLES
        and not incoming.lower().startswith("http")
    )
    # Re-saving an Instagram profile (@handle + photo) replaces a wrong name or avatar.
    profile_resave = incoming.startswith("@") and " " not in incoming
    replace_title = (title_is_real and title_is_placeholder) or (
        profile_resave and incoming != stored
    )
    replace_thumb = incoming_thumb.startswith("https://") and (
        not stored_text.startswith("https://")
        or (profile_resave and incoming_thumb != stored_text)
    )
    if replace_title or replace_thumb:
        cur.execute(
            """
            UPDATE saved_items
            SET title = %s,
                extracted_text = %s,
                updated_at = now()
            WHERE id = %s AND user_id = %s
            RETURNING id, user_id, category_id, content_type, title, source_url,
                      source_domain, source_section, extracted_text, created_at, updated_at
            """,
            (
                incoming if replace_title else stored or incoming,
                incoming_thumb if replace_thumb else (stored_text or None),
                existing["id"],
                user_id,
            ),
        )
        updated = cur.fetchone()
        if updated:
            return dict(updated)

    raise ConflictError(
        "This page is already saved in Contexo",
        details={"item_id": str(existing["id"])},
    )
