"""OAuth primitives for the supported cloud file providers."""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt
from jwt import PyJWKClient

from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.services import connections as connections_service

_GOOGLE = "google_drive"
_ONEDRIVE = "onedrive"


def provider_config(provider: str) -> dict:
    settings = get_settings()
    if provider == _GOOGLE:
        values = (settings.google_oauth_client_id, settings.google_oauth_client_secret,
                  settings.google_oauth_redirect_uri)
        if not all(values):
            raise AppError("Google Drive connection is not configured yet.", code="provider_not_configured", status_code=503)
        return {"client_id": values[0], "client_secret": values[1], "redirect_uri": values[2],
                "authorize": "https://accounts.google.com/o/oauth2/v2/auth", "token": "https://oauth2.googleapis.com/token",
                "scopes": ["openid", "email", "profile", "https://www.googleapis.com/auth/drive.file", "https://www.googleapis.com/auth/drive.readonly"],
                "jwks": "https://www.googleapis.com/oauth2/v3/certs", "issuer": "https://accounts.google.com"}
    if provider == _ONEDRIVE:
        values = (settings.microsoft_oauth_client_id, settings.microsoft_oauth_client_secret,
                  settings.microsoft_oauth_redirect_uri)
        if not all(values):
            raise AppError("OneDrive connection is not configured yet.", code="provider_not_configured", status_code=503)
        return {"client_id": values[0], "client_secret": values[1], "redirect_uri": values[2],
                "authorize": "https://login.microsoftonline.com/consumers/oauth2/v2.0/authorize",
                "token": "https://login.microsoftonline.com/consumers/oauth2/v2.0/token",
                "scopes": ["openid", "profile", "email", "offline_access", "Files.Read"],
                "jwks": "https://login.microsoftonline.com/consumers/discovery/v2.0/keys"}
    raise AppError("Unsupported provider.", code="unsupported_provider", status_code=404)


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def begin_oauth(conn, *, provider: str, user_id: str) -> str:
    config = provider_config(provider)
    if not get_settings().provider_token_encryption_key:
        raise AppError("Provider token encryption is not configured on the API.", code="provider_storage_not_configured", status_code=503)
    state = _b64(secrets.token_bytes(32))
    verifier = _b64(secrets.token_bytes(48))
    nonce = _b64(secrets.token_bytes(32))
    payload = {"verifier": verifier, "nonce": nonce}
    from app.core.provider_secrets import encrypt_provider_credentials
    with conn.cursor() as cur:
        cur.execute("DELETE FROM provider_oauth_states WHERE expires_at < now()")
        cur.execute("INSERT INTO provider_oauth_states(state_hash,user_id,provider,encrypted_payload,expires_at) VALUES (%s,%s,%s,%s,%s)",
                    (hashlib.sha256(state.encode()).hexdigest(), user_id, provider,
                     encrypt_provider_credentials(payload), datetime.now(timezone.utc) + timedelta(minutes=10)))
    params = {"client_id": config["client_id"], "redirect_uri": config["redirect_uri"],
              "response_type": "code", "scope": " ".join(config["scopes"]), "state": state,
              "nonce": nonce, "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
              "code_challenge_method": "S256"}
    if provider == _GOOGLE:
        params.update({"access_type": "offline", "prompt": "consent select_account"})
    return config["authorize"] + "?" + urlencode(params)


def begin_google_onepick(conn, *, connection_id: str, user_id: str) -> str:
    """Start Google's top-level OnePick flow, avoiding the embedded Picker iframe."""
    from uuid import UUID
    account = connections_service.get_connection_for_user(
        conn, connection_id=UUID(connection_id), user_id=user_id
    )
    if account["provider"] != _GOOGLE or account["status"] != "connected":
        raise AppError("Reconnect Google Drive before choosing files.", code="provider_not_connected", status_code=409)
    config = provider_config(_GOOGLE)
    if not get_settings().provider_token_encryption_key:
        raise AppError("Provider token encryption is not configured on the API.", code="provider_storage_not_configured", status_code=503)
    state = _b64(secrets.token_bytes(32))
    verifier = _b64(secrets.token_bytes(48))
    from app.core.provider_secrets import encrypt_provider_credentials
    with conn.cursor() as cur:
        cur.execute("DELETE FROM provider_oauth_states WHERE expires_at < now()")
        cur.execute(
            "INSERT INTO provider_oauth_states(state_hash,user_id,provider,encrypted_payload,expires_at) VALUES (%s,%s,%s,%s,%s)",
            (hashlib.sha256(state.encode()).hexdigest(), user_id, _GOOGLE,
             encrypt_provider_credentials({"flow": "onepick", "connection_id": connection_id, "verifier": verifier}),
             datetime.now(timezone.utc) + timedelta(minutes=10)),
        )
    params = {
        "client_id": config["client_id"], "redirect_uri": config["redirect_uri"],
        "response_type": "code", "scope": "https://www.googleapis.com/auth/drive.file",
        "state": state, "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
        "trigger_onepick": "true", "allow_multiple": "true",
    }
    return config["authorize"] + "?" + urlencode(params)


def finish_google_onepick(conn, *, state: str, code: str, picked_file_ids: str) -> bool:
    """Exchange OnePick authorization and persist the returned file selections."""
    from uuid import UUID
    from app.services import provider_resources
    config = provider_config(_GOOGLE)
    user_id, payload = _consume_state(conn, provider=_GOOGLE, state=state)
    if payload.get("flow") != "onepick" or not payload.get("connection_id"):
        raise AppError("This file selection attempt is invalid. Please retry.", code="invalid_oauth_state", status_code=400)
    connection_id = UUID(payload["connection_id"])
    credentials_before = connections_service.get_provider_credentials_for_user(conn, connection_id=connection_id, user_id=user_id)
    conn.commit()  # consume single-use state before external requests
    try:
        response = httpx.post(config["token"], data={
            "client_id": config["client_id"], "client_secret": config["client_secret"],
            "redirect_uri": config["redirect_uri"], "grant_type": "authorization_code",
            "code": code, "code_verifier": payload["verifier"],
        }, timeout=20, trust_env=False)
        response.raise_for_status()
        tokens = response.json()
    except httpx.HTTPError as exc:
        raise AppError("Google could not finish file selection. Please retry.", code="oauth_exchange_failed", status_code=400) from exc
    credentials = {
        "access_token": tokens["access_token"],
        "refresh_token": tokens.get("refresh_token") or credentials_before.get("refresh_token"),
        "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=int(tokens.get("expires_in", 3600)))).isoformat(),
        "scope": tokens.get("scope", "https://www.googleapis.com/auth/drive.file"),
        "token_type": tokens.get("token_type", "Bearer"),
    }
    connections_service.store_provider_credentials_for_user(conn, connection_id=connection_id, user_id=user_id, credentials=credentials)
    existing = connections_service.list_sync_selections_for_user(conn, connection_id=connection_id, user_id=user_id)
    selected = {
        row["external_id"]: {
            "external_id": row["external_id"],
            "resource_type": row["resource_type"],
            "external_path": row.get("external_path"),
        }
        for row in existing
    }
    new_selections = 0
    for external_id in list(dict.fromkeys(filter(None, picked_file_ids.split(","))))[:100]:
        try:
            value = provider_resources._resource_response(provider_resources._google_resource(tokens["access_token"], external_id), _GOOGLE)
        except AppError:
            continue
        if value["resource_type"] == "file":
            selected[external_id] = {"external_id": external_id, "resource_type": "file", "external_path": value["name"]}
            new_selections += 1
    items = list(selected.values())
    if items:
        provider_resources.replace_selections(conn, connection_id=connection_id, user_id=user_id, items=items)
    return new_selections > 0


def _consume_state(conn, *, provider: str, state: str) -> tuple[str, dict]:
    from app.core.provider_secrets import decrypt_provider_credentials
    hashed = hashlib.sha256(state.encode()).hexdigest()
    with conn.cursor() as cur:
        cur.execute("DELETE FROM provider_oauth_states WHERE state_hash=%s AND provider=%s AND expires_at > now() RETURNING user_id, encrypted_payload",
                    (hashed, provider))
        row = cur.fetchone()
    if not row:
        raise AppError("This connection attempt expired or was already used. Please try again.", code="invalid_oauth_state", status_code=400)
    return row["user_id"], decrypt_provider_credentials(row["encrypted_payload"])


def finish_oauth(conn, *, provider: str, state: str, code: str) -> str:
    config = provider_config(provider)
    user_id, state_payload = _consume_state(conn, provider=provider, state=state)
    # Persist one-time state consumption before contacting external endpoints.
    conn.commit()
    try:
        response = httpx.post(config["token"], data={"client_id": config["client_id"],
            "client_secret": config["client_secret"], "redirect_uri": config["redirect_uri"],
            "grant_type": "authorization_code", "code": code, "code_verifier": state_payload["verifier"]}, timeout=20, trust_env=False)
        response.raise_for_status()
        tokens = response.json()
        jwks = PyJWKClient(config["jwks"], cache_jwk_set=True, lifespan=300)
        signing_key = jwks.get_signing_key_from_jwt(tokens["id_token"]).key
        claims = jwt.decode(tokens["id_token"], signing_key, algorithms=["RS256"],
                            audience=config["client_id"], options={"verify_iss": provider == _GOOGLE})
        if provider == _GOOGLE:
            if claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com"):
                raise ValueError("invalid issuer")
            account_id = claims["sub"]
        else:
            tenant = claims.get("tid")
            if tenant != "9188040d-6c67-4c5b-b112-36a304b66dad" or claims.get("iss") != f"https://login.microsoftonline.com/{tenant}/v2.0":
                raise ValueError("invalid issuer")
            account_id = f"{tenant}:{claims['oid']}"
        if claims.get("nonce") != state_payload["nonce"]:
            raise ValueError("invalid nonce")
    except (httpx.HTTPError, KeyError, ValueError, jwt.PyJWTError) as exc:
        raise AppError("The provider could not complete authorization. Please try again.", code="oauth_exchange_failed", status_code=400) from exc

    with conn.cursor() as cur:
        # Serialize first-time callbacks too; SELECT FOR UPDATE cannot lock a missing row.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"oauth:{user_id}:{provider}",))
        cur.execute("""SELECT id FROM connected_accounts WHERE user_id=%s AND provider=%s
                       AND status <> 'disconnected' AND metadata->>'direct_connection'='true'
                       AND provider_account_id IS DISTINCT FROM %s LIMIT 1 FOR UPDATE""", (user_id, provider, account_id))
        if cur.fetchone():
            raise ConflictError("Only one account per provider is supported. Disconnect the existing account first.")
        cur.execute("SELECT id FROM connected_accounts WHERE user_id=%s AND provider=%s AND provider_account_id=%s LIMIT 1 FOR UPDATE", (user_id, provider, account_id))
        existing = cur.fetchone()
        if existing:
            cur.execute("UPDATE connected_accounts SET status='connected',provider_account_id=%s,display_name=%s,metadata=metadata || '{\"direct_connection\":true}'::jsonb,updated_at=now(),disconnected_at=NULL WHERE id=%s RETURNING id",
                        (account_id, claims.get("email") or claims.get("name"), existing["id"]))
            connection_id = cur.fetchone()["id"]
        else:
            cur.execute("INSERT INTO connected_accounts(user_id,provider,provider_account_id,status,display_name,metadata) VALUES (%s,%s,%s,'connected',%s,'{\"direct_connection\":true}'::jsonb) RETURNING id",
                        (user_id, provider, account_id, claims.get("email") or claims.get("name")))
            connection_id = cur.fetchone()["id"]
    credentials = {"access_token": tokens["access_token"], "refresh_token": tokens.get("refresh_token"),
                   "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=int(tokens.get("expires_in", 3600)))).isoformat(),
                   "scope": tokens.get("scope", ""), "token_type": tokens.get("token_type", "Bearer")}
    if not credentials["refresh_token"]:
        try:
            prior = connections_service.get_provider_credentials_for_user(
                conn, connection_id=connection_id, user_id=user_id
            )
            credentials["refresh_token"] = prior.get("refresh_token")
        except NotFoundError:
            # A first-time connection has no stored token to retain.
            pass
    if not credentials["refresh_token"]:
        raise AppError("The provider did not grant offline access. Reconnect and try again.", code="provider_reauthorization_required", status_code=401)
    connections_service.store_provider_credentials_for_user(conn, connection_id=connection_id, user_id=user_id, credentials=credentials)
    return user_id

