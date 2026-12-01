"""Owner-scoped saved items and search endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.schemas.items import (
    CreateItemRequest,
    ItemResponse,
    ListItemsResponse,
    SearchResponse,
    UpdateItemTitleRequest,
)
from app.services import items as items_service

router = APIRouter(tags=["items"])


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


@router.get("/items", response_model=ListItemsResponse)
def list_items(
    user: AuthenticatedUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    category_id: str | None = Query(default=None),
    source_section: str | None = Query(default=None),
) -> ListItemsResponse:
    with get_connection() as conn:
        rows = items_service.list_items_for_user(
            conn,
            user_id=user.user_id,
            limit=limit,
            offset=offset,
            category_id=category_id,
            source_section=source_section,
        )
    return ListItemsResponse(items=[_to_item(row) for row in rows])


@router.post("/items", response_model=ItemResponse, status_code=201)
def create_item(
    payload: CreateItemRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ItemResponse:
    with get_connection() as conn:
        row = items_service.create_item_for_user(
            conn,
            user_id=user.user_id,
            title=payload.title,
            source_url=payload.source_url,
            extracted_text=payload.extracted_text,
            indexed_text=payload.indexed_text,
            mime_type=payload.mime_type,
            content_type_hint=payload.content_type_hint,
            has_selected_text=payload.has_selected_text,
        )
        conn.commit()
    return _to_item(row)


@router.get("/items/{item_id}", response_model=ItemResponse)
def get_item(
    item_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ItemResponse:
    with get_connection() as conn:
        row = items_service.get_item_for_user(conn, item_id=item_id, user_id=user.user_id)
    return _to_item(row)


@router.patch("/items/{item_id}", response_model=ItemResponse)
def update_item_title(
    item_id: UUID,
    payload: UpdateItemTitleRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ItemResponse:
    with get_connection() as conn:
        row = items_service.update_item_title_for_user(
            conn,
            item_id=item_id,
            user_id=user.user_id,
            title=payload.title,
        )
        conn.commit()
    return _to_item(row)


@router.delete("/items/{item_id}", status_code=204)
def delete_item(
    item_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> None:
    with get_connection() as conn:
        items_service.delete_item_for_user(conn, item_id=item_id, user_id=user.user_id)
        conn.commit()


@router.get("/search", response_model=SearchResponse)
def search_items(
    q: str = Query(min_length=1, max_length=500),
    user: AuthenticatedUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> SearchResponse:
    with get_connection() as conn:
        rows = items_service.search_items_for_user(
            conn, user_id=user.user_id, query=q, limit=limit, offset=offset
        )
    return SearchResponse(query=q, items=[_to_item(row) for row in rows])
