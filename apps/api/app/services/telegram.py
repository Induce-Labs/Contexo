"""Telegram source: link a Telegram account, receive messages, and add one message
to one Space only after the user explicitly picks the Space and confirms.

Gate: receiving a message stores it encrypted as a short-lived candidate and
nothing else. No item is created and no extraction, chunking or embedding runs
until `add_candidate_to_space`, which then uses the shared Space pipeline
(`spaces.add_items`)."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import psycopg

from app.core.config import get_settings
from app.core.db import get_connection, reset_auth_subject, set_auth_subject
from app.core.errors import AppError, ConflictError
from app.core.logging import configure_logging, get_logger
from app.core.provider_secrets import decrypt_provider_credentials, encrypt_provider_credentials
from app.integrations.telegram import TelegramAPIError, TelegramBot, get_bot
from app.services import connections, items, spaces

log = get_logger(__name__)

ALLOWED_UPDATES = ["message", "callback_query"]
LINK_TTL = timedelta(minutes=15)
CANDIDATE_TTL = timedelta(hours=24)
MAX_SPACE_BUTTONS = 10
_URL = re.compile(r"^https?://\S+$", re.I)

START_TEXT = (
    "Contexo saves what you send here into your Contexo Spaces.\n\n"
    "To connect, open Contexo → Connections → Telegram and tap “Connect Telegram”.\n\n"
    "How it works: send me a text or a link. Nothing is added to Contexo until you pick a Space "
    "and confirm for that one message. Messages you don’t add are deleted after 24 hours.\n\n"
    "/help · /privacy · /disconnect"
)
HELP_TEXT = (
    "Send me a text message or a single link, then choose a Space and confirm.\n"
    "Only that one message is added. Photos, files and voice notes aren’t supported yet.\n"
    "I only work in this private chat, not in groups.\n\n"
    "/privacy – what happens to your messages\n/disconnect – unlink this Telegram account"
)
PRIVACY_TEXT = (
    "What Contexo does with your messages:\n"
    "• A message you send is held encrypted for up to 24 hours so you can choose a Space. "
    "If you don’t add it, it is deleted.\n"
    "• When you confirm “Add to Space”, that one message is saved to your Contexo account and processed by Contexo’s AI "
    "pipeline (extraction, chunking and embeddings, which are created by our embedding provider) so it becomes searchable in that Space.\n"
    "• Nothing is processed until you confirm a specific message and Space. Other messages in this chat are never imported.\n"
    "• Forwarded messages can’t be added, because their author hasn’t consented.\n"
    "• /disconnect stops future messages from being linked and deletes messages still waiting for a Space."
)
NOT_LINKED_TEXT = "This Telegram account isn’t connected to Contexo yet. Open Contexo → Connections → Telegram to connect."
LINK_EXPIRED_TEXT = "This connect link has expired or was already used. Open Contexo → Connections → Telegram and try again."
LINKED_ELSEWHERE_TEXT = "This Telegram account is already connected to a different Contexo account. Disconnect it there first."
LINKED_TEXT = (
    "Connected to Contexo.\n\nSend me a text or a link. Nothing is added until you choose a Space and confirm for that message. "
    "Confirmed messages are processed by Contexo’s AI pipeline (extraction, chunking and embeddings) so they’re searchable "
    "in that Space. /privacy for details."
)
FORWARDED_TEXT = "Forwarded messages can’t be added to Contexo, because their author hasn’t consented. Nothing was added."
TEXT_ONLY_TEXT = "Only text messages and links are supported right now. Nothing was added to Contexo."
NO_SPACES_TEXT = "You don’t have any Spaces yet. Create one in Contexo, then send the message again. Nothing was added."
RECEIVED_TEXT = (
    "Received. This message has not been added to Contexo.\n"
    "Choose a Space to add it to (this expires in 24 hours):"
)
DISCONNECTED_TEXT = "Disconnected. New messages won’t be linked to Contexo. Items you already added stay in Contexo."
UNAVAILABLE_TEXT = "This message can no longer be added (it expired, was dismissed, or the Space isn’t available). Send it again to retry."


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


@contextmanager
def _as_user(subject: str) -> Iterator[psycopg.Connection]:
    """Act as the linked Contexo user so row-level security applies as for their own requests."""
    token = set_auth_subject(subject)
    try:
        with get_connection() as conn:
            yield conn
    finally:
        reset_auth_subject(token)


# --- Connections page --------------------------------------------------------

def _configured() -> bool:
    settings = get_settings()
    return bool(settings.telegram_enabled and settings.telegram_bot_token and settings.telegram_bot_username)


def create_link(conn: psycopg.Connection, user_id: str) -> dict[str, Any]:
    if not _configured():
        raise AppError("Telegram is not configured", code="telegram_not_configured", status_code=503)
    token = secrets.token_urlsafe(24)  # 32 chars; /start payloads allow up to 64 of [A-Za-z0-9_-]
    with conn.cursor() as cur:
        cur.execute("DELETE FROM telegram_link_tokens WHERE user_id=%s", (user_id,))
        cur.execute("INSERT INTO telegram_link_tokens(token_digest,user_id,expires_at) VALUES(%s,%s,now()+%s)",
                    (_digest(token), user_id, LINK_TTL))
    username = get_settings().telegram_bot_username.lstrip("@")
    return {"link": f"https://t.me/{username}?start={token}", "expires_in": int(LINK_TTL.total_seconds())}


def connection_status(conn: psycopg.Connection, user_id: str) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute("""SELECT id,display_name FROM connected_accounts WHERE user_id=%s AND provider='telegram'
                       AND status='connected' ORDER BY connected_at DESC LIMIT 1""", (user_id,))
        row = cur.fetchone()
    username = get_settings().telegram_bot_username
    return {"configured": _configured(), "connected": bool(row), "connection_id": str(row["id"]) if row else None,
            "display_name": row["display_name"] if row else None, "bot_username": username.lstrip("@") if username else None}


# --- Webhook updates ---------------------------------------------------------

def handle_update(update: dict[str, Any], bot: TelegramBot) -> None:
    update_id = update.get("update_id")
    if not isinstance(update_id, int):
        return
    if not _record_update(update_id):
        return
    try:
        if isinstance(update.get("message"), dict):
            _on_message(update["message"], bot)
        elif isinstance(update.get("callback_query"), dict):
            _on_callback(update["callback_query"], bot)
    except TelegramAPIError as exc:
        log.warning("telegram_api_failed", method=exc.method)


def _record_update(update_id: int) -> bool:
    """True the first time Telegram delivers this update; retries are ignored."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT public.record_telegram_update(%s) AS fresh", (update_id,))
        return bool(cur.fetchone()["fresh"])


def _subject(telegram_user_id: int) -> str | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT user_id FROM public.resolve_telegram_subject(%s)", (str(telegram_user_id),))
        row = cur.fetchone()
    return row["user_id"] if row else None


def _on_message(message: dict[str, Any], bot: TelegramBot) -> None:
    chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
    sender = message.get("from") if isinstance(message.get("from"), dict) else {}
    chat_id, sender_id = chat.get("id"), sender.get("id")
    if not isinstance(chat_id, int) or not isinstance(sender_id, int):
        return
    if chat.get("type") != "private":
        # Group and channel content is out of scope: it needs every participant's consent.
        bot.call("leaveChat", chat_id=chat_id)
        return
    text = message.get("text") if isinstance(message.get("text"), str) else None
    if text and text.startswith("/"):
        command, _, arg = text.partition(" ")
        command = command.split("@", 1)[0].lower()
        if command == "/start":
            _start(bot, chat_id, sender, arg.strip())
        elif command == "/help":
            bot.send_message(chat_id, HELP_TEXT)
        elif command == "/privacy":
            bot.send_message(chat_id, PRIVACY_TEXT)
        elif command == "/disconnect":
            _disconnect(bot, chat_id, sender_id)
        else:
            bot.send_message(chat_id, HELP_TEXT)
        return
    subject = _subject(sender_id)
    if not subject:
        bot.send_message(chat_id, NOT_LINKED_TEXT)
        return
    if any(key in message for key in ("forward_origin", "forward_from", "forward_from_chat", "forward_sender_name")):
        # Third-party content: only its author could consent to AI processing.
        bot.send_message(chat_id, FORWARDED_TEXT)
        return
    if not text or not text.strip():
        bot.send_message(chat_id, TEXT_ONLY_TEXT)
        return
    with _as_user(subject) as conn:
        space_rows = spaces.list_spaces(conn, subject)
        if not space_rows:
            candidate_id = None
        else:
            candidate_id = _store_candidate(conn, subject, sender_id, chat_id, message, text)
    if candidate_id is None:
        bot.send_message(chat_id, NO_SPACES_TEXT)
        return
    bot.send_message(chat_id, RECEIVED_TEXT, buttons=_space_buttons(candidate_id, space_rows))


def _store_candidate(conn: psycopg.Connection, subject: str, sender_id: int, chat_id: int,
                     message: dict[str, Any], text: str) -> UUID:
    date = message.get("date")
    message_date = datetime.fromtimestamp(date, tz=timezone.utc) if isinstance(date, int) else None
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO telegram_candidates(user_id,telegram_user_id,chat_id,message_id,message_date,
                           encrypted_payload,expires_at)
                       VALUES(%s,%s,%s,%s,%s,%s,now()+%s)
                       ON CONFLICT(owner_id,chat_id,message_id) DO NOTHING RETURNING id""",
                    (subject, sender_id, chat_id, message.get("message_id"), message_date,
                     encrypt_provider_credentials({"text": text}), CANDIDATE_TTL))
        row = cur.fetchone()
        if not row:
            cur.execute("SELECT id FROM telegram_candidates WHERE user_id=%s AND chat_id=%s AND message_id=%s",
                        (subject, chat_id, message.get("message_id")))
            row = cur.fetchone()
    return row["id"]


def _start(bot: TelegramBot, chat_id: int, sender: dict[str, Any], token: str) -> None:
    if not token:
        bot.send_message(chat_id, START_TEXT)
        return
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT user_id FROM public.consume_telegram_link_token(%s)", (_digest(token),))
        row = cur.fetchone()
    if not row:
        bot.send_message(chat_id, LINK_EXPIRED_TEXT)
        return
    subject, sender_id = row["user_id"], sender["id"]
    existing = _subject(sender_id)
    if existing and existing != subject:
        bot.send_message(chat_id, LINKED_ELSEWHERE_TEXT)
        return
    name = ("@" + sender["username"]) if isinstance(sender.get("username"), str) else sender.get("first_name")
    metadata = {"consent_notice_version": 1, "linked_at": datetime.now(timezone.utc).isoformat()}
    try:
        with _as_user(subject) as conn, conn.cursor() as cur:
            # One Telegram account per Contexo user: linking a new one replaces the old link.
            cur.execute("""UPDATE connected_accounts SET status='disconnected',disconnected_at=now(),updated_at=now()
                           WHERE user_id=%s AND provider='telegram' AND status='connected' AND provider_account_id<>%s""",
                        (subject, str(sender_id)))
            cur.execute("""INSERT INTO connected_accounts(user_id,provider,provider_account_id,status,display_name,metadata)
                           VALUES(%s,'telegram',%s,'connected',%s,%s::jsonb)
                           ON CONFLICT(user_id,provider,provider_account_id) DO UPDATE SET status='connected',
                             disconnected_at=NULL,connected_at=now(),updated_at=now(),display_name=EXCLUDED.display_name,
                             metadata=connected_accounts.metadata||EXCLUDED.metadata""",
                        (subject, str(sender_id), name if isinstance(name, str) else None, json.dumps(metadata)))
    except psycopg.errors.UniqueViolation:
        bot.send_message(chat_id, LINKED_ELSEWHERE_TEXT)
        return
    bot.send_message(chat_id, LINKED_TEXT)


def _disconnect(bot: TelegramBot, chat_id: int, sender_id: int) -> None:
    subject = _subject(sender_id)
    if subject:
        with _as_user(subject) as conn:
            with conn.cursor() as cur:
                cur.execute("""SELECT id FROM connected_accounts WHERE user_id=%s AND provider='telegram'
                               AND provider_account_id=%s AND status='connected'""", (subject, str(sender_id)))
                row = cur.fetchone()
            if row:
                connections.disconnect_connection_for_user(conn, connection_id=row["id"], user_id=subject)
    bot.send_message(chat_id, DISCONNECTED_TEXT if subject else NOT_LINKED_TEXT)


# --- Inline buttons ----------------------------------------------------------

def _b64(value: UUID) -> str:
    return base64.urlsafe_b64encode(value.bytes).decode("ascii").rstrip("=")


def _pack(action: str, candidate_id: UUID, space_id: UUID | None = None) -> str:
    # callback_data is capped at 64 bytes; two base64 UUIDs fit in 48.
    return ":".join([action, _b64(candidate_id)] + ([_b64(space_id)] if space_id else []))


def _unpack(data: Any) -> tuple[str, UUID, UUID | None] | None:
    if not isinstance(data, str):
        return None
    parts = data.split(":")
    try:
        ids = [UUID(bytes=base64.urlsafe_b64decode(part + "==")) for part in parts[1:]]
    except ValueError:
        return None
    action = parts[0]
    if action in {"p", "c"} and len(ids) == 2:
        return action, ids[0], ids[1]
    if action in {"b", "d"} and len(ids) == 1:
        return action, ids[0], None
    return None


def _space_buttons(candidate_id: UUID, space_rows: list[dict[str, Any]]) -> list[list[dict[str, str]]]:
    rows = [[{"text": str(s["name"])[:60], "callback_data": _pack("p", candidate_id, s["id"])}]
            for s in space_rows[:MAX_SPACE_BUTTONS]]
    return rows + [[{"text": "Dismiss", "callback_data": _pack("d", candidate_id)}]]


def _open_candidate(conn: psycopg.Connection, subject: str, candidate_id: UUID) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute("""SELECT id,status FROM telegram_candidates WHERE id=%s AND user_id=%s
                       AND status IN ('pending','failed') AND expires_at>now() AND encrypted_payload IS NOT NULL""",
                    (candidate_id, subject))
        return cur.fetchone()


def _on_callback(callback: dict[str, Any], bot: TelegramBot) -> None:
    callback_id = callback.get("id")
    sender = callback.get("from") if isinstance(callback.get("from"), dict) else {}
    message = callback.get("message") if isinstance(callback.get("message"), dict) else {}
    chat_id = (message.get("chat") or {}).get("id")
    message_id = message.get("message_id")
    parsed = _unpack(callback.get("data"))
    if not isinstance(callback_id, str):
        return
    if not parsed or not isinstance(chat_id, int) or not isinstance(message_id, int) or not isinstance(sender.get("id"), int):
        bot.answer_callback(callback_id, "This button is no longer valid.")
        return
    subject = _subject(sender["id"])
    if not subject:
        bot.answer_callback(callback_id, "Connect Telegram in Contexo first.")
        return
    action, candidate_id, space_id = parsed

    if action == "c":
        outcome, space_name = add_candidate_to_space(subject, candidate_id, space_id)
        if outcome == "failed":
            bot.edit_message(chat_id, message_id, "Couldn’t add this message. Nothing was added to Contexo.",
                             buttons=[[{"text": "Try again", "callback_data": _pack("c", candidate_id, space_id)}],
                                      [{"text": "Dismiss", "callback_data": _pack("d", candidate_id)}]])
        elif outcome == "unavailable":
            bot.edit_message(chat_id, message_id, UNAVAILABLE_TEXT)
        else:
            bot.edit_message(chat_id, message_id, f"Added to “{space_name}”. Contexo is processing it now.")
        bot.answer_callback(callback_id)
        return

    with _as_user(subject) as conn:
        candidate = _open_candidate(conn, subject, candidate_id)
        if not candidate:
            text, buttons = UNAVAILABLE_TEXT, None
        elif action == "d":
            with conn.cursor() as cur:
                cur.execute("UPDATE telegram_candidates SET status='dismissed',encrypted_payload=NULL WHERE id=%s AND user_id=%s",
                            (candidate_id, subject))
            text, buttons = "Dismissed. Nothing was added to Contexo.", None
        elif action == "b":
            text, buttons = RECEIVED_TEXT, _space_buttons(candidate_id, spaces.list_spaces(conn, subject))
        else:
            try:
                space = spaces.get_space(conn, space_id, subject)
            except AppError:
                space = None
            if not space:
                text, buttons = UNAVAILABLE_TEXT, None
            else:
                text = (f"Add this message to “{space['name']}”?\n\n"
                        "If you confirm, Contexo will save this one message and process it with AI: extraction, chunking and "
                        "embeddings (created by our embedding provider), so it’s searchable in that Space. "
                        "No other message is added. Nothing happens unless you tap Confirm.")
                buttons = [[{"text": "Confirm – add to Space", "callback_data": _pack("c", candidate_id, space_id)}],
                           [{"text": "Back", "callback_data": _pack("b", candidate_id)},
                            {"text": "Dismiss", "callback_data": _pack("d", candidate_id)}]]
    bot.edit_message(chat_id, message_id, text, buttons=buttons)
    bot.answer_callback(callback_id)


# --- The only path from a Telegram message into the shared pipeline -----------

def add_candidate_to_space(subject: str, candidate_id: UUID, space_id: UUID) -> tuple[str, str | None]:
    """Save one confirmed message and add it to one Space. Returns (outcome, space name)."""
    try:
        with _as_user(subject) as conn, conn.cursor() as cur:
            cur.execute("""SELECT id,status,chat_id,message_id,telegram_user_id,message_date,encrypted_payload,
                                  expires_at>now() AS live,space_id
                           FROM telegram_candidates WHERE id=%s AND user_id=%s FOR UPDATE""", (candidate_id, subject))
            candidate = cur.fetchone()
            if candidate and candidate["status"] == "added":
                space = spaces.get_space(conn, candidate["space_id"], subject)
                return "added", space["name"]
            if (not candidate or candidate["status"] not in ("pending", "failed") or not candidate["live"]
                    or not candidate["encrypted_payload"]):
                return "unavailable", None
            space = spaces.get_space(conn, space_id, subject)  # server-side Space authorization
            text = decrypt_provider_credentials(candidate["encrypted_payload"])["text"]
            item_id = _save_item(conn, subject, candidate, text)
            spaces.add_items(conn, space_id, subject, [item_id])
            cur.execute("""UPDATE telegram_candidates SET status='added',space_id=%s,item_id=%s,confirmed_at=now(),
                           encrypted_payload=NULL WHERE id=%s AND user_id=%s""", (space_id, item_id, candidate_id, subject))
            return "added", space["name"]
    except AppError as exc:
        if exc.status_code in (403, 404):
            return "unavailable", None
        failure = exc.code
    except Exception as exc:  # noqa: BLE001 - recorded as a failed add, never as added
        failure = type(exc).__name__
    log.warning("telegram_add_failed", candidate_id=str(candidate_id), error=failure)
    with _as_user(subject) as conn, conn.cursor() as cur:
        cur.execute("UPDATE telegram_candidates SET status='failed' WHERE id=%s AND user_id=%s AND status='pending'",
                    (candidate_id, subject))
    return "failed", None


def _save_item(conn: psycopg.Connection, subject: str, candidate: dict[str, Any], text: str) -> UUID:
    stripped = text.strip()
    url = stripped if _URL.match(stripped) else None
    message_date = candidate.get("message_date")
    metadata = {"provider": "telegram", "telegram": {
        "chat_id": candidate["chat_id"], "message_id": candidate["message_id"],
        "sender_id": candidate["telegram_user_id"],
        "message_date": message_date.isoformat() if message_date else None}}
    try:
        row = items.create_item_for_user(
            conn, user_id=subject, title=None if url else stripped.splitlines()[0][:120], source_url=url,
            extracted_text=None if url else text, indexed_text=text, content_type_hint=None if url else "text",
            has_selected_text=not url, metadata=metadata)
        return row["id"]
    except ConflictError as exc:
        # Already saved in Contexo: add the existing item instead of duplicating it.
        return UUID(exc.details["item_id"])


# --- Operator commands: python -m app.services.telegram <command> --------------

def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    configure_logging(debug=False)  # keeps httpx quiet: its request logs would contain the bot token
    if command in ("set-webhook", "poll") and not get_settings().telegram_enabled:
        raise SystemExit("Telegram is disabled (TELEGRAM_ENABLED is not true)")
    bot = get_bot()
    if not bot:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
    settings = get_settings()
    if command == "set-webhook" and len(sys.argv) == 3:
        if not settings.telegram_webhook_secret:
            raise SystemExit("TELEGRAM_WEBHOOK_SECRET is not set")
        bot.call("setWebhook", url=sys.argv[2], secret_token=settings.telegram_webhook_secret,
                 allowed_updates=ALLOWED_UPDATES, drop_pending_updates=True)
        bot.call("setMyCommands", commands=[{"command": "help", "description": "How to use Contexo"},
                                            {"command": "privacy", "description": "What happens to your messages"},
                                            {"command": "disconnect", "description": "Unlink this Telegram account"}])
        print("Webhook set.")
    elif command == "delete-webhook":
        bot.call("deleteWebhook")
        print("Webhook deleted.")
    elif command == "webhook-info":
        info = bot.call("getWebhookInfo")
        print({key: info.get(key) for key in ("url", "pending_update_count", "last_error_message", "allowed_updates")})
    elif command == "poll":
        # Local development only: never run alongside a webhook for the same bot.
        bot.call("deleteWebhook")
        print("Polling Telegram. Ctrl+C to stop.")
        offset = None
        while True:
            try:
                updates = bot.call("getUpdates", offset=offset, timeout=30, allowed_updates=ALLOWED_UPDATES, http_timeout=40)
            except TelegramAPIError as exc:
                log.warning("telegram_poll_failed", method=exc.method)
                continue
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    handle_update(update, bot)
                except Exception as exc:  # noqa: BLE001 - keep polling
                    log.warning("telegram_update_failed", error=type(exc).__name__)
    else:
        raise SystemExit("usage: python -m app.services.telegram set-webhook <https-url> | delete-webhook | webhook-info | poll")


if __name__ == "__main__":
    main()
