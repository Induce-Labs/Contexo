"""Owner-scoped connected account endpoints. Secrets are never returned."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.schemas.connections import (
    ConnectionResponse,
    ListConnectionsResponse,
    ListSyncSelectionsResponse,
    SyncSelectionResponse,
)
from app.services import connections as connections_service

router = APIRouter(prefix="/connections", tags=["connections"])


def _to_connection(row: dict) -> ConnectionResponse:
    return ConnectionResponse(
        id=str(row["id"]),
        provider=row["provider"],
        provider_account_id=row.get("provider_account_id"),
        status=row["status"],
        display_name=row.get("display_name"),
        connected_at=row["connected_at"].isoformat(),
        updated_at=row["updated_at"].isoformat(),
        disconnected_at=row["disconnected_at"].isoformat() if row.get("disconnected_at") else None,
    )


@router.get("", response_model=ListConnectionsResponse)
def list_connections(
    user: AuthenticatedUser = Depends(get_current_user),
) -> ListConnectionsResponse:
    with get_connection() as conn:
        rows = connections_service.list_connections_for_user(conn, user_id=user.user_id)
    return ListConnectionsResponse(items=[_to_connection(row) for row in rows])


@router.get("/{connection_id}", response_model=ConnectionResponse)
def get_connection(
    connection_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ConnectionResponse:
    with get_connection() as conn:
        row = connections_service.get_connection_for_user(
            conn, connection_id=connection_id, user_id=user.user_id
        )
    return _to_connection(row)


@router.post("/{connection_id}/disconnect", response_model=ConnectionResponse)
def disconnect_connection(
    connection_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ConnectionResponse:
    with get_connection() as conn:
        row = connections_service.disconnect_connection_for_user(
            conn, connection_id=connection_id, user_id=user.user_id
        )
        conn.commit()
    return _to_connection(row)


@router.get("/{connection_id}/selections", response_model=ListSyncSelectionsResponse)
def list_selections(
    connection_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
) -> ListSyncSelectionsResponse:
    with get_connection() as conn:
        rows = connections_service.list_sync_selections_for_user(
            conn, connection_id=connection_id, user_id=user.user_id
        )
    return ListSyncSelectionsResponse(
        items=[
            SyncSelectionResponse(
                id=str(row["id"]),
                connected_account_id=str(row["connected_account_id"]),
                external_id=row["external_id"],
                external_path=row.get("external_path"),
                resource_type=row["resource_type"],
                created_at=row["created_at"].isoformat(),
            )
            for row in rows
        ]
    )
