"""User-owned imported folders, independent of any connection provider."""

import time
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.core.errors import AppError
from app.services import items as items_service

router = APIRouter(prefix="/connections", tags=["connections"])


@router.get("/imported-folders")
def list_imported_folders(user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT f.id,f.name,f.provider,f.created_at,f.updated_at,count(fi.item_id)::int AS item_count
                       FROM provider_imported_folders f LEFT JOIN imported_folder_items fi ON fi.folder_id=f.id
                       WHERE f.user_id=%s GROUP BY f.id ORDER BY f.updated_at DESC""", (user.user_id,))
        return {"items": [{**row, "id": str(row["id"]), "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat()} for row in cur.fetchall()]}


@router.get("/imported-folders/{folder_id}")
def get_imported_folder(folder_id: str, response: Response, user: AuthenticatedUser = Depends(get_current_user), limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0)) -> dict:
    try:
        folder_uuid = UUID(folder_id)
    except ValueError as exc:
        raise AppError("Folder not found.", code="folder_not_found", status_code=404) from exc
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id,name,provider FROM provider_imported_folders WHERE id=%s AND user_id=%s", (folder_uuid, user.user_id))
        folder = cur.fetchone()
        if not folder:
            raise AppError("Folder not found.", code="folder_not_found", status_code=404)
        started=time.perf_counter()
        cur.execute("""SELECT i.id,i.category_id,i.content_type,i.title,i.source_url,i.source_domain,i.source_section,i.created_at,i.updated_at
                       FROM imported_folder_items fi JOIN saved_items i ON i.id=fi.item_id
                       WHERE fi.folder_id=%s AND i.user_id=%s ORDER BY i.created_at DESC LIMIT %s OFFSET %s""", (folder_uuid, user.user_id, limit, offset))
        rows = cur.fetchall()
        response.headers["X-Response-Rows"]=str(len(rows))
        response.headers["X-Database-Work-Ms"]=str(max(0,int((time.perf_counter()-started)*1000)))
        response.headers["X-Large-Content-Fields"]="extracted_text,extraction_data excluded"
        return {"id": str(folder["id"]), "name": folder["name"], "provider": folder["provider"], "items": [{**row, "id": str(row["id"]), "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat()} for row in rows], "has_more": len(rows) == limit}


@router.delete("/imported-folders/{folder_id}", status_code=204)
def delete_imported_folder(folder_id: str, user: AuthenticatedUser = Depends(get_current_user)) -> None:
    """Delete a folder and everything imported into it; the source in Drive/Notion is untouched."""
    try:
        folder_uuid = UUID(folder_id)
    except ValueError as exc:
        raise AppError("Folder not found.", code="folder_not_found", status_code=404) from exc
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM provider_imported_folders WHERE id=%s AND user_id=%s", (folder_uuid, user.user_id))
        if not cur.fetchone():
            raise AppError("Folder not found.", code="folder_not_found", status_code=404)
        # Include Notion subpages of database entries; keep items another folder still holds.
        cur.execute("""WITH RECURSIVE tree AS (
                           SELECT item_id FROM imported_folder_items WHERE folder_id=%s
                           UNION SELECT n.item_id FROM notion_imported_pages n JOIN tree t ON n.parent_item_id=t.item_id WHERE n.user_id=%s)
                       SELECT item_id FROM tree t WHERE NOT EXISTS
                           (SELECT 1 FROM imported_folder_items o WHERE o.item_id=t.item_id AND o.folder_id<>%s)""",
                    (folder_uuid, user.user_id, folder_uuid))
        item_ids = [row["item_id"] for row in cur.fetchall()]
        if item_ids:
            items_service.delete_items_for_user(conn, item_ids=item_ids, user_id=user.user_id)
        cur.execute("DELETE FROM provider_imported_folders WHERE id=%s AND user_id=%s", (folder_uuid, user.user_id))
        conn.commit()
