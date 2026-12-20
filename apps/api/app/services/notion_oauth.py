"""Direct Notion OAuth with user-bound, single-use state and encrypted tokens."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from uuid import UUID

import httpx

from app.core.config import get_settings
from app.core.db import bind_provider_callback_subject
from app.core.errors import AppError, ConflictError, ForbiddenError
from app.services import connections

_TOKEN_URL = "https://api.notion.com/v1/oauth/token"


def _config() -> tuple[str, str, str]:
    settings = get_settings()
    values = (settings.notion_oauth_client_id, settings.notion_oauth_client_secret, settings.notion_oauth_redirect_uri)
    if not all(values) or not settings.provider_token_encryption_key:
        raise AppError("Notion connection is not configured yet.", code="provider_not_configured", status_code=503)
    return values


def begin(conn, *, user_id: str, popup: bool = False) -> str:
    client_id, _, redirect_uri = _config()
    state = ("popup." if popup else "") + secrets.token_urlsafe(32)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM notion_oauth_states WHERE expires_at < now()")
        cur.execute("INSERT INTO notion_oauth_states(state_hash,user_id,expires_at) VALUES (%s,%s,%s)",
                    (hashlib.sha256(state.encode()).hexdigest(), user_id, datetime.now(timezone.utc) + timedelta(minutes=10)))
    return "https://api.notion.com/v1/oauth/authorize?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "owner": "user", "state": state,
    })


def _exchange(body: dict) -> dict:
    client_id, secret, _ = _config()
    try:
        result = httpx.post(_TOKEN_URL, auth=(client_id, secret), json=body, timeout=20, trust_env=False)
        result.raise_for_status()
        value = result.json()
        if not isinstance(value, dict) or not isinstance(value.get("access_token"), str) or not value["access_token"]:
            raise ValueError("Invalid token response")
        return value
    except httpx.HTTPStatusError as exc:
        try:
            error = exc.response.json().get("error")
        except (ValueError, AttributeError):
            error = None
        if body.get("grant_type") == "refresh_token" and error == "invalid_grant":
            raise AppError("Reconnect Notion to continue.", code="provider_reauthorization_required", status_code=401) from exc
        raise AppError("Notion could not complete authorization. Please try again.", code="oauth_exchange_failed", status_code=502) from exc
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise AppError("Notion could not complete authorization. Please try again.", code="oauth_exchange_failed", status_code=502) from exc


def finish(conn, *, state: str, code: str) -> str:
    _, _, redirect_uri = _config()
    with conn.cursor() as cur:
        hashed = hashlib.sha256(state.encode()).hexdigest()
        if get_settings().rls_enabled:
            cur.execute("SELECT * FROM public.consume_notion_oauth_state(%s)", (hashed,))
        else:
            cur.execute("DELETE FROM notion_oauth_states WHERE state_hash=%s AND expires_at > now() RETURNING user_id", (hashed,))
        state_row = cur.fetchone()
    if not state_row:
        raise AppError("This connection attempt expired or was already used.", code="invalid_oauth_state", status_code=400)
    user_id = state_row["user_id"]
    bind_provider_callback_subject(conn, user_id)
    conn.commit()
    tokens = _exchange({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri})
    workspace_id, bot_id = tokens.get("workspace_id"), tokens.get("bot_id")
    refresh_token = tokens.get("refresh_token")
    if (not isinstance(workspace_id, str) or not workspace_id or not isinstance(bot_id, str) or not bot_id
            or not isinstance(refresh_token, str) or not refresh_token):
        raise AppError("Notion returned an incomplete authorization.", code="oauth_exchange_failed", status_code=502)
    bind_provider_callback_subject(conn, user_id)
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"oauth:{user_id}:notion",))
        cur.execute("SELECT id FROM connected_accounts WHERE user_id=%s AND provider='notion' AND status <> 'disconnected' AND provider_account_id IS DISTINCT FROM %s LIMIT 1 FOR UPDATE", (user_id, workspace_id))
        if cur.fetchone():
            raise ConflictError("Disconnect the existing Notion workspace before connecting another.")
        cur.execute("SELECT id FROM connected_accounts WHERE user_id=%s AND provider='notion' AND provider_account_id=%s LIMIT 1 FOR UPDATE", (user_id, workspace_id))
        current = cur.fetchone()
        if current:
            cur.execute("UPDATE connected_accounts SET provider_account_id=%s,status='connected',display_name=%s,metadata=metadata || '{\"direct_connection\":true}'::jsonb,updated_at=now(),disconnected_at=NULL WHERE id=%s RETURNING id",
                        (workspace_id, tokens.get("workspace_name"), current["id"]))
        else:
            cur.execute("INSERT INTO connected_accounts(user_id,provider,provider_account_id,status,display_name,metadata) VALUES (%s,'notion',%s,'connected',%s,'{\"direct_connection\":true}'::jsonb) RETURNING id",
                        (user_id, workspace_id, tokens.get("workspace_name")))
        connection_id = cur.fetchone()["id"]
    connections.store_provider_credentials_for_user(conn, connection_id=connection_id, user_id=user_id,
        credentials={"access_token": tokens["access_token"], "refresh_token": refresh_token,
                     "bot_id": bot_id, "workspace_id": workspace_id, "workspace_name": tokens.get("workspace_name")})
    return user_id


def refresh(conn, *, connection_id: UUID, user_id: str, rejected_token: str) -> str:
    """Rotate a Notion token once, even if several requests saw the same 401."""
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM connected_accounts WHERE id=%s AND user_id=%s AND provider='notion' FOR UPDATE", (connection_id, user_id))
        account = cur.fetchone()
    if not account or account["status"] != "connected":
        raise ForbiddenError("Reconnect Notion to continue.")
    credentials = connections.get_provider_credentials_for_user(conn, connection_id=connection_id, user_id=user_id)
    if credentials.get("access_token") != rejected_token and credentials.get("access_token"):
        return credentials["access_token"]
    if not credentials.get("refresh_token"):
        raise AppError("Reconnect Notion to continue.", code="provider_reauthorization_required", status_code=401)
    try:
        tokens = _exchange({"grant_type": "refresh_token", "refresh_token": credentials["refresh_token"]})
    except AppError as exc:
        if exc.code == "provider_reauthorization_required":
            with conn.cursor() as cur:
                cur.execute("UPDATE connected_accounts SET status='error',updated_at=now() WHERE id=%s AND user_id=%s", (connection_id, user_id))
            conn.commit()
        raise
    if not tokens.get("refresh_token"):
        raise AppError("Notion returned an incomplete authorization.", code="oauth_exchange_failed", status_code=502)
    credentials.update({"access_token": tokens["access_token"], "refresh_token": tokens["refresh_token"]})
    connections.store_provider_credentials_for_user(conn, connection_id=connection_id, user_id=user_id, credentials=credentials)
    return credentials["access_token"]
