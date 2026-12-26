"""Owner-scoped saved items and search endpoints."""

from __future__ import annotations

import time
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.schemas.items import (
    CreateItemRequest,
    ItemDetailResponse,
    ItemResponse,
    ListItemsResponse,
    ListRecentsResponse,
    RecentItemResponse,
    SearchResponse,
    UpdateItemTitleRequest,
)
from app.services import item_content
from app.services import items as items_service
from app.services import provider_resources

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
        notion_subpage=bool(row.get("notion_subpage")),
    )


def _to_recent_item(row: dict) -> RecentItemResponse:
    item = _to_item(row)
    return RecentItemResponse(**item.model_dump(), activity_at=row["activity_at"].isoformat())


@router.get("/recents", response_model=ListRecentsResponse)
def list_recents(
    response: Response,
    user: AuthenticatedUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ListRecentsResponse:
    started = time.perf_counter()
    with get_connection() as conn:
        rows = items_service.list_recent_items_for_user(
            conn, user_id=user.user_id, limit=limit, offset=offset
        )
    response.headers["X-Response-Rows"] = str(len(rows))
    response.headers["X-Database-Work-Ms"] = str(max(0, int((time.perf_counter() - started) * 1000)))
    response.headers["X-Large-Content-Fields"] = "full_extracted_text excluded; text preview capped at 500 characters"
    return ListRecentsResponse(items=[_to_recent_item(row) for row in rows])


@router.get("/items", response_model=ListItemsResponse)
def list_items(
    response: Response,
    user: AuthenticatedUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    category_id: str | None = Query(default=None),
    source_section: str | None = Query(default=None),
) -> ListItemsResponse:
    started = time.perf_counter()
    with get_connection() as conn:
        rows = items_service.list_items_for_user(
            conn,
            user_id=user.user_id,
            limit=limit,
            offset=offset,
            category_id=category_id,
            source_section=source_section,
        )
    response.headers["X-Response-Rows"] = str(len(rows))
    response.headers["X-Database-Work-Ms"] = str(max(0, int((time.perf_counter() - started) * 1000)))
    response.headers["X-Large-Content-Fields"] = "full_extracted_text excluded; text preview capped at 500 characters"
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
        row = items_service.get_item_for_user(
            conn, item_id=item_id, user_id=user.user_id, include_extracted_text=True
        )
    return _to_item(row)


@router.get("/items/{item_id}/detail", response_model=ItemDetailResponse)
def get_item_detail(
    item_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ItemDetailResponse:
    with get_connection() as conn:
        row = items_service.get_item_for_user(conn, item_id=item_id, user_id=user.user_id)
        detail = item_content.item_detail(conn, item_id=item_id, user_id=user.user_id)
    return ItemDetailResponse(item=_to_item(row), **detail)


@router.get("/items/{item_id}/image-preview")
def get_image_preview(
    item_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Response:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT storage_key, mime_type, metadata FROM uploaded_assets WHERE user_id=%s AND item_id=%s AND mime_type LIKE 'image/%%' ORDER BY created_at DESC LIMIT 1", (user.user_id,item_id))
            asset = cur.fetchone()
        if asset:
            from app.core.storage import asset_bucket, get_storage_client
            obj = get_storage_client().get_object(Bucket=asset_bucket(asset.get("metadata")), Key=asset["storage_key"])
            return Response(content=obj["Body"].read(), media_type=asset["mime_type"], headers={"Cache-Control":"private, max-age=300", "X-Content-Type-Options":"nosniff"})
        content, media_type = provider_resources.google_image_preview(
            conn, item_id=item_id, user_id=user.user_id
        )
        conn.commit()
    return Response(
        content=content,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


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
    response: Response,
    q: str = Query(min_length=1, max_length=500),
    user: AuthenticatedUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> SearchResponse:
    started = time.perf_counter()
    with get_connection() as conn:
        rows = items_service.search_items_for_user(
            conn, user_id=user.user_id, query=q, limit=limit, offset=offset
        )
    response.headers["X-Response-Rows"] = str(len(rows))
    response.headers["X-Database-Work-Ms"] = str(max(0, int((time.perf_counter() - started) * 1000)))
    response.headers["X-Large-Content-Fields"] = "full_extracted_text excluded; text preview capped at 500 characters"
    return SearchResponse(query=q, items=[_to_item(row) for row in rows])
