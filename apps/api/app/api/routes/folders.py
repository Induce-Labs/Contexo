"""Owner-scoped folder endpoints including create, move, and upload-into-folder."""

from __future__ import annotations

import time
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.schemas.folders import (
    AddFolderItemRequest,
    CreateFolderRequest,
    FolderResponse,
    ListFoldersResponse,
    MoveFolderItemRequest,
    UploadIntoFolderRequest,
)
from app.schemas.items import ItemResponse, ListItemsResponse
from app.services import folders as folders_service

router = APIRouter(prefix="/folders", tags=["folders"])


def _to_folder(row: dict) -> FolderResponse:
    return FolderResponse(
        id=str(row["id"]),
        category_id=row["category_id"],
        parent_folder_id=str(row["parent_folder_id"]) if row.get("parent_folder_id") else None,
        name=row["name"],
        item_count=int(row.get("item_count") or 0),
        created_at=row["created_at"].isoformat(),
        updated_at=row["updated_at"].isoformat(),
    )


def _to_item(row: dict) -> ItemResponse:
    return ItemResponse(
        id=str(row["id"]),
        category_id=row["category_id"],
        content_type=row["content_type"],
        title=row.get("title"),
        source_url=row.get("source_url"),
        source_domain=row.get("source_domain"),
        source_section=row.get("source_section"),
        extracted_text=row.get("extracted_text"),
        created_at=row["created_at"].isoformat(),
        updated_at=row["updated_at"].isoformat(),
    )


@router.get("", response_model=ListFoldersResponse)
def list_folders(
    user: AuthenticatedUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    category_id: str | None = Query(default=None),
    parent_folder_id: UUID | None = Query(default=None),
    root_only: bool = Query(default=False),
) -> ListFoldersResponse:
    with get_connection() as conn:
        rows = folders_service.list_folders_for_user(
            conn,
            user_id=user.user_id,
            limit=limit,
            offset=offset,
            category_id=category_id,
            parent_folder_id=parent_folder_id,
            root_only=root_only,
        )
        # Listing may create General and attach unfiled Texts/Images/PDFs items.
        if category_id in {"links", "texts", "images", "pdfs"}:
            conn.commit()
    return ListFoldersResponse(items=[_to_folder(row) for row in rows])


@router.post("", response_model=FolderResponse, status_code=201)
def create_folder(
    payload: CreateFolderRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> FolderResponse:
    parent_id = UUID(payload.parent_folder_id) if payload.parent_folder_id else None
    with get_connection() as conn:
        row = folders_service.create_folder_for_user(
            conn,
            user_id=user.user_id,
            category_id=payload.category_id,
            name=payload.name,
            parent_folder_id=parent_id,
        )
        conn.commit()
    return _to_folder(row)


@router.get("/{folder_id}", response_model=FolderResponse)
def get_folder(
    folder_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> FolderResponse:
    with get_connection() as conn:
        row = folders_service.get_folder_for_user(conn, folder_id=folder_id, user_id=user.user_id)
    return _to_folder(row)


@router.get("/{folder_id}/items", response_model=ListItemsResponse)
def list_folder_items(
    folder_id: UUID,
    response: Response,
    user: AuthenticatedUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ListItemsResponse:
    started = time.perf_counter()
    with get_connection() as conn:
        rows = folders_service.list_folder_items_for_user(
            conn, folder_id=folder_id, user_id=user.user_id, limit=limit, offset=offset
        )
    response.headers["X-Response-Rows"] = str(len(rows))
    response.headers["X-Database-Work-Ms"] = str(max(0, int((time.perf_counter() - started) * 1000)))
    response.headers["X-Large-Content-Fields"] = "full_extracted_text excluded; text preview capped at 500 characters"
    return ListItemsResponse(items=[_to_item(row) for row in rows])


@router.post("/{folder_id}/items", status_code=204)
def add_item_to_folder(
    folder_id: UUID,
    payload: AddFolderItemRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> None:
    with get_connection() as conn:
        folders_service.add_item_to_folder_for_user(
            conn,
            folder_id=folder_id,
            item_id=UUID(payload.item_id),
            user_id=user.user_id,
        )
        conn.commit()


@router.post("/{folder_id}/move-item", status_code=204)
def move_item_to_folder(
    folder_id: UUID,
    payload: MoveFolderItemRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> None:
    from_id = UUID(payload.from_folder_id) if payload.from_folder_id else None
    with get_connection() as conn:
        folders_service.move_item_to_folder_for_user(
            conn,
            item_id=UUID(payload.item_id),
            from_folder_id=from_id,
            to_folder_id=folder_id,
            user_id=user.user_id,
        )
        conn.commit()


@router.post("/{folder_id}/uploads", response_model=ItemResponse, status_code=201)
def upload_into_folder(
    folder_id: UUID,
    payload: UploadIntoFolderRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ItemResponse:
    with get_connection() as conn:
        row = folders_service.upload_file_into_folder_for_user(
            conn,
            folder_id=folder_id,
            user_id=user.user_id,
            filename=payload.filename,
            mime_type=payload.mime_type,
            source_url=payload.source_url,
            title=payload.title,
        )
        conn.commit()
    return _to_item(row)


@router.delete("/{folder_id}", status_code=204)
def delete_folder(
    folder_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> None:
    with get_connection() as conn:
        folders_service.delete_folder_for_user(conn, folder_id=folder_id, user_id=user.user_id)
        conn.commit()
