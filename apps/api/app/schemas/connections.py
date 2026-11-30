"""Schemas for connected accounts (never include secrets)."""

from pydantic import BaseModel


class ConnectionResponse(BaseModel):
    id: str
    provider: str
    provider_account_id: str | None = None
    status: str
    display_name: str | None = None
    connected_at: str
    updated_at: str
    disconnected_at: str | None = None


class ListConnectionsResponse(BaseModel):
    items: list[ConnectionResponse]


class SyncSelectionResponse(BaseModel):
    id: str
    connected_account_id: str
    external_id: str
    external_path: str | None = None
    resource_type: str
    created_at: str


class ListSyncSelectionsResponse(BaseModel):
    items: list[SyncSelectionResponse]
