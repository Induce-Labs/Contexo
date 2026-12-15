"""Sync suggestions: what's new or updated in imported Drive folders and Notion pages/databases."""
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.errors import AppError
from app.services import sync_suggestions as service

router = APIRouter(prefix="/sync", tags=["sync"])


class CheckRequest(BaseModel):
    folder_id: UUID | None = None
    item_id: UUID | None = None


class ApplyRequest(BaseModel):
    import_ids: list[UUID] = Field(default_factory=list, max_length=200)
    ignore_ids: list[UUID] = Field(default_factory=list, max_length=200)


@router.get("/updates")
def updates(user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    groups = service.list_updates(user.user_id)
    return {"items": groups, "total": sum(group["new_count"] + group["updated_count"] for group in groups)}


@router.post("/check")
async def check(payload: CheckRequest, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    """On opening a folder/page (one of the ids) or "Check now" (neither: everything, including page trees)."""
    if payload.folder_id and payload.item_id:
        raise AppError("Check one folder or one page at a time.", code="invalid_sync_check", status_code=400)
    await run_in_threadpool(service.check, user.user_id, folder_id=payload.folder_id, item_id=payload.item_id,
                            include_pages=not payload.folder_id and not payload.item_id)
    return {"checked": True}


@router.get("/suggestions")
def suggestions(folder_id: UUID | None = None, item_id: UUID | None = None, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    if bool(folder_id) == bool(item_id):
        raise AppError("Give a folder or a page.", code="invalid_sync_scope", status_code=400)
    return service.suggestions_for(user.user_id, folder_id=folder_id, item_id=item_id)


@router.post("/apply")
def apply(payload: ApplyRequest, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    if not payload.import_ids and not payload.ignore_ids:
        raise AppError("Choose something to import or ignore.", code="empty_selection", status_code=400)
    return service.apply(user.user_id, payload.import_ids, payload.ignore_ids)
