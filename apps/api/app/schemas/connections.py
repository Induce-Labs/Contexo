"""Schemas for connected accounts (never include secrets)."""

from uuid import UUID

from pydantic import BaseModel, Field


class ConnectionResponse(BaseModel):
    id: str
    provider: str
    provider_account_id: str | None = None
    status: str
    display_name: str | None = None
    connected_at: str
    updated_at: str
    disconnected_at: str | None = None
    last_successful_sync_at: str | None = None


class ListConnectionsResponse(BaseModel):
    items: list[ConnectionResponse]


class SyncSelectionResponse(BaseModel):
    id: str
    connected_account_id: str
    external_id: str
    external_path: str | None = None
    resource_type: str
    created_at: str
    name: str | None = None
    mime_type: str | None = None


class ListSyncSelectionsResponse(BaseModel):
    items: list[SyncSelectionResponse]


class ProviderResourceResponse(BaseModel):
    id: str
    name: str
    resource_type: str
    mime_type: str | None = None
    web_url: str | None = None
    modified_at: str | None = None
    size: int | None = None
    parent_id: str | None = None


class ListProviderResourcesResponse(BaseModel):
    items: list[ProviderResourceResponse]
    next_page_token: str | None = None


class SelectedResourceRequest(BaseModel):
    external_id: str = Field(min_length=1, max_length=512)
    external_path: str | None = Field(default=None, max_length=2048)
    resource_type: str = Field(pattern="^(folder|file)$")


class ReplaceSelectionsRequest(BaseModel):
    items: list[SelectedResourceRequest] = Field(max_length=100)


class ImportResourcesRequest(BaseModel):
    selection_ids: list[UUID] = Field(min_length=1, max_length=100)
    cursor: int = Field(default=0, ge=0)


class ImportFailureResponse(BaseModel):
    resource_id: str
    reason: str


class ImportResourcesResponse(BaseModel):
    imported: int
    updated: int
    skipped: int
    partial: int = 0
    failed: list[ImportFailureResponse]
    complete: bool
    next_cursor: int | None = None
