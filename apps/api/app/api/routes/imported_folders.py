"""User-owned imported folders, independent of any connection provider."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.core.errors import AppError

router = APIRouter(prefix="/connections", tags=["connections"])


@router.get("/imported-folders")
def list_imported_folders(user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT f.id,f.name,f.provider,f.created_at,f.updated_at,count(fi.item_id)::int AS item_count
                       FROM imported_folders f LEFT JOIN imported_folder_items fi ON fi.folder_id=f.id
                       WHERE f.user_id=%s GROUP BY f.id ORDER BY f.updated_at DESC""", (user.user_id,))
        return {"items": [{**row, "id": str(row["id"]), "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat()} for row in cur.fetchall()]}


@router.get("/imported-folders/{folder_id}")
def get_imported_folder(folder_id: str, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    try:
        folder_uuid = UUID(folder_id)
    except ValueError as exc:
        raise AppError("Folder not found.", code="folder_not_found", status_code=404) from exc
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id,name,provider FROM imported_folders WHERE id=%s AND user_id=%s", (folder_uuid, user.user_id))
        folder = cur.fetchone()
        if not folder:
            raise AppError("Folder not found.", code="folder_not_found", status_code=404)
        cur.execute("""SELECT i.id,i.category_id,i.content_type,i.title,i.source_url,i.source_domain,i.source_section,i.created_at,i.updated_at
                       FROM imported_folder_items fi JOIN saved_items i ON i.id=fi.item_id
                       WHERE fi.folder_id=%s AND i.user_id=%s ORDER BY i.created_at DESC""", (folder_uuid, user.user_id))
        rows = cur.fetchall()
        return {"id": str(folder["id"]), "name": folder["name"], "provider": folder["provider"], "items": [{**row, "id": str(row["id"]), "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat()} for row in rows]}
