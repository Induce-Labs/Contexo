"""Owner-scoped connected accounts and sync selection enforcement."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg

from app.core.authorization import provider_scopes, require_owned_row
from app.core.errors import ForbiddenError, NotFoundError
from app.core.provider_secrets import decrypt_provider_credentials, encrypt_provider_credentials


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
            SELECT c.id, c.user_id, c.provider, c.provider_account_id, c.status, c.display_name,
                   c.connected_at, c.updated_at, c.disconnected_at,
                   MAX(st.last_synced_at) FILTER (WHERE st.status = 'active') AS last_successful_sync_at
            FROM connected_accounts AS c
            LEFT JOIN sync_states AS st ON st.connected_account_id = c.id
            WHERE c.user_id = %s
            GROUP BY c.id
            ORDER BY c.connected_at DESC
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
        # Disconnect removes local credentials immediately; imported content is retained.
        cur.execute("DELETE FROM connected_account_secrets WHERE connected_account_id = %s", (connection_id,))
        cur.execute("DELETE FROM provider_oauth_states WHERE user_id = %s AND provider = %s", (user_id, account["provider"]))
        if account["provider"] == "notion":
            cur.execute("UPDATE connected_accounts SET metadata=metadata || '{\"direct_connection\":true}'::jsonb WHERE id=%s AND user_id=%s", (connection_id, user_id))
            cur.execute("DELETE FROM notion_oauth_states WHERE user_id = %s", (user_id,))
        if account["provider"] == "telegram":
            # Messages never added to a Space must not outlive the connection.
            cur.execute("DELETE FROM telegram_candidates WHERE user_id = %s AND status IN ('pending','failed')", (user_id,))
            cur.execute("DELETE FROM telegram_link_tokens WHERE user_id = %s", (user_id,))
        cur.execute("UPDATE provider_sync_roots SET status='paused',updated_at=now() WHERE connected_account_id=%s", (connection_id,))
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
            SELECT id, connected_account_id, external_id, external_path, resource_type, metadata, created_at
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


def store_provider_credentials_for_user(
    conn: psycopg.Connection,
    *,
    connection_id: UUID,
    user_id: str,
    credentials: dict[str, Any],
) -> None:
    """Encrypt and upsert credentials only for a connection owned by this user."""
    get_connection_for_user(conn, connection_id=connection_id, user_id=user_id)
    encrypted = encrypt_provider_credentials(credentials)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO connected_account_secrets (connected_account_id, encrypted_payload)
            VALUES (%s, %s)
            ON CONFLICT (connected_account_id) DO UPDATE
            SET encrypted_payload = EXCLUDED.encrypted_payload, updated_at = now()
            """,
            (connection_id, encrypted),
        )


def get_provider_credentials_for_user(
    conn: psycopg.Connection,
    *,
    connection_id: UUID,
    user_id: str,
) -> dict[str, Any]:
    """Load credentials only after verifying ownership of the parent connection."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.id, c.user_id, s.encrypted_payload
            FROM connected_accounts AS c
            JOIN connected_account_secrets AS s ON s.connected_account_id = c.id
            WHERE c.id = %s
            """,
            (connection_id,),
        )
        row = cur.fetchone()
    owned = require_owned_row(row, requester_user_id=user_id, resource_label="connection")
    return decrypt_provider_credentials(str(owned["encrypted_payload"]))
