"""Uploaded assets endpoints with strict per-user ownership checks."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.authorization import require_owned_row
from app.core.db import get_connection
from app.core.errors import NotFoundError
from app.core.storage import (
    asset_bucket,
    build_object_key,
    create_presigned_download_url,
    create_presigned_upload_url,
    get_presign_ttl_seconds,
    get_storage_bucket,
    get_storage_client,
)
from app.schemas.assets import (
    AssetResponse,
    CreateUploadUrlRequest,
    CreateUploadUrlResponse,
    DownloadUrlResponse,
    ListAssetsResponse,
)

router = APIRouter(prefix="/assets", tags=["assets"])


@router.post("/upload-url", response_model=CreateUploadUrlResponse)
def create_upload_url(
    payload: CreateUploadUrlRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> CreateUploadUrlResponse:
    object_key = build_object_key(user.user_id, payload.filename)
    bucket = get_storage_bucket()
    client = get_storage_client()
    expires_in = get_presign_ttl_seconds()
    upload_url = create_presigned_upload_url(
        client=client,
        bucket=bucket,
        object_key=object_key,
        mime_type=payload.mime_type,
        expires_in=expires_in,
    )

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO uploaded_assets (user_id, item_id, storage_key, mime_type, byte_size)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (user.user_id, payload.item_id, object_key, payload.mime_type, payload.byte_size),
            )
            row = cur.fetchone()
            if not row:
                raise NotFoundError("Asset row was not created")
        conn.commit()

    return CreateUploadUrlResponse(
        asset_id=str(row["id"]),
        object_key=object_key,
        upload_url=upload_url,
        expires_in_seconds=expires_in,
    )


@router.get("", response_model=ListAssetsResponse)
def list_assets(
    user: AuthenticatedUser = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ListAssetsResponse:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, item_id, storage_key, mime_type, byte_size, created_at
                FROM uploaded_assets
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT %s OFFSET %s
                """,
                (user.user_id, limit, offset),
            )
            rows = cur.fetchall()

    return ListAssetsResponse(
        items=[
            AssetResponse(
                id=str(row["id"]),
                item_id=str(row["item_id"]) if row["item_id"] else None,
                storage_key=row["storage_key"],
                mime_type=row["mime_type"],
                byte_size=row["byte_size"],
                created_at=row["created_at"].isoformat(),
            )
            for row in rows
        ]
    )


@router.get("/{asset_id}/download-url", response_model=DownloadUrlResponse)
def get_download_url(
    asset_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> DownloadUrlResponse:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, storage_key, metadata
                FROM uploaded_assets
                WHERE id = %s
                """,
                (asset_id,),
            )
            row = cur.fetchone()

    owned = require_owned_row(row, requester_user_id=user.user_id, resource_label="asset")
    expires_in = get_presign_ttl_seconds()
    download_url = create_presigned_download_url(
        client=get_storage_client(),
        bucket=asset_bucket(owned.get("metadata")),
        object_key=owned["storage_key"],
        expires_in=expires_in,
    )
    return DownloadUrlResponse(
        asset_id=str(asset_id),
        download_url=download_url,
        expires_in_seconds=expires_in,
    )
