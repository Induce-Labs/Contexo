"""Telegram: account linking for signed-in users, and the bot webhook."""

from __future__ import annotations

import hmac
import json

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response

from app.api.routes.provider_webhooks import _read_body
from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import get_settings
from app.core.db import get_connection
from app.integrations.telegram import get_bot
from app.services import telegram

router = APIRouter(tags=["telegram"])


@router.get("/connections/telegram/status")
def status(user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn:
        return telegram.connection_status(conn, user.user_id)


@router.post("/connections/telegram/link")
def link(response: Response, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    with get_connection() as conn:
        result = telegram.create_link(conn, user.user_id)
        conn.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/webhooks/telegram")
async def webhook(request: Request, background: BackgroundTasks) -> Response:
    settings = get_settings()
    if not settings.telegram_enabled:
        return Response(status_code=404)
    expected = settings.telegram_webhook_secret
    presented = request.headers.get("x-telegram-bot-api-secret-token", "")
    if not expected or not hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8")):
        return Response(status_code=401)
    body = await _read_body(request)
    if body is None:
        return Response(status_code=413)
    try:
        update = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        update = None
    bot = get_bot()
    # Malformed updates are acknowledged so Telegram does not retry them forever.
    if isinstance(update, dict) and bot:
        background.add_task(telegram.handle_update, update, bot)
    return Response(status_code=200)
