"""Owner-scoped saved item access and creation with auto-classification."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg

from app.core.authorization import require_owned_row
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.services.classification import classify_saved_item


def get_item_for_user(
    conn: psycopg.Connection,
    *,
    item_id: UUID,
    user_id: str,
) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, user_id, category_id, content_type, title, source_url,
                   source_domain, source_section, extracted_text, created_at, updated_at
            FROM saved_items
            WHERE id = %s
            """,
            (item_id,),
        )
        row = cur.fetchone()
    return require_owned_row(row, requester_user_id=user_id, resource_label="item")


def list_items_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    limit: int,
    offset: int,
    category_id: str | None = None,
    source_section: str | None = None,
) -> list[dict[str, Any]]:
    clauses = ["user_id = %s"]
    params: list[object] = [user_id]
    if category_id:
        clauses.append("category_id = %s")
        params.append(category_id)
    if source_section:
        clauses.append("source_section = %s")
        params.append(source_section)
    params.extend([limit, offset])
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT id, user_id, category_id, content_type, title, source_url,
                   source_domain, source_section, extracted_text, created_at, updated_at
            FROM saved_items
            WHERE {" AND ".join(clauses)}
            ORDER BY created_at DESC
            LIMIT %s OFFSET %s
            """,
            tuple(params),
        )
        return list(cur.fetchall())


def create_item_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    title: str | None,
    source_url: str | None,
    extracted_text: str | None = None,
    mime_type: str | None = None,
    content_type_hint: str | None = None,
    has_selected_text: bool = False,
) -> dict[str, Any]:
    classification = classify_saved_item(
        source_url=source_url,
        mime_type=mime_type,
        content_type_hint=content_type_hint,
        has_selected_text=has_selected_text or bool(extracted_text and not source_url),
    )
    with conn.cursor() as cur:
        if classification.content_type == "text" and extracted_text:
            cur.execute(
                """
                SELECT id
                FROM saved_items
                WHERE user_id = %s
                  AND content_type = 'text'
                  AND COALESCE(source_url, '') = COALESCE(%s, '')
                  AND extracted_text = %s
                LIMIT 1
                """,
                (user_id, source_url, extracted_text),
            )
            existing = cur.fetchone()
            if existing:
                raise ConflictError(
                    "This text snippet is already saved in Contexo",
                    details={"item_id": str(existing["id"])},
                )
        elif source_url:
            # Match only the same content type. An Instagram photo post is an image
            # item, so an existing Links row with the same URL is left unchanged.
            cur.execute(
                """
                SELECT id, title, extracted_text, content_type
                FROM saved_items
                WHERE user_id = %s
                  AND content_type = %s
                  AND source_url = %s
                LIMIT 1
                """,
                (user_id, classification.content_type, source_url),
            )
            existing = cur.fetchone()
            if existing:
                incoming = (title or "").strip()
                stored = (existing.get("title") or "").strip()
                incoming_thumb = (extracted_text or "").strip()
                stored_text = (existing.get("extracted_text") or "").strip()
                stored_lower = stored.lower()
                title_is_placeholder = (
                    stored_lower
                    in {
                        "",
                        "youtube",
                        "youtube video",
                        "youtube channel",
                        "youtube playlist",
                        "linkedin",
                        "instagram",
                        "link",
                    }
                    or stored_lower.startswith("http://")
                    or stored_lower.startswith("https://")
                )
                title_is_real = bool(
                    incoming
                    and incoming.lower()
                    not in {
                        "youtube",
                        "youtube video",
                        "youtube channel",
                        "youtube playlist",
                        "linkedin",
                        "instagram",
                        "link",
                    }
                    and not incoming.lower().startswith("http")
                )
                replace_title = title_is_real and title_is_placeholder
                replace_thumb = incoming_thumb.startswith("https://") and not stored_text.startswith(
                    "https://"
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
        cur.execute(
            """
            INSERT INTO saved_items (
                user_id, category_id, content_type, title, source_url,
                source_domain, source_section, extracted_text
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id, user_id, category_id, content_type, title, source_url,
                      source_domain, source_section, extracted_text, created_at, updated_at
            """,
            (
                user_id,
                classification.category_id,
                classification.content_type,
                title,
                source_url,
                classification.source_domain,
                classification.source_section,
                extracted_text,
            ),
        )
        row = cur.fetchone()
        if not row:
            raise NotFoundError("Item was not created")

    if classification.category_id == "texts":
        # Late import avoids folders <-> items circular dependency.
        from app.services.folders import add_text_item_to_general_folder

        add_text_item_to_general_folder(
            conn,
            user_id=user_id,
            item_id=row["id"],
        )
    elif classification.category_id == "images":
        from app.services.folders import add_image_item_to_general_folder

        add_image_item_to_general_folder(
            conn,
            user_id=user_id,
            item_id=row["id"],
        )
    return row


def delete_item_for_user(
    conn: psycopg.Connection,
    *,
    item_id: UUID,
    user_id: str,
) -> None:
    get_item_for_user(conn, item_id=item_id, user_id=user_id)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM saved_items WHERE id = %s AND user_id = %s", (item_id, user_id))
        if cur.rowcount != 1:
            raise ForbiddenError("You do not have access to this item")


def search_items_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    query: str,
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    if not query.strip():
        raise NotFoundError("Search query is required")
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, user_id, category_id, content_type, title, source_url,
                   source_domain, source_section, extracted_text, created_at, updated_at,
                   ts_rank(search_vector, plainto_tsquery('english', %s)) AS rank
            FROM saved_items
            WHERE user_id = %s
              AND search_vector @@ plainto_tsquery('english', %s)
            ORDER BY rank DESC, created_at DESC
            LIMIT %s OFFSET %s
            """,
            (query, user_id, query, limit, offset),
        )
        return list(cur.fetchall())


def count_items_by_category(
    conn: psycopg.Connection,
    *,
    user_id: str,
) -> dict[str, int]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT category_id, COUNT(*)::int AS item_count
            FROM saved_items
            WHERE user_id = %s
            GROUP BY category_id
            """,
            (user_id,),
        )
        return {str(row["category_id"]): int(row["item_count"]) for row in cur.fetchall()}


def count_link_source_sections(
    conn: psycopg.Connection,
    *,
    user_id: str,
) -> dict[str, int]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT COALESCE(source_section, 'others') AS source_section,
                   COUNT(*)::int AS item_count
            FROM saved_items
            WHERE user_id = %s AND category_id = 'links'
            GROUP BY COALESCE(source_section, 'others')
            """,
            (user_id,),
        )
        return {str(row["source_section"]): int(row["item_count"]) for row in cur.fetchall()}
