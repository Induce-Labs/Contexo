"""Schemas for uploaded/captured assets API."""

from pydantic import BaseModel, Field


class CreateUploadUrlRequest(BaseModel):
    filename: str | None = Field(default=None, max_length=255)
    mime_type: str | None = Field(default=None, max_length=255)
    byte_size: int | None = Field(default=None, ge=0)
    item_id: str | None = Field(default=None)


class CreateUploadUrlResponse(BaseModel):
    asset_id: str
    object_key: str
    upload_url: str
    expires_in_seconds: int


class AssetResponse(BaseModel):
    id: str
    item_id: str | None
    storage_key: str
    mime_type: str | None
    byte_size: int | None
    created_at: str


class ListAssetsResponse(BaseModel):
    items: list[AssetResponse]


class DownloadUrlResponse(BaseModel):
    asset_id: str
    download_url: str
    expires_in_seconds: int
