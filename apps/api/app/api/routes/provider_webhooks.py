"""Provider notifications are authenticated hints; jobs read the change feed."""

from __future__ import annotations

import hashlib
import hmac
import json

from fastapi import APIRouter, Request, Response
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool

from app.core.db import get_connection
from app.core.config import get_settings
from app.core.provider_secrets import decrypt_provider_credentials, encrypt_provider_credentials
from app.services import sync_queue

router = APIRouter(prefix="/webhooks", tags=["provider webhooks"])
_MAX_BODY = 1024 * 1024


async def _read_body(request: Request) -> bytes | None:
    if request.headers.get("content-length", "").isdigit() and int(request.headers["content-length"]) > _MAX_BODY:
        return None
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > _MAX_BODY:
            return None
    return bytes(body)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _enqueue_matching(provider: str, notices: list[tuple[str, str, str | None]]) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT r.id,r.subscription_id,r.subscription_secret_hash,r.subscription_resource_id,c.user_id
                           FROM provider_sync_roots r JOIN connected_accounts c ON c.id=r.connected_account_id
                           WHERE r.subscription_id=ANY(%s::text[]) AND c.provider=%s AND c.status='connected'
                             AND r.status IN ('pending','active','error') ORDER BY c.id,r.id""",
                        (list({entry[0] for entry in notices}), provider))
            rows = cur.fetchall()
        presented = [(subscription, _digest(secret), resource) for subscription, secret, resource in notices]
        for row in rows:
            expected = row["subscription_secret_hash"]
            if expected and any(subscription == row["subscription_id"] and hmac.compare_digest(expected, digest)
                                and (provider != "google_drive" or (resource and row["subscription_resource_id"] == resource))
                                for subscription, digest, resource in presented):
                sync_queue.enqueue(conn, root_id=row["id"], user_id=row["user_id"])
        conn.commit()


@router.post("/google-drive", status_code=204)
async def google_drive_notification(request: Request) -> Response:
    channel = request.headers.get("x-goog-channel-id", "")
    secret = request.headers.get("x-goog-channel-token", "")
    resource = request.headers.get("x-goog-resource-id", "")
    if channel and secret and resource and max(map(len, (channel, secret, resource))) <= 512:
        await run_in_threadpool(_enqueue_matching, "google_drive", [(channel, secret, resource)])
    return Response(status_code=204)


@router.post("/onedrive")
async def onedrive_notification(request: Request) -> Response:
    validation = request.query_params.get("validationToken")
    if validation is not None:
        if len(validation) > 4096:
            return Response(status_code=400)
        return PlainTextResponse(validation, headers={"X-Content-Type-Options": "nosniff"})
    body = await _read_body(request)
    if body is None:
        return Response(status_code=413)
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return Response(status_code=400)
    notices = payload.get("value") if isinstance(payload, dict) else None
    if not isinstance(notices, list) or len(notices) > 1000:
        return Response(status_code=400)
    # Coalesce duplicate hints; provider delta remains the source of truth.
    seen: set[tuple[str, str]] = set()
    for notice in notices:
        if not isinstance(notice, dict):
            continue
        subscription, secret = notice.get("subscriptionId"), notice.get("clientState")
        if not isinstance(subscription, str) or not isinstance(secret, str) or not subscription or not secret:
            continue
        if max(len(subscription), len(secret)) > 512 or (subscription, secret) in seen:
            continue
        seen.add((subscription, secret))
    if seen:
        await run_in_threadpool(_enqueue_matching, "onedrive", [(subscription, secret, None) for subscription, secret in seen])
    return Response(status_code=202)


def _notion_secret(candidate: str | None = None) -> tuple[str | None, bool]:
    """Store the first bootstrapped verification token encrypted; never replace it."""
    with get_connection() as conn, conn.cursor() as cur:
        if candidate is not None:
            encrypted = encrypt_provider_credentials({"verification_token": candidate})
            cur.execute("INSERT INTO notion_webhook_secret(id,encrypted_payload) VALUES (true,%s) ON CONFLICT (id) DO NOTHING", (encrypted,))
        cur.execute("SELECT encrypted_payload FROM notion_webhook_secret WHERE id=true")
        row = cur.fetchone()
        conn.commit()
    if not row:
        return None, False
    stored = decrypt_provider_credentials(row["encrypted_payload"]).get("verification_token")
    if not isinstance(stored, str) or not stored:
        return None, False
    return stored, candidate is not None and hmac.compare_digest(stored.encode("utf-8"), candidate.encode("utf-8"))


def _enqueue_notion_workspaces(workspace_ids: list[str]) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT r.id,c.user_id FROM provider_sync_roots r
                       JOIN connected_accounts c ON c.id=r.connected_account_id
                       WHERE c.provider='notion' AND c.provider_account_id=ANY(%s::text[]) AND c.status='connected'
                         AND r.status IN ('pending','active','error') ORDER BY c.id,r.id""", (workspace_ids,))
        rows = cur.fetchall()
        for row in rows:
            sync_queue.enqueue(conn, root_id=row["id"], user_id=row["user_id"])
        conn.commit()


@router.post("/notion")
async def notion_notification(request: Request) -> Response:
    body = await _read_body(request)
    if body is None:
        return Response(status_code=413)
    bootstrap = get_settings().notion_webhook_bootstrap_secret
    presented = request.query_params.get("setup", "")
    authorized_setup = bool(bootstrap and len(bootstrap) >= 32 and hmac.compare_digest(bootstrap.encode("utf-8"), presented.encode("utf-8")))
    if authorized_setup:
        try:
            candidate = json.loads(body).get("verification_token")
        except (ValueError, AttributeError):
            candidate = None
        if isinstance(candidate, str) and 1 <= len(candidate) <= 512:
            _, matches = await run_in_threadpool(_notion_secret, candidate)
            return Response(status_code=200 if matches else 409)
    secret, _ = await run_in_threadpool(_notion_secret)
    signature = request.headers.get("x-notion-signature", "")
    if not secret:
        return Response(status_code=503)
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode("ascii"), signature.encode("utf-8")):
        return Response(status_code=401)
    try:
        payload = json.loads(body)
    except ValueError:
        return Response(status_code=400)
    events = payload if isinstance(payload, list) else [payload]
    if not events or len(events) > 1000:
        return Response(status_code=400)
    workspaces = set()
    for event in events:
        workspace_id = event.get("workspace_id") if isinstance(event, dict) else None
        if not isinstance(workspace_id, str) or not workspace_id or len(workspace_id) > 128:
            return Response(status_code=400)
        workspaces.add(workspace_id)
    await run_in_threadpool(_enqueue_notion_workspaces, sorted(workspaces))
    return Response(status_code=200)
