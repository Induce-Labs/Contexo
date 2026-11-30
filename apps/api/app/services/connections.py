"""Owner-scoped connected accounts and sync selection enforcement."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg

from app.core.authorization import provider_scopes, require_owned_row
from app.core.errors import ForbiddenError, NotFoundError


def get_connection_for_user(
    conn: psycopg.Connection,
    *,
    connection_id: UUID,
    user_id: str,
) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, user_id, provider, provider_account_id, status, display_name,
                   connected_at, updated_at, disconnected_at
            FROM connected_accounts
            WHERE id = %s
            """,
            (connection_id,),
        )
        row = cur.fetchone()
    return require_owned_row(row, requester_user_id=user_id, resource_label="connection")


def list_connections_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        # Never join/select connected_account_secrets for client responses.
        cur.execute(
            """
            SELECT id, user_id, provider, provider_account_id, status, display_name,
                   connected_at, updated_at, disconnected_at
            FROM connected_accounts
            WHERE user_id = %s
            ORDER BY connected_at DESC
            """,
            (user_id,),
        )
        return list(cur.fetchall())


def disconnect_connection_for_user(
    conn: psycopg.Connection,
    *,
    connection_id: UUID,
    user_id: str,
) -> dict[str, Any]:
    """Stop future syncs; keep already-synced Contexo content intact."""
    account = get_connection_for_user(conn, connection_id=connection_id, user_id=user_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE connected_accounts
            SET status = 'disconnected',
                disconnected_at = now(),
                updated_at = now()
            WHERE id = %s AND user_id = %s
            RETURNING id, user_id, provider, provider_account_id, status, display_name,
                      connected_at, updated_at, disconnected_at
            """,
            (connection_id, user_id),
        )
        row = cur.fetchone()
        # Secrets remain stored until explicit purge; they are never returned to clients.
        if not row:
            raise ForbiddenError("You do not have access to this connection")
    return row


def list_sync_selections_for_user(
    conn: psycopg.Connection,
    *,
    connection_id: UUID,
    user_id: str,
) -> list[dict[str, Any]]:
    get_connection_for_user(conn, connection_id=connection_id, user_id=user_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, connected_account_id, external_id, external_path, resource_type, created_at
            FROM sync_selections
            WHERE connected_account_id = %s
            ORDER BY created_at DESC
            """,
            (connection_id,),
        )
        return list(cur.fetchall())


def assert_sync_allowed(
    conn: psycopg.Connection,
    *,
    connection_id: UUID,
    user_id: str,
    external_id: str,
) -> None:
    account = get_connection_for_user(conn, connection_id=connection_id, user_id=user_id)
    if account["status"] != "connected":
        raise ForbiddenError("Connection is disconnected; sync is not allowed")
    # Validate provider scopes are known/allowed for this provider type.
    provider_scopes(str(account["provider"]))
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id
            FROM sync_selections
            WHERE connected_account_id = %s AND external_id = %s
            """,
            (connection_id, external_id),
        )
        row = cur.fetchone()
    if row is None:
        raise ForbiddenError("Sync is limited to the user's selected folders/files")
