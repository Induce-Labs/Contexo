"""Owner-scoped folder access, creation, membership, and uploads."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg

from app.core.authorization import require_owned_row
from app.core.errors import AppError, ForbiddenError
from app.services.items import create_item_for_user, get_item_for_user


VALID_CATEGORY_IDS = {"links", "images", "texts", "pdfs"}
GENERAL_FOLDER_NAME = "General"
TEXTS_GENERAL_FOLDER_NAME = GENERAL_FOLDER_NAME
IMAGES_GENERAL_FOLDER_NAME = GENERAL_FOLDER_NAME


def get_folder_for_user(
    conn: psycopg.Connection,
    *,
    folder_id: UUID,
    user_id: str,
) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, user_id, category_id, parent_folder_id, name, system_format, created_at, updated_at
            FROM collection_folders
            WHERE id = %s
            """,
            (folder_id,),
        )
        row = cur.fetchone()
    return require_owned_row(row, requester_user_id=user_id, resource_label="folder")


def list_folders_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    limit: int,
    offset: int,
    category_id: str | None = None,
    parent_folder_id: UUID | None = None,
    root_only: bool = False,
) -> list[dict[str, Any]]:
    # Every category keeps a root General folder, even when it is empty.
    if category_id in VALID_CATEGORY_IDS:
        _ensure_general_folder_for_category(conn, user_id=user_id, category_id=category_id)
        if category_id in ("texts", "images", "pdfs"):
            _attach_unfiled_items_to_general(
                conn, user_id=user_id, category_id=category_id
            )

    clauses = ["f.user_id = %s"]
    where_params: list[object] = [user_id]
    if category_id:
        clauses.append("f.category_id = %s")
        where_params.append(category_id)
    if parent_folder_id is not None:
        clauses.append("f.parent_folder_id = %s")
        where_params.append(parent_folder_id)
    elif root_only:
        clauses.append("f.parent_folder_id IS NULL")
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT f.id, f.user_id, f.category_id, f.parent_folder_id, f.name,
                   f.created_at, f.updated_at,
                   COALESCE(counts.item_count, 0)::int AS item_count
            FROM collection_folders f
            LEFT JOIN (
                SELECT fi.folder_id, COUNT(*)::int AS item_count
                FROM collection_folder_items fi
                JOIN saved_items i ON i.id = fi.item_id
                WHERE i.user_id = %s
                GROUP BY fi.folder_id
            ) counts ON counts.folder_id = f.id
            WHERE {" AND ".join(clauses)}
            ORDER BY
                CASE
                    WHEN lower(f.name) = lower(%s) AND f.parent_folder_id IS NULL THEN 0
                    ELSE 1
                END,
                f.created_at DESC
            LIMIT %s OFFSET %s
            """,
            tuple([user_id, *where_params, GENERAL_FOLDER_NAME, limit, offset]),
        )
        return list(cur.fetchall())


def _ensure_general_folder_for_category(
    conn: psycopg.Connection,
    *,
    user_id: str,
    category_id: str,
) -> dict[str, Any]:
    """Return the user's root General folder for a category, creating it if needed."""
    with conn.cursor() as cur:
        for locked in (False, True):
            if locked:
                # Only when it is missing: two first visits at once must not both create it.
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"general-folder:{user_id}:{category_id}",))
            cur.execute(
                """
                SELECT id, user_id, category_id, parent_folder_id, name, created_at, updated_at
                FROM collection_folders
                WHERE user_id = %s
                  AND category_id = %s
                  AND parent_folder_id IS NULL
                  AND lower(name) = lower(%s)
                ORDER BY created_at ASC
                LIMIT 1
                """,
                (user_id, category_id, GENERAL_FOLDER_NAME),
            )
            existing = cur.fetchone()
            if existing:
                return existing
        cur.execute(
            """
            INSERT INTO collection_folders (user_id, category_id, parent_folder_id, name)
            VALUES (%s, %s, NULL, %s)
            RETURNING id, user_id, category_id, parent_folder_id, name, created_at, updated_at
            """,
            (user_id, category_id, GENERAL_FOLDER_NAME),
        )
        row = cur.fetchone()
        if not row:
            raise AppError(
                f"Could not create {category_id} General folder",
                code="create_failed",
                status_code=500,
            )
        return row


def ensure_texts_general_folder_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
) -> dict[str, Any]:
    """Return the user's root Texts/General folder, creating it if needed."""
    return _ensure_general_folder_for_category(conn, user_id=user_id, category_id="texts")


def ensure_images_general_folder_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
) -> dict[str, Any]:
    """Return the user's root Images/General folder, creating it if needed."""
    return _ensure_general_folder_for_category(conn, user_id=user_id, category_id="images")


def _attach_unfiled_items_to_general(
    conn: psycopg.Connection,
    *,
    user_id: str,
    category_id: str,
) -> dict[str, Any]:
    """Attach items that are not in any folder to the category General folder."""
    folder = _ensure_general_folder_for_category(
        conn, user_id=user_id, category_id=category_id
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO collection_folder_items (folder_id, item_id)
            SELECT %s, i.id
            FROM saved_items i
            WHERE i.user_id = %s
              AND i.category_id = %s
              AND NOT EXISTS (
                  SELECT 1 FROM collection_folder_items fi WHERE fi.item_id = i.id
              )
            ON CONFLICT (folder_id, item_id) DO NOTHING
            """,
            (folder["id"], user_id, category_id),
        )
    return folder


def _ensure_general_folder_with_orphans(
    conn: psycopg.Connection,
    *,
    user_id: str,
    category_id: str,
) -> dict[str, Any]:
    """Ensure General exists and attach unfiled items for the category."""
    return _attach_unfiled_items_to_general(
        conn, user_id=user_id, category_id=category_id
    )


def ensure_texts_general_folder_with_orphans(
    conn: psycopg.Connection,
    *,
    user_id: str,
) -> dict[str, Any]:
    """Ensure Texts General exists and attach unfiled text items."""
    return _ensure_general_folder_with_orphans(
        conn, user_id=user_id, category_id="texts"
    )


def ensure_images_general_folder_with_orphans(
    conn: psycopg.Connection,
    *,
    user_id: str,
) -> dict[str, Any]:
    """Ensure Images General exists and attach unfiled image items."""
    return _ensure_general_folder_with_orphans(
        conn, user_id=user_id, category_id="images"
    )


def ensure_pdfs_general_folder_with_orphans(
    conn: psycopg.Connection,
    *,
    user_id: str,
) -> dict[str, Any]:
    """Ensure PDFs General exists and attach unfiled PDF items."""
    return _ensure_general_folder_with_orphans(
        conn, user_id=user_id, category_id="pdfs"
    )


def add_text_item_to_general_folder(
    conn: psycopg.Connection,
    *,
    user_id: str,
    item_id: UUID,
) -> None:
    folder = ensure_texts_general_folder_for_user(conn, user_id=user_id)
    add_item_to_folder_for_user(
        conn,
        folder_id=folder["id"],
        item_id=item_id,
        user_id=user_id,
    )


def add_image_item_to_general_folder(
    conn: psycopg.Connection,
    *,
    user_id: str,
    item_id: UUID,
) -> None:
    folder = ensure_images_general_folder_for_user(conn, user_id=user_id)
    add_item_to_folder_for_user(
        conn,
        folder_id=folder["id"],
        item_id=item_id,
        user_id=user_id,
    )


def ensure_pdfs_general_folder_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
) -> dict[str, Any]:
    """Return the user's root PDFs/General folder, creating it if needed."""
    return _ensure_general_folder_for_category(conn, user_id=user_id, category_id="pdfs")


def add_pdf_item_to_general_folder(
    conn: psycopg.Connection,
    *,
    user_id: str,
    item_id: UUID,
) -> None:
    folder = ensure_pdfs_general_folder_for_user(conn, user_id=user_id)
    add_item_to_folder_for_user(
        conn,
        folder_id=folder["id"],
        item_id=item_id,
        user_id=user_id,
    )


def create_folder_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    category_id: str,
    name: str,
    parent_folder_id: UUID | None = None,
) -> dict[str, Any]:
    cleaned = name.strip()
    if not cleaned:
        raise AppError("Folder name is required", code="validation_error", status_code=422)
    if category_id not in VALID_CATEGORY_IDS:
        raise AppError("Invalid category_id", code="validation_error", status_code=422)
    if parent_folder_id is None and cleaned.lower() == GENERAL_FOLDER_NAME.lower():
        raise AppError(
            "General is a built-in folder. Choose a different name.",
            code="validation_error",
            status_code=422,
        )
    if parent_folder_id is not None:
        parent = get_folder_for_user(conn, folder_id=parent_folder_id, user_id=user_id)
        if parent["category_id"] != category_id:
            raise AppError(
                "Subfolder category must match parent folder category",
                code="validation_error",
                status_code=422,
            )
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO collection_folders (user_id, category_id, parent_folder_id, name)
            VALUES (%s, %s, %s, %s)
            RETURNING id, user_id, category_id, parent_folder_id, name, created_at, updated_at
            """,
            (user_id, category_id, parent_folder_id, cleaned),
        )
        row = cur.fetchone()
        if not row:
            raise AppError("Folder was not created", code="create_failed", status_code=500)
    return row


def add_item_to_folder_for_user(
    conn: psycopg.Connection,
    *,
    folder_id: UUID,
    item_id: UUID,
    user_id: str,
) -> None:
    folder = get_folder_for_user(conn, folder_id=folder_id, user_id=user_id)
    item = get_item_for_user(conn, item_id=item_id, user_id=user_id)
    if folder["category_id"] != item["category_id"]:
        raise AppError(
            "Item category must match folder category",
            code="validation_error",
            status_code=422,
        )
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO collection_folder_items (folder_id, item_id)
            VALUES (%s, %s)
            ON CONFLICT (folder_id, item_id) DO NOTHING
            """,
            (folder_id, item_id),
        )


def move_item_to_folder_for_user(
    conn: psycopg.Connection,
    *,
    item_id: UUID,
    from_folder_id: UUID | None,
    to_folder_id: UUID,
    user_id: str,
) -> None:
    """Move reference: remove from source folder (optional) and add to target."""
    add_item_to_folder_for_user(
        conn, folder_id=to_folder_id, item_id=item_id, user_id=user_id
    )
    if from_folder_id is not None and from_folder_id != to_folder_id:
        get_folder_for_user(conn, folder_id=from_folder_id, user_id=user_id)
        get_item_for_user(conn, item_id=item_id, user_id=user_id)
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM collection_folder_items
                WHERE folder_id = %s AND item_id = %s
                """,
                (from_folder_id, item_id),
            )


def list_folder_items_for_user(
    conn: psycopg.Connection,
    *,
    folder_id: UUID,
    user_id: str,
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    get_folder_for_user(conn, folder_id=folder_id, user_id=user_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.id, i.user_id, i.category_id, i.content_type, i.title, i.source_url,
                   i.source_domain, i.source_section,
                   left(i.extracted_text,500) AS extracted_text,
                   i.created_at, i.updated_at
            FROM collection_folder_items fi
            JOIN saved_items i ON i.id = fi.item_id
            WHERE fi.folder_id = %s AND i.user_id = %s
            ORDER BY fi.added_at DESC
            LIMIT %s OFFSET %s
            """,
            (folder_id, user_id, limit, offset),
        )
        return list(cur.fetchall())


def upload_file_into_folder_for_user(
    conn: psycopg.Connection,
    *,
    folder_id: UUID,
    user_id: str,
    filename: str | None,
    mime_type: str | None,
    source_url: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """Create a classified item and reference it in the target folder."""
    folder = get_folder_for_user(conn, folder_id=folder_id, user_id=user_id)
    item = create_item_for_user(
        conn,
        user_id=user_id,
        title=title or filename,
        source_url=source_url,
        mime_type=mime_type,
    )
    if item["category_id"] != folder["category_id"]:
        # Keep item (canonical) but reject folder membership mismatch.
        raise AppError(
            "Uploaded file category does not match this folder category",
            code="validation_error",
            status_code=422,
            details={
                "item_id": str(item["id"]),
                "item_category_id": item["category_id"],
                "folder_category_id": folder["category_id"],
            },
        )
    add_item_to_folder_for_user(
        conn, folder_id=folder_id, item_id=item["id"], user_id=user_id
    )
    return item


def delete_folder_for_user(
    conn: psycopg.Connection,
    *,
    folder_id: UUID,
    user_id: str,
) -> None:
    folder = get_folder_for_user(conn, folder_id=folder_id, user_id=user_id)
    if folder.get("system_format"):
        raise ForbiddenError("System format folders cannot be removed")
    if (
        folder.get("parent_folder_id") is None
        and str(folder.get("name") or "").strip().lower() == GENERAL_FOLDER_NAME.lower()
    ):
        raise ForbiddenError("The General folder cannot be removed")
    with conn.cursor() as cur:
        cur.execute("DELETE FROM collection_folders WHERE id = %s AND user_id = %s", (folder_id, user_id))
        if cur.rowcount != 1:
            raise ForbiddenError("You do not have access to this folder")
