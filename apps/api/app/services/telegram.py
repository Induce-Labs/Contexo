"""Telegram source: link a Telegram account, receive texts, links, photos and files,
and save one message only after the user taps a button for that message.

Gate: receiving a message stores it encrypted as a short-lived candidate and
nothing else (for photos and files, only Telegram's file_id: the bytes are fetched
on confirm). No item is created until `add_candidate_to_space`. "Just save it"
stores the item in Recents and Collection with no AI processing; extraction,
chunking and embeddings run only when the user confirms a Space, through the
shared Space pipeline (`spaces.add_items`)."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import PurePath
from typing import Any
from uuid import UUID

import psycopg

from app.core.config import get_settings
from app.core.db import get_connection, reset_auth_subject, set_auth_subject
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.logging import configure_logging, get_logger
from app.core.provider_secrets import decrypt_provider_credentials, encrypt_provider_credentials
from app.integrations.telegram import TelegramAPIError, TelegramBot, get_bot
from app.services import connections, items, spaces
from app.services.upload_formats import FORMATS

log = get_logger(__name__)

ALLOWED_UPDATES = ["message", "callback_query"]
LINK_TTL = timedelta(minutes=15)
CANDIDATE_TTL = timedelta(hours=1)
MENU_TTL_SECONDS = 3600  # /addtospace menus stop working after this; send /addtospace again
SPACES_PER_PAGE = 8
MAX_ALBUM_ITEMS = 5
ALBUM_WAIT_SECONDS = 2
MAX_FILE_BYTES = 20 * 1024 * 1024  # largest file the Bot API lets a bot download
_URL = re.compile(r"^https?://\S+$", re.I)
_FILE_TYPES = ", ".join(sorted(FORMATS))

BOT_COMMANDS = [{"command": "help", "description": "How to use Contexo"},
                {"command": "addtospace", "description": "Add a saved item to a Space"},
                {"command": "privacy", "description": "What happens to your messages"},
                {"command": "disconnect", "description": "Unlink this Telegram account"}]

START_TEXT = (
    "Contexo saves what you send here into your Contexo account.\n\n"
    "To connect, open Contexo → Connections → Telegram and tap “Connect Telegram”.\n\n"
    "How it works: send me a text, a link, a photo or a file. Nothing is saved until you tap “Just save it” "
    "or pick a Space and confirm for that one message. Messages you don’t save are deleted after 1 hour.\n\n"
    "/help · /addtospace · /privacy · /disconnect"
)
HELP_TEXT = (
    "Send me a text, a single link, a photo or a file, then tap “Just save it” (it goes to Recents and Collection) "
    "or choose a Space and confirm.\n"
    f"Only that one message is saved. Supported files: {_FILE_TYPES} (up to 20 MB). Voice notes and videos aren’t supported yet.\n"
    "I only work in this private chat, not in groups.\n\n"
    "/addtospace – add something you already saved to a Space\n"
    "/privacy – what happens to your messages\n/disconnect – unlink this Telegram account"
)
PRIVACY_TEXT = (
    "What Contexo does with your messages:\n"
    "• A message you send is held encrypted for up to 1 hour so you can decide. For photos and files, only Telegram’s "
    "reference is held; the file is downloaded only when you save it. If you don’t save it, it is deleted.\n"
    "• “Just save it” stores that one message in your Contexo account (Recents and Collection). It isn’t processed by AI.\n"
    "• When you confirm “Add to Space”, that one message is saved and processed by Contexo’s AI pipeline (extraction, "
    "chunking and embeddings, which are created by our embedding provider) so it becomes searchable in that Space.\n"
    "• Nothing is saved until you tap a button for a specific message. Other messages in this chat are never imported.\n"
    "• Forwarded messages can’t be saved, because their author hasn’t consented.\n"
    "• /disconnect stops future messages from being linked and deletes messages you haven’t saved."
)
NOT_LINKED_TEXT = "This Telegram account isn’t connected to Contexo yet. Open Contexo → Connections → Telegram to connect."
LINK_EXPIRED_TEXT = "This connect link has expired or was already used. Open Contexo → Connections → Telegram and try again."
LINKED_ELSEWHERE_TEXT = "This Telegram account is already connected to a different Contexo account. Disconnect it there first."
LINKED_TEXT = (
    "Connected to Contexo.\n\nSend me a text, a link, a photo or a file. Nothing is saved until you tap a button for that message. "
    "“Just save it” keeps it in Recents and Collection. Adding it to a Space also processes it with Contexo’s AI pipeline "
    "(extraction, chunking and embeddings) so it’s searchable in that Space. /privacy for details."
)
FORWARDED_TEXT = "Forwarded messages can’t be saved to Contexo, because their author hasn’t consented. Nothing was saved."
UNSUPPORTED_TEXT = f"I can save texts, links, photos and files ({_FILE_TYPES}). Nothing was saved to Contexo."
TOO_LARGE_TEXT = "Files must be 20 MB or smaller to save from Telegram. Nothing was saved to Contexo."
RECEIVED_TEXT = (
    "Received. This has not been saved to Contexo.\n"
    "Save it to Recents and Collection, or add it to a Space (this expires in 1 hour):"
)
ALBUM_RECEIVED_TEXT = (
    "Received {count} items. They have not been saved to Contexo.\n"
    "Save them to Recents and Collection, or add them to a Space (this expires in 1 hour):"
)
ALBUM_TOO_BIG_TEXT = f"You can send up to {MAX_ALBUM_ITEMS} photos or files at once. Nothing was saved. Send them again in smaller groups."
MENU_EXPIRED_TEXT = "This menu has expired. Send /addtospace again."
CANCEL_BUTTON = {"text": "Cancel", "callback_data": "X"}
PICK_RECENT_TEXT = "Which item you sent here do you want to add to a Space?"
NO_RECENTS_TEXT = "You haven’t saved anything from Telegram yet. Send me something and tap “Just save it” first."
CHOOSE_SPACE_TEXT = "Choose a Space for this message:"
NO_SPACES_TEXT = "You don’t have any Spaces yet. Create one in Contexo, or go back and tap “Just save it”."
SAVED_TEXT = "Saved to Contexo. Find it in Recents and Collection. It isn’t processed by AI unless you add it to a Space."
DISCONNECTED_TEXT = "Disconnected. New messages won’t be linked to Contexo. Items you already saved stay in Contexo."
UNAVAILABLE_TEXT = "This message can no longer be saved (it expired, was dismissed, or the Space isn’t available). Send it again to retry."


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
        elif command == "/addtospace":
            subject = _subject(sender_id)
            if not subject:
                bot.send_message(chat_id, NOT_LINKED_TEXT)
                return
            with _as_user(subject) as conn:
                text, buttons = _recents_view(conn, subject, 0)
            bot.send_message(chat_id, text, buttons=buttons)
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
    file, refusal = _attachment(message)
    if refusal:
        bot.send_message(chat_id, refusal)
        return
    if not file and (not text or not text.strip()):
        bot.send_message(chat_id, UNSUPPORTED_TEXT)
        return
    album = message.get("media_group_id") if file and isinstance(message.get("media_group_id"), str) else None
    payload = {"file": file, "album": album} if album else {"file": file} if file else {"text": text}
    with _as_user(subject) as conn:
        candidate_id = _store_candidate(conn, subject, sender_id, chat_id, message, payload)
    if not album:
        bot.send_message(chat_id, RECEIVED_TEXT, buttons=_menu_buttons(candidate_id))
        return
    # Telegram sends each album item as its own message: wait for the rest, then one prompt from the first item.
    time.sleep(ALBUM_WAIT_SECONDS)
    with _as_user(subject) as conn:
        members = _album_members(conn, subject, candidate_id)
        if not members or members[0]["id"] != candidate_id:
            return
        if len(members) > MAX_ALBUM_ITEMS:
            _close_candidates(conn, subject, [m["id"] for m in members], "dismissed")
    if len(members) > MAX_ALBUM_ITEMS:
        bot.send_message(chat_id, ALBUM_TOO_BIG_TEXT)
    else:
        bot.send_message(chat_id, ALBUM_RECEIVED_TEXT.format(count=len(members)), buttons=_menu_buttons(candidate_id))


def _album_members(conn: psycopg.Connection, subject: str, candidate_id: UUID, *, lock: bool = False) -> list[dict[str, Any]]:
    """Open candidates from the same album as candidate_id (just itself when it isn't in one), first message first.
    The album id lives only in the encrypted payload, so neighbours sent around the same time are decrypted and matched."""
    with conn.cursor() as cur:
        cur.execute("""SELECT o.id,o.status,o.chat_id,o.message_id,o.telegram_user_id,o.message_date,o.encrypted_payload
                       FROM telegram_candidates c JOIN telegram_candidates o
                         ON o.user_id=c.user_id AND o.chat_id=c.chat_id
                        AND o.message_date BETWEEN c.message_date-interval '1 minute' AND c.message_date+interval '1 minute'
                       WHERE c.id=%s AND c.user_id=%s AND o.status IN ('pending','failed') AND o.expires_at>now()
                         AND o.encrypted_payload IS NOT NULL
                       ORDER BY o.message_id""" + (" FOR UPDATE OF o" if lock else ""), (candidate_id, subject))
        rows = cur.fetchall()
    payloads = {row["id"]: decrypt_provider_credentials(row["encrypted_payload"]) for row in rows}
    album = payloads.get(candidate_id, {}).get("album")
    return [{**row, "payload": payloads[row["id"]]} for row in rows
            if row["id"] == candidate_id or (album and payloads[row["id"]].get("album") == album)]


def _close_candidates(conn: psycopg.Connection, subject: str, ids: list[UUID], status: str) -> None:
    with conn.cursor() as cur:
        cur.execute("UPDATE telegram_candidates SET status=%s,encrypted_payload=NULL WHERE id=ANY(%s) AND user_id=%s",
                    (status, ids, subject))


def _attachment(message: dict[str, Any]) -> tuple[dict[str, str] | None, str | None]:
    """(file to save later, refusal text). Only Telegram's file_id is kept until the user saves it."""
    if isinstance(message.get("photo"), list) and message["photo"] and isinstance(message["photo"][-1], dict):
        file, name = message["photo"][-1], _photo_name(message)  # largest size; always JPEG
    elif isinstance(message.get("document"), dict):
        file, name = message["document"], message["document"].get("file_name")
    elif any(key in message for key in ("video", "voice", "audio", "video_note", "sticker", "animation")):
        return None, UNSUPPORTED_TEXT
    else:
        return None, None
    if not isinstance(file.get("file_id"), str) or not isinstance(name, str) or PurePath(name).suffix.lower() not in FORMATS:
        return None, UNSUPPORTED_TEXT
    if isinstance(file.get("file_size"), int) and file["file_size"] > MAX_FILE_BYTES:
        return None, TOO_LARGE_TEXT
    return {"file_id": file["file_id"], "name": PurePath(name.replace("\\", "/")).name}, None


def _photo_name(message: dict[str, Any]) -> str:
    """Telegram photos have no file name: use the caption's first line, else the date it was sent."""
    caption = message.get("caption") if isinstance(message.get("caption"), str) else ""
    title = re.sub(r'[\\/:*?"<>|\s]+', " ", caption.strip().split("\n", 1)[0]).strip()[:80]
    if not title:
        date = message.get("date")
        sent = datetime.fromtimestamp(date, tz=timezone.utc) if isinstance(date, int) else datetime.now(timezone.utc)
        title = f"Telegram photo, {sent:%d %b %Y}"
    return f"{title}.jpg"


def _store_candidate(conn: psycopg.Connection, subject: str, sender_id: int, chat_id: int,
                     message: dict[str, Any], payload: dict[str, Any]) -> UUID:
    date = message.get("date")
    message_date = datetime.fromtimestamp(date, tz=timezone.utc) if isinstance(date, int) else None
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO telegram_candidates(user_id,telegram_user_id,chat_id,message_id,message_date,
                           encrypted_payload,expires_at)
                       VALUES(%s,%s,%s,%s,%s,%s,now()+%s)
                       ON CONFLICT(owner_id,chat_id,message_id) DO NOTHING RETURNING id""",
                    (subject, sender_id, chat_id, message.get("message_id"), message_date,
                     encrypt_provider_credentials(payload), CANDIDATE_TTL))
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
    # Received messages: p/c pick/confirm a Space, a<n> Space page n, b back, d dismiss, s just save.
    # Saved items (/addtospace): R<n> list page n, i/I<n> Space list for an item, q/k pick/confirm a Space,
    # x a Space that already holds the item, B back to the list (deletes the reply), X cancel.
    if action in {"p", "c", "q", "k"} and len(ids) == 2:
        return action, ids[0], ids[1]
    if (action in {"b", "d", "s", "i", "x", "B"} or re.fullmatch(r"[aI]\d{0,3}", action)) and len(ids) == 1:
        return action, ids[0], None
    if (action == "X" or re.fullmatch(r"R\d{0,3}", action)) and len(ids) <= 1:  # X: cancel
        return action, ids[0] if ids else None, None
    return None


def _menu_buttons(candidate_id: UUID) -> list[list[dict[str, str]]]:
    return [[{"text": "Just save it", "callback_data": _pack("s", candidate_id)}],
            [{"text": "Add to a Space", "callback_data": _pack("a", candidate_id)}],
            [{"text": "Dismiss", "callback_data": _pack("d", candidate_id)}]]


def _space_buttons(owner_id: UUID, space_rows: list[dict[str, Any]], page: int = 0, *,
                   pick: str = "p", page_action: str = "a", back: str = "b",
                   added: list[UUID] | None = None) -> list[list[dict[str, str]]]:
    """Space list for a received message (owner_id = candidate) or, with q/I/R0, for a saved item.
    Spaces in `added` already hold the item: shown ticked, and tapping one changes nothing."""
    start = page * SPACES_PER_PAGE
    rows = [[{"text": f"✓ {str(s['name'])[:50]} (added)", "callback_data": _pack("x", owner_id)}
             if s["id"] in (added or []) else
             {"text": str(s["name"])[:60], "callback_data": _pack(pick, owner_id, s["id"])}]
            for s in space_rows[start:start + SPACES_PER_PAGE]]
    paging = ([{"text": "‹ Previous", "callback_data": _pack(f"{page_action}{page - 1}", owner_id)}] if page else []) + (
        [{"text": "More ›", "callback_data": _pack(f"{page_action}{page + 1}", owner_id)}]
        if len(space_rows) > start + SPACES_PER_PAGE else [])
    return rows + ([paging] if paging else []) + [[{"text": "Back", "callback_data": _pack(back, owner_id)}]]


def _recents_view(conn: psycopg.Connection, subject: str, page: int) -> tuple[str, list[list[dict[str, str]]] | None]:
    """/addtospace: items saved through Telegram (newest first), 8 per page, to add one to a Space."""
    rows = _telegram_items(conn, subject, limit=SPACES_PER_PAGE + 1, offset=page * SPACES_PER_PAGE)
    if not rows:
        return NO_RECENTS_TEXT, None
    buttons = [[{"text": _item_label(row), "callback_data": _pack("i", row["id"])}] for row in rows[:SPACES_PER_PAGE]]
    paging = ([{"text": "‹ Previous", "callback_data": f"R{page - 1}"}] if page else []) + (
        [{"text": "More ›", "callback_data": f"R{page + 1}"}] if len(rows) > SPACES_PER_PAGE else [])
    return PICK_RECENT_TEXT, buttons + ([paging] if paging else []) + [[CANCEL_BUTTON]]


def _telegram_items(conn: psycopg.Connection, subject: str, *, limit: int, offset: int = 0,
                    item_id: UUID | None = None) -> list[dict[str, Any]]:
    """Items this user saved through Telegram, from the bot's own save records; anything else in Contexo is never listed."""
    with conn.cursor() as cur:
        cur.execute("""SELECT s.id,s.title,s.content_type,s.source_url,s.source_domain,max(c.confirmed_at) AS saved_at,
                              (array_agg(c.chat_id ORDER BY c.confirmed_at DESC))[1] AS chat_id,
                              (array_agg(c.message_id ORDER BY c.confirmed_at DESC))[1] AS message_id,
                              ARRAY(SELECT sp.id FROM space_saved_items x JOIN spaces sp ON sp.id=x.space_id
                                    WHERE x.item_id=s.id) AS space_ids
                       FROM telegram_candidates c JOIN saved_items s ON s.id=c.item_id AND s.user_id=c.user_id
                       WHERE c.user_id=%s AND c.status='added' AND (%s::uuid IS NULL OR s.id=%s::uuid)
                       GROUP BY s.id ORDER BY saved_at DESC, message_id DESC LIMIT %s OFFSET %s""",
                    (subject, item_id, item_id, limit, offset))
        return cur.fetchall()


def _telegram_item(conn: psycopg.Connection, subject: str, item_id: UUID) -> dict[str, Any]:
    rows = _telegram_items(conn, subject, limit=1, item_id=item_id)
    if not rows:
        raise NotFoundError("item")
    return rows[0]


_ICONS = {"image": "🖼", "link": "🔗", "text": "📝"}


def _item_label(row: dict[str, Any]) -> str:
    name = str(row.get("title") or row.get("source_domain") or row.get("source_url") or "Untitled").strip()
    if re.fullmatch(r"telegram-photo-\d+\.jpg", name):  # photos saved before they were named by caption/date
        name = "Photo"
    return f"{_ICONS.get(row.get('content_type'), '📄')} {name[:45]} · {_ago(row.get('saved_at'))}"


def _ago(when: datetime | None) -> str:
    seconds = (datetime.now(timezone.utc) - when).total_seconds() if when else 0
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{int(seconds // size)}{unit} ago"
    return "just now"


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

    if action == "x":
        bot.answer_callback(callback_id, "Already in this Space.")
        return
    # Answer the tap first: Telegram keeps the button spinning until then, and saving takes seconds.
    bot.answer_callback(callback_id)
    if action == "X":
        bot.edit_message(chat_id, message_id, "Cancelled. Nothing was changed.")
        return
    if action == "B":
        # The Space list is a reply under the item list: removing it leaves the user back on that list.
        try:
            bot.call("deleteMessage", chat_id=chat_id, message_id=message_id)
        except TelegramAPIError:  # e.g. too old to delete: show the list here instead
            text, buttons, _ = _saved_item_step(subject, "R0", None, None)
            bot.edit_message(chat_id, message_id, text, buttons=buttons)
        return
    if action[0] in "RIiqk":
        sent = message.get("date")
        if isinstance(sent, int) and time.time() - sent > MENU_TTL_SECONDS:
            bot.edit_message(chat_id, message_id, MENU_EXPIRED_TEXT)
            return
        text, buttons, original = _saved_item_step(subject, action, candidate_id, space_id)
        if action == "i" and original:
            # A reply quotes the photo or file itself, which says more than any name.
            bot.send_message(chat_id, text, buttons=buttons, reply_to=original)
        else:
            bot.edit_message(chat_id, message_id, text, buttons=buttons)
        return
    if action in ("c", "s"):
        target = space_id if action == "c" else None
        bot.edit_message(chat_id, message_id, "Saving…")  # also removes the buttons, so it can't be tapped twice
        outcome, space_name = add_candidate_to_space(subject, candidate_id, target)
        if outcome == "failed":
            bot.edit_message(chat_id, message_id, "Couldn’t save this message. Nothing was saved to Contexo.",
                             buttons=[[{"text": "Try again", "callback_data": _pack(action, candidate_id, target)}],
                                      [{"text": "Dismiss", "callback_data": _pack("d", candidate_id)}]])
        elif outcome == "unavailable":
            bot.edit_message(chat_id, message_id, UNAVAILABLE_TEXT)
        elif outcome == "unsupported":
            bot.edit_message(chat_id, message_id, UNSUPPORTED_TEXT)
        elif space_name:
            bot.edit_message(chat_id, message_id, f"Added to “{space_name}”. Contexo is processing it now.")
        else:
            bot.edit_message(chat_id, message_id, SAVED_TEXT)
        return

    with _as_user(subject) as conn:
        candidate = _open_candidate(conn, subject, candidate_id)
        if not candidate:
            text, buttons = UNAVAILABLE_TEXT, None
        elif action == "d":
            _close_candidates(conn, subject, [m["id"] for m in _album_members(conn, subject, candidate_id)] or [candidate_id],
                              "dismissed")
            text, buttons = "Dismissed. Nothing was added to Contexo.", None
        elif action == "b":
            text, buttons = RECEIVED_TEXT, _menu_buttons(candidate_id)
        elif action.startswith("a"):
            space_rows = spaces.list_spaces(conn, subject)
            text = CHOOSE_SPACE_TEXT if space_rows else NO_SPACES_TEXT
            buttons = _space_buttons(candidate_id, space_rows, int(action[1:] or 0))
        else:
            try:
                space = spaces.get_space(conn, space_id, subject)
            except AppError:
                space = None
            if not space:
                text, buttons = UNAVAILABLE_TEXT, None
            else:
                text = f"Add this to “{space['name']}”? It will be processed by AI so it’s searchable there."
                buttons = [[{"text": "Confirm", "callback_data": _pack("c", candidate_id, space_id)}],
                           [{"text": "Back", "callback_data": _pack("a", candidate_id)},
                            {"text": "Dismiss", "callback_data": _pack("d", candidate_id)}]]
    bot.edit_message(chat_id, message_id, text, buttons=buttons)


def _saved_item_step(subject: str, action: str, item_id: UUID | None, space_id: UUID | None
                     ) -> tuple[str, list[list[dict[str, str]]] | None, int | None]:
    """/addtospace: add an item saved through Telegram to a Space, without sending it again.
    Returns (text, buttons, the original Telegram message id when known)."""
    try:
        with _as_user(subject) as conn:
            if action.startswith("R"):
                return (*_recents_view(conn, subject, int(action[1:] or 0)), None)
            item = _telegram_item(conn, subject, item_id)  # only items sent through Telegram
            if action == "i" or action.startswith("I"):
                space_rows = spaces.list_spaces(conn, subject)
                return (f"Add this to which Space?" if space_rows else NO_SPACES_TEXT,
                        _space_buttons(item_id, space_rows, int(action[1:] or 0), pick="q", page_action="I", back="B",
                                       added=item["space_ids"]) + [[CANCEL_BUTTON]],
                        item["message_id"])
            space = spaces.get_space(conn, space_id, subject)  # server-side Space authorization
            if action == "q":
                return (f"Add this to “{space['name']}”? It will be processed by AI so it’s searchable there.",
                        [[{"text": "Confirm", "callback_data": _pack("k", item_id, space_id)}],
                         [{"text": "Back", "callback_data": _pack("I0", item_id)}, CANCEL_BUTTON]], None)
            spaces.add_items(conn, space_id, subject, [item_id])  # the same shared path as the web app
            return f"Added to “{space['name']}”. Contexo is processing it now.", None, None
    except AppError as exc:
        if exc.status_code in (403, 404):
            return "That item or Space isn’t available any more. Send /addtospace to start again.", None, None
        log.warning("telegram_add_saved_failed", error=exc.code)
        return "Couldn’t add it to the Space. Nothing was changed. Send /addtospace to try again.", None, None


# --- The only path from a Telegram message into the shared pipeline -----------

def add_candidate_to_space(subject: str, candidate_id: UUID, space_id: UUID | None) -> tuple[str, str | None]:
    """Save one confirmed message, and add it to one Space when space_id is given.
    Without a Space the item only appears in Recents and Collection and no AI runs.
    Returns (outcome, space name or None)."""
    try:
        with _as_user(subject) as conn, conn.cursor() as cur:
            cur.execute("""SELECT id,status,chat_id,message_id,telegram_user_id,message_date,encrypted_payload,
                                  expires_at>now() AS live,space_id
                           FROM telegram_candidates WHERE id=%s AND user_id=%s FOR UPDATE""", (candidate_id, subject))
            candidate = cur.fetchone()
            if candidate and candidate["status"] == "added":
                return "added", spaces.get_space(conn, candidate["space_id"], subject)["name"] if candidate["space_id"] else None
            if (not candidate or candidate["status"] not in ("pending", "failed") or not candidate["live"]
                    or not candidate["encrypted_payload"]):
                return "unavailable", None
            space = spaces.get_space(conn, space_id, subject) if space_id else None  # server-side Space authorization
            payload = decrypt_provider_credentials(candidate["encrypted_payload"])
            members = (_album_members(conn, subject, candidate_id, lock=True)[:MAX_ALBUM_ITEMS] if payload.get("album")
                       else [{**candidate, "payload": payload}])
            item_ids = [_save_item(conn, subject, member, member["payload"]) for member in members]
            if space_id:
                spaces.add_items(conn, space_id, subject, item_ids)
            for member, item_id in zip(members, item_ids):
                cur.execute("""UPDATE telegram_candidates SET status='added',space_id=%s,item_id=%s,confirmed_at=now(),
                               encrypted_payload=NULL WHERE id=%s AND user_id=%s""", (space_id, item_id, member["id"], subject))
            return "added", space["name"] if space else None
    except AppError as exc:
        if exc.status_code in (403, 404):
            return "unavailable", None
        if exc.status_code in (413, 415, 422):
            # The file itself can't be stored (wrong contents or size); retrying won't help.
            with _as_user(subject) as conn:
                _close_candidates(conn, subject, [m["id"] for m in _album_members(conn, subject, candidate_id)] or [candidate_id],
                                  "dismissed")
            return "unsupported", None
        failure = exc.code
    except TelegramAPIError as exc:
        failure = exc.method
    except Exception as exc:  # noqa: BLE001 - recorded as a failed add, never as added
        failure = type(exc).__name__
    log.warning("telegram_add_failed", candidate_id=str(candidate_id), error=failure)
    with _as_user(subject) as conn, conn.cursor() as cur:
        cur.execute("UPDATE telegram_candidates SET status='failed' WHERE id=%s AND user_id=%s AND status='pending'",
                    (candidate_id, subject))
    return "failed", None


def _save_item(conn: psycopg.Connection, subject: str, candidate: dict[str, Any], payload: dict[str, Any]) -> UUID:
    message_date = candidate.get("message_date")
    origin = {"chat_id": candidate["chat_id"], "message_id": candidate["message_id"],
              "sender_id": candidate["telegram_user_id"],
              "message_date": message_date.isoformat() if message_date else None}
    if "file" in payload:
        from app.api.routes.uploads import store_file  # the shared upload path, as Google Drive imports use it

        bot = get_bot()
        if not bot:
            raise TelegramAPIError("getFile")
        data = bot.download(payload["file"]["file_id"], max_bytes=MAX_FILE_BYTES)
        # shortcut: store_file commits on its own connection, so if the Space add then fails the file stays in
        # Collection and "Try again" saves a second copy; track item_id separately if this shows up in practice.
        saved = store_file(subject, payload["file"]["name"], data,
                           extra_metadata={"source_provider": "telegram", "telegram": origin})
        return UUID(saved["item_id"])
    text = payload["text"]
    stripped = text.strip()
    url = stripped if _URL.match(stripped) else None
    metadata = {"provider": "telegram", "telegram": origin}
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
        bot.call("setMyCommands", commands=BOT_COMMANDS)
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
        bot.call("setMyCommands", commands=BOT_COMMANDS)
        print("Polling Telegram. Ctrl+C to stop.")
        offset = None

        def handle(update: dict[str, Any]) -> None:
            try:
                handle_update(update, bot)
            except Exception as exc:  # noqa: BLE001 - keep polling
                log.warning("telegram_update_failed", error=type(exc).__name__)

        # Like the webhook's background tasks: one slow save (a file upload) doesn't hold up the next tap or photo.
        with ThreadPoolExecutor(max_workers=8) as pool:
            while True:
                try:
                    updates = bot.call("getUpdates", offset=offset, timeout=30, allowed_updates=ALLOWED_UPDATES, http_timeout=40)
                except TelegramAPIError as exc:
                    log.warning("telegram_poll_failed", method=exc.method)
                    continue
                for update in updates:
                    offset = update["update_id"] + 1
                    pool.submit(handle, update)
    else:
        raise SystemExit("usage: python -m app.services.telegram set-webhook <https-url> | delete-webhook | webhook-info | poll")


if __name__ == "__main__":
    main()
