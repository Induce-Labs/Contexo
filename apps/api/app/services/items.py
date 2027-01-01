"""Owner-scoped saved item access and creation with auto-classification."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import psycopg

from app.core.authorization import require_owned_row
from app.core.errors import AppError, ConflictError, ForbiddenError, NotFoundError
from app.services.category_hooks import on_item_created
from app.services.classification import classify_saved_item
from app.services import item_content
from app.services.link_dedup import try_upgrade_or_conflict_existing_url_item
from app.services.sync_schema import sync_schema_ready


def get_item_for_user(
    conn: psycopg.Connection,
    *,
    item_id: UUID,
    user_id: str,
    include_extracted_text: bool = False,
) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, user_id, category_id, content_type, title, source_url,
                   source_domain, source_section,
                   CASE WHEN %s THEN extracted_text ELSE NULL END AS extracted_text,
                   created_at, updated_at
            FROM saved_items
            WHERE id = %s
            """,
            (include_extracted_text, item_id),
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
        if category_id == "texts":
            clauses.append("NOT EXISTS (SELECT 1 FROM notion_imported_pages np WHERE np.item_id = saved_items.id AND np.parent_item_id IS NOT NULL)")
            clauses.append("NOT EXISTS (SELECT 1 FROM imported_folder_items fi JOIN provider_imported_folders f ON f.id=fi.folder_id WHERE fi.item_id=saved_items.id AND f.user_id=saved_items.user_id)")
    if source_section:
        clauses.append("COALESCE(source_section, 'others') = %s" if category_id == "links" else "source_section = %s")
        params.append(source_section)
    params.extend([limit, offset])
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT id, user_id, category_id, content_type, title, source_url,
                   source_domain, source_section, left(extracted_text,500) AS extracted_text, created_at, updated_at
            FROM saved_items
            WHERE {" AND ".join(clauses)}
            ORDER BY created_at DESC
            LIMIT %s OFFSET %s
            """,
            tuple(params),
        )
        return list(cur.fetchall())


def list_recent_items_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    """List recent user-initiated saves/imports; background edits do not reorder them."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, user_id, category_id, content_type, title, source_url,
                   source_domain, source_section, extracted_text, created_at,
                   updated_at, activity_at, notion_subpage
            FROM (
                SELECT i.id, i.user_id, i.category_id, i.content_type, i.title, i.source_url,
                       i.source_domain, i.source_section,
                       left(i.extracted_text,500) AS extracted_text,
                       i.created_at, i.updated_at, i.activity_at,
                       EXISTS (SELECT 1 FROM notion_imported_pages np WHERE np.item_id = i.id AND np.parent_item_id IS NOT NULL) AS notion_subpage
                FROM saved_items i
                WHERE i.user_id = %s AND i.activity_at IS NOT NULL
                  -- Items from a whole-folder import sit inside the folder card; files picked on their own still show singly.
                  AND NOT EXISTS (SELECT 1 FROM imported_folder_items fi JOIN provider_imported_folders f ON f.id = fi.folder_id WHERE fi.item_id = i.id AND f.user_id = i.user_id AND NOT fi.picked_individually)
                  -- Subpages imported together with their parent stay inside it; ones picked on their own later still show.
                  AND NOT EXISTS (SELECT 1 FROM notion_imported_pages np JOIN saved_items p ON p.id = np.parent_item_id
                                  WHERE np.item_id = i.id AND abs(extract(epoch FROM i.created_at - p.created_at)) < 120)
                UNION ALL
                -- source_section carries the folder's provider (notion / google_drive) so cards can colour it.
                SELECT f.id, f.user_id, 'imported-folders'::text, 'folder'::text, f.name, NULL::text,
                       NULL::text, f.provider, NULL::text, f.created_at, f.updated_at, f.updated_at, false
                FROM provider_imported_folders f WHERE f.user_id = %s
                  -- A folder holding only individually picked files would just repeat them in Recents.
                  AND (NOT EXISTS (SELECT 1 FROM imported_folder_items fi WHERE fi.folder_id = f.id)
                       OR EXISTS (SELECT 1 FROM imported_folder_items fi WHERE fi.folder_id = f.id AND NOT fi.picked_individually))
            ) recent
            ORDER BY activity_at DESC, created_at DESC
            LIMIT %s OFFSET %s
            """,
            (user_id, user_id, limit, offset),
        )
        return list(cur.fetchall())


def _clean_indexed_text(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = " ".join(value.split()).replace("\x00", "")
    if not cleaned:
        return None
    return cleaned[:20000]


def _index_metadata(content_type: str, indexed_text: str | None) -> str:
    """Indexing is synchronous. A missing PDF body does not block the save."""
    if content_type == "pdf" and not indexed_text:
        return json.dumps(
            {
                "index_status": "partial",
                "index_error": (
                    "PDF body text was not provided, so only the title and source are searchable. "
                    "The saved item was kept."
                ),
            }
        )
    return json.dumps({"index_status": "ready", "index_error": None})


def create_item_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    title: str | None,
    source_url: str | None,
    extracted_text: str | None = None,
    indexed_text: str | None = None,
    mime_type: str | None = None,
    content_type_hint: str | None = None,
    has_selected_text: bool = False,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    classification = classify_saved_item(
        source_url=source_url,
        mime_type=mime_type,
        content_type_hint=content_type_hint,
        has_selected_text=has_selected_text or bool(extracted_text and not source_url),
    )
    indexed_text = _clean_indexed_text(indexed_text)
    with conn.cursor() as cur:
        # The duplicate checks below are check-then-insert, so two saves of the same text or page must not overlap.
        # Keyed on what is being saved: an import holds this until it commits, and must not block other saves.
        duplicate_text = extracted_text if classification.content_type == "text" else None
        if duplicate_text or source_url:
            key = json.dumps(["item-save", str(user_id), source_url or "", duplicate_text or ""])
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))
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
            upgraded = try_upgrade_or_conflict_existing_url_item(
                cur,
                user_id=user_id,
                content_type=classification.content_type,
                source_url=source_url,
                title=title,
                extracted_text=extracted_text,
            )
            if upgraded is not None:
                if indexed_text:
                    cur.execute(
                        """
                        UPDATE saved_items
                        SET indexed_text = %s,
                            metadata = metadata || %s::jsonb,
                            updated_at = now()
                        WHERE id = %s AND user_id = %s
                          AND coalesce(indexed_text, '') = ''
                        """,
                        (
                            indexed_text,
                            _index_metadata(classification.content_type, indexed_text),
                            upgraded["id"],
                            user_id,
                        ),
                    )
                return upgraded
        cur.execute(
            """
            INSERT INTO saved_items (
                user_id, category_id, content_type, title, source_url,
                source_domain, source_section, extracted_text, indexed_text, metadata, activity_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, now())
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
                indexed_text,
                json.dumps({**json.loads(_index_metadata(classification.content_type, indexed_text)), **(metadata or {})}),
            ),
        )
        row = cur.fetchone()
        if not row:
            raise NotFoundError("Item was not created")

    on_item_created(conn, user_id=user_id, item_row=dict(row))
    return row


def update_item_title_for_user(
    conn: psycopg.Connection,
    *,
    item_id: UUID,
    user_id: str,
    title: str,
) -> dict[str, Any]:
    """Rename a saved item. Ownership is required; search_vector updates from title."""
    get_item_for_user(conn, item_id=item_id, user_id=user_id)
    cleaned = " ".join(title.split())
    if not cleaned:
        raise AppError("Title cannot be empty", code="invalid_title", status_code=422)
    if len(cleaned) > 500:
        raise AppError("Title must be 500 characters or fewer", code="invalid_title", status_code=422)
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE saved_items
            SET title = %s, updated_at = now()
            WHERE id = %s AND user_id = %s
            RETURNING id, user_id, category_id, content_type, title, source_url,
                      source_domain, source_section, extracted_text, created_at, updated_at
            """,
            (cleaned, item_id, user_id),
        )
        row = cur.fetchone()
        if not row:
            raise ForbiddenError("You do not have access to this item")
    return row


def mark_item_user_activity(
    conn: psycopg.Connection,
    *,
    item_id: UUID,
    user_id: str,
) -> None:
    """Record a user-triggered import/re-add without creating another item."""
    get_item_for_user(conn, item_id=item_id, user_id=user_id)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE saved_items SET activity_at = now() WHERE id = %s AND user_id = %s",
            (item_id, user_id),
        )


def delete_item_for_user(
    conn: psycopg.Connection,
    *,
    item_id: UUID,
    user_id: str,
) -> None:
    get_item_for_user(conn, item_id=item_id, user_id=user_id)
    if delete_items_for_user(conn, item_ids=[item_id], user_id=user_id) != 1:
        raise ForbiddenError("You do not have access to this item")


def delete_items_for_user(conn: psycopg.Connection, *, item_ids: list[UUID], user_id: str) -> int:
    """Delete owned items in bulk; returns how many were removed."""
    with conn.cursor() as cur:
        if sync_schema_ready(conn):
            try:
                with conn.transaction():  # savepoint: bookkeeping must never block the delete
                    # Removed in Contexo stays removed: remember the source page/file so sync never suggests it again.
                    cur.execute("""INSERT INTO import_suggestions(user_id,provider,change,external_id,kind,title,status)
                                   SELECT %s,'notion','new',n.notion_id,'page',COALESCE(i.title,''),'ignored'
                                   FROM notion_imported_pages n JOIN saved_items i ON i.id=n.item_id WHERE n.item_id=ANY(%s) AND n.user_id=%s
                                   UNION ALL
                                   SELECT %s,'google_drive','new',i.metadata->>'google_drive_file_id','file',COALESCE(i.title,''),'ignored'
                                   FROM saved_items i WHERE i.id=ANY(%s) AND i.user_id=%s AND i.metadata ? 'google_drive_file_id'
                                   ON CONFLICT (user_id,provider,external_id,change) DO UPDATE SET status='ignored',updated_at=now()""",
                                (user_id, item_ids, user_id, user_id, item_ids, user_id))
            except psycopg.Error:
                pass
        # Suppress an item removed locally from a selected folder; remove a direct-file
        # selection. In either case the source file itself stays in Google Drive.
        cur.execute("""UPDATE sync_states AS st SET status='deleted',metadata=st.metadata || '{"user_removed":true}'::jsonb
                      FROM connected_accounts AS c WHERE st.item_id=ANY(%s) AND c.id=st.connected_account_id
                        AND c.user_id=%s""", (item_ids, user_id))
        cur.execute("""DELETE FROM sync_selections AS s USING sync_states AS st, connected_accounts AS c
                      WHERE st.item_id=ANY(%s) AND st.selection_id=s.id AND s.resource_type='file'
                        AND c.id=st.connected_account_id AND c.user_id=%s""", (item_ids, user_id))
    return _remove_items(conn, item_ids, user_id)


def _remove_items(conn: psycopg.Connection, item_ids: list[UUID], user_id: str) -> int:
    """Remove the rows, including extraction records nothing else uses (db/migrations/080)."""
    with conn.cursor() as cur:
        cur.execute("SELECT to_regprocedure('public.purge_saved_items(uuid[])') IS NOT NULL AS ready")
        if not cur.fetchone()["ready"]:  # Database not migrated yet: only never-extracted items can be deleted.
            cur.execute("DELETE FROM saved_items WHERE id = ANY(%s) AND user_id = %s", (item_ids, user_id))
            return cur.rowcount
        for attempt in range(3):
            try:
                with conn.transaction():
                    # Two deletes of items sharing an extraction must take turns from the start: the first can hand
                    # a new job to the survivor, and the second has to see it when it locks jobs, or a worker
                    # takes that job and the two deadlock.
                    cur.execute("""SELECT pg_advisory_xact_lock(hashtextextended('purge-extraction:' || q.id::text, 0))
                                   FROM (SELECT extraction_id AS id FROM extraction_input_bindings WHERE item_id = ANY(%s)
                                         UNION SELECT id FROM extraction_identities WHERE source_item_id = ANY(%s)
                                         ORDER BY id) q""", (item_ids, item_ids))
                    # The function derives the owner from the authenticated subject, and ignores other ids.
                    cur.execute("SELECT purge_saved_items(ARRAY(SELECT id FROM saved_items "
                                "WHERE id = ANY(%s) AND user_id = %s)) AS removed", (item_ids, user_id))
                    return cur.fetchone()["removed"]
            except psycopg.errors.DeadlockDetected:
                # A worker or Space change on the same item held locks the other way round.
                if attempt == 2:
                    raise


def _like_pattern(query: str) -> str:
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search_items_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    query: str,
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    """Owner-scoped full-text search. Every saved item is eligible, including future synced rows.

    Matches titles, sites and saved text, and the text read from files and pages held in the user's Spaces.
    """
    cleaned = " ".join(query.split())
    if not cleaned:
        raise AppError("Search query is required", code="invalid_query", status_code=422)
    pattern = _like_pattern(cleaned)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH content_matches AS MATERIALIZED (""" + item_content.MATCHING_ITEMS + """)
                SELECT id, user_id, category_id, content_type, title, source_url,
                       source_domain, source_section,
                       left(extracted_text,500) AS extracted_text,
                       created_at, updated_at,
                       ts_rank(
                           search_vector,
                           websearch_to_tsquery('english', %(query)s)
                       ) AS rank
                FROM saved_items
                WHERE user_id = %(user)s
                  AND (
                    search_vector @@ websearch_to_tsquery('english', %(query)s)
                    OR search_vector @@ plainto_tsquery('simple', %(query)s)
                    OR source_domain ILIKE %(pattern)s ESCAPE '\\'
                    OR coalesce(title, '') ILIKE %(pattern)s ESCAPE '\\'
                    OR coalesce(source_section, '') ILIKE %(pattern)s ESCAPE '\\'
                    OR id IN (SELECT item_id FROM content_matches)
                  )
                ORDER BY rank DESC, created_at DESC, id
                LIMIT %(limit)s OFFSET %(offset)s
                """,
                {"query": cleaned, "user": user_id, "pattern": pattern, "limit": limit, "offset": offset},
            )
            return list(cur.fetchall())
    except psycopg.Error as exc:
        raise AppError(
            f"Search query could not be parsed: {exc}",
            code="invalid_query",
            status_code=422,
            details={"query": cleaned},
        ) from exc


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
