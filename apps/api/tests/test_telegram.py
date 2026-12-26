from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.routes import telegram as routes
from app.core.errors import ConflictError, ForbiddenError
from app.core.provider_secrets import decrypt_provider_credentials, encrypt_provider_credentials
from app.integrations.telegram import TelegramAPIError, TelegramBot
from app.main import create_app
from app.services import telegram

KEY = "A" * 43 + "="  # 32 zero-ish bytes, URL-safe base64
SPACE = {"id": uuid4(), "name": "Research"}


class Bot:
    def __init__(self):
        self.sent, self.edits, self.calls, self.answers = [], [], [], []

    def send_message(self, chat_id, text, *, buttons=None, reply_to=None):
        self.sent.append((chat_id, text, buttons))
        self.replies = getattr(self, "replies", []) + [reply_to]

    def edit_message(self, chat_id, message_id, text, *, buttons=None):
        self.edits.append((text, buttons))

    def answer_callback(self, callback_id, text=None):
        self.answers.append(text)

    def call(self, method, **params):
        self.calls.append((method, params))


class Cursor:
    """Answers fetchone() from a list of (sql fragment, row) rules and records every statement."""

    def __init__(self, rules):
        self.rules, self.statements, self._row = rules, [], None

    def __enter__(self): return self
    def __exit__(self, *args): pass

    def execute(self, sql, params=()):
        self.statements.append((" ".join(sql.split()), params))
        self._row = next((row for fragment, row in self.rules if fragment in sql), None)

    def fetchone(self): return self._row
    def fetchall(self): return []


class Conn:
    def __init__(self, cursor): self._cursor = cursor
    def cursor(self): return self._cursor
    def __enter__(self): return self
    def __exit__(self, *args): pass


@pytest.fixture
def gate(monkeypatch):
    """Fails the test if anything reaches item creation or the Space pipeline."""
    ingested = []
    monkeypatch.setattr(telegram.items, "create_item_for_user", lambda *a, **k: ingested.append(("create", k)))
    monkeypatch.setattr(telegram.spaces, "add_items", lambda *a, **k: ingested.append(("add", a)))
    monkeypatch.setattr(telegram, "_record_update", lambda update_id: True)
    monkeypatch.setattr(telegram, "_subject", lambda telegram_user_id: "user-1")
    monkeypatch.setattr(telegram.spaces, "list_spaces", lambda conn, user_id: [SPACE])
    stored = []
    monkeypatch.setattr(telegram, "_store_candidate", lambda *a: stored.append(a) or uuid4())

    @contextmanager
    def as_user(subject):
        yield Conn(Cursor([("FROM telegram_candidates", {"id": uuid4(), "status": "pending"})]))
    monkeypatch.setattr(telegram, "_as_user", as_user)
    return SimpleNamespace(ingested=ingested, stored=stored)


def message(text=None, chat_type="private", **extra):
    body = {"message_id": 7, "date": 1_700_000_000, "chat": {"id": 42, "type": chat_type}, "from": {"id": 99, "first_name": "Z"}}
    if text is not None:
        body["text"] = text
    return {"update_id": 1, "message": {**body, **extra}}


def callback(data):
    return {"update_id": 2, "callback_query": {"id": "cb", "data": data, "from": {"id": 99},
                                               "message": {"message_id": 5, "chat": {"id": 42}}}}


# --- Consent gate: receiving and browsing never ingests ----------------------

def test_received_message_only_becomes_a_candidate(gate):
    bot = Bot()
    telegram.handle_update(message("remember this"), bot)
    assert len(gate.stored) == 1 and not gate.ingested
    text, buttons = bot.sent[0][1], bot.sent[0][2]
    assert "has not been saved" in text
    assert [row[0]["text"] for row in buttons] == ["Just save it", "Add to a Space", "Dismiss"]


@pytest.mark.parametrize("text", ["/start", "/help", "/privacy", "/unknown"])
def test_commands_do_not_ingest(gate, text):
    telegram.handle_update(message(text), Bot())
    assert not gate.stored and not gate.ingested


def test_group_messages_are_rejected(gate):
    bot = Bot()
    telegram.handle_update(message("hello group", chat_type="group"), bot)
    assert bot.calls == [("leaveChat", {"chat_id": 42})]
    assert not gate.stored and not gate.ingested


def test_photo_keeps_only_the_largest_file_id_until_saved(gate):
    bot = Bot()
    telegram.handle_update(message(photo=[{"file_id": "small"}, {"file_id": "big", "file_size": 1000}], caption="pic"), bot)
    assert gate.stored[0][-1] == {"file": {"file_id": "big", "name": "pic.jpg"}}  # named by its caption
    assert not gate.ingested and not bot.calls  # nothing downloaded


def test_supported_document_becomes_a_candidate(gate):
    telegram.handle_update(message(document={"file_id": "d", "file_name": "notes.pdf", "file_size": 10}), Bot())
    assert gate.stored[0][-1] == {"file": {"file_id": "d", "name": "notes.pdf"}} and not gate.ingested


@pytest.mark.parametrize("extra, reply", [
    ({"document": {"file_id": "d", "file_name": "tool.exe"}}, "UNSUPPORTED_TEXT"),
    ({"document": {"file_id": "d"}}, "UNSUPPORTED_TEXT"),
    ({"document": {"file_id": "d", "file_name": "big.pdf", "file_size": 21 * 1024 * 1024}}, "TOO_LARGE_TEXT"),
    ({"voice": {"file_id": "v"}}, "UNSUPPORTED_TEXT"),
])
def test_unsupported_attachments_are_not_stored(gate, extra, reply):
    bot = Bot()
    telegram.handle_update(message(**extra), bot)
    assert bot.sent[0][1] == getattr(telegram, reply)
    assert not gate.stored and not gate.ingested


def test_forwarded_messages_are_rejected(gate):
    bot = Bot()
    telegram.handle_update(message("someone else's words", forward_origin={"type": "user"}), bot)
    assert bot.sent[0][1] == telegram.FORWARDED_TEXT
    assert not gate.stored and not gate.ingested


def test_unlinked_sender_is_not_stored(gate, monkeypatch):
    monkeypatch.setattr(telegram, "_subject", lambda telegram_user_id: None)
    bot = Bot()
    telegram.handle_update(message("hi"), bot)
    assert bot.sent[0][1] == telegram.NOT_LINKED_TEXT and not gate.stored


def test_duplicate_update_is_ignored(gate, monkeypatch):
    monkeypatch.setattr(telegram, "_record_update", lambda update_id: False)
    bot = Bot()
    telegram.handle_update(message("hi"), bot)
    assert not bot.sent and not gate.stored


@pytest.mark.parametrize("action", ["a", "p", "b", "d"])
def test_picking_going_back_or_dismissing_does_not_ingest(gate, monkeypatch, action):
    monkeypatch.setattr(telegram.spaces, "get_space", lambda conn, space_id, user_id: SPACE)
    candidate = uuid4()
    data = telegram._pack(action, candidate, SPACE["id"] if action == "p" else None)
    bot = Bot()
    telegram.handle_update(callback(data), bot)
    assert not gate.ingested
    assert bot.edits, "the message should be updated"
    if action == "a":
        assert [row[0]["text"] for row in bot.edits[0][1]] == ["Research", "Back"]
    if action == "p":
        consent = bot.edits[0][0]  # shown before Confirm
        assert "Research" in consent and "processed by AI" in consent


def test_invalid_button_data_is_rejected(gate):
    bot = Bot()
    telegram.handle_update(callback("c:garbage"), bot)
    assert bot.answers == ["This button is no longer valid."] and not gate.ingested


def test_callback_data_fits_telegram_limit():
    candidate, space = uuid4(), uuid4()
    data = telegram._pack("c", candidate, space)
    assert len(data.encode()) <= 64
    assert telegram._unpack(data) == ("c", candidate, space)


# --- Confirmed add: exactly one message into the shared pipeline -------------

def _candidate(**overrides):
    return {"id": uuid4(), "status": "pending", "chat_id": 42, "message_id": 7, "telegram_user_id": 99,
            "message_date": datetime(2026, 1, 1, tzinfo=timezone.utc), "live": True, "space_id": None,
            "encrypted_payload": encrypt_provider_credentials({"text": "remember this"}, key_b64=KEY), **overrides}


@pytest.fixture
def confirm(monkeypatch):
    monkeypatch.setattr(telegram, "decrypt_provider_credentials", lambda value: decrypt_provider_credentials(value, key_b64=KEY))
    state = SimpleNamespace(cursor=None, created=[], added=[], candidate=_candidate())
    monkeypatch.setattr(telegram.spaces, "get_space", lambda conn, space_id, user_id: SPACE)

    def create(conn, **kwargs):
        state.created.append(kwargs)
        return {"id": "item-1"}
    monkeypatch.setattr(telegram.items, "create_item_for_user", create)
    monkeypatch.setattr(telegram.spaces, "add_items", lambda conn, space_id, user_id, ids: state.added.append((space_id, ids)))

    @contextmanager
    def as_user(subject):
        state.cursor = Cursor([("FOR UPDATE", state.candidate)])
        yield Conn(state.cursor)
    monkeypatch.setattr(telegram, "_as_user", as_user)
    return state


def test_confirm_adds_only_that_message_to_the_chosen_space(confirm):
    assert telegram.add_candidate_to_space("user-1", confirm.candidate["id"], SPACE["id"]) == ("added", "Research")
    assert [c["extracted_text"] for c in confirm.created] == ["remember this"]
    assert confirm.created[0]["metadata"]["provider"] == "telegram"
    assert confirm.added == [(SPACE["id"], ["item-1"])]
    assert any("status='added'" in sql and "encrypted_payload=NULL" in sql for sql, _ in confirm.cursor.statements)


def test_single_link_is_saved_as_a_link(confirm):
    confirm.candidate = _candidate(encrypted_payload=encrypt_provider_credentials({"text": " https://example.com/a "}, key_b64=KEY))
    telegram.add_candidate_to_space("user-1", confirm.candidate["id"], SPACE["id"])
    assert confirm.created[0]["source_url"] == "https://example.com/a"


def test_already_saved_text_reuses_existing_item(confirm, monkeypatch):
    existing = uuid4()
    def conflict(conn, **kwargs): raise ConflictError("dup", details={"item_id": str(existing)})
    monkeypatch.setattr(telegram.items, "create_item_for_user", conflict)
    telegram.add_candidate_to_space("user-1", confirm.candidate["id"], SPACE["id"])
    assert confirm.added == [(SPACE["id"], [existing])]


def test_repeat_confirm_is_idempotent(confirm):
    confirm.candidate = _candidate(status="added", encrypted_payload=None, space_id=SPACE["id"])
    assert telegram.add_candidate_to_space("user-1", confirm.candidate["id"], SPACE["id"]) == ("added", "Research")
    assert not confirm.created and not confirm.added


@pytest.mark.parametrize("overrides", [{"live": False}, {"status": "dismissed", "encrypted_payload": None}])
def test_expired_or_dismissed_candidates_are_not_ingested(confirm, overrides):
    confirm.candidate = _candidate(**overrides)
    assert telegram.add_candidate_to_space("user-1", confirm.candidate["id"], SPACE["id"]) == ("unavailable", None)
    assert not confirm.created and not confirm.added


def test_unauthorized_space_is_rejected_server_side(confirm, monkeypatch):
    def forbidden(conn, space_id, user_id): raise ForbiddenError()
    monkeypatch.setattr(telegram.spaces, "get_space", forbidden)
    assert telegram.add_candidate_to_space("user-1", confirm.candidate["id"], uuid4()) == ("unavailable", None)
    assert not confirm.created and not confirm.added


def test_just_save_creates_the_item_without_a_space(confirm):
    assert telegram.add_candidate_to_space("user-1", confirm.candidate["id"], None) == ("added", None)
    assert [c["extracted_text"] for c in confirm.created] == ["remember this"]
    assert not confirm.added  # no Space, so no AI pipeline
    update = next(params for sql, params in confirm.cursor.statements if "status='added'" in sql)
    assert update[0] is None and update[1] == "item-1"


def test_just_save_button_reports_saved(confirm, monkeypatch):
    monkeypatch.setattr(telegram, "_record_update", lambda update_id: True)
    monkeypatch.setattr(telegram, "_subject", lambda telegram_user_id: "user-1")
    bot = Bot()
    telegram.handle_update(callback(telegram._pack("s", confirm.candidate["id"])), bot)
    assert bot.answers == [None] and bot.edits[0][0] == "Saving…"  # tap answered before the slow save
    assert bot.edits[-1][0] == telegram.SAVED_TEXT and not confirm.added


@pytest.fixture
def stored_files(monkeypatch):
    from app.api.routes import uploads
    files = []
    monkeypatch.setattr(uploads, "store_file", lambda user_id, name, data, **kw: files.append((name, data, kw)) or {"item_id": str(uuid4())})
    downloads = SimpleNamespace(download=lambda file_id, max_bytes: b"%PDF-1.4 " + file_id.encode())
    monkeypatch.setattr(telegram, "get_bot", lambda: downloads)
    return files


def test_file_is_downloaded_and_stored_only_on_confirm(confirm, stored_files):
    confirm.candidate = _candidate(encrypted_payload=encrypt_provider_credentials({"file": {"file_id": "d", "name": "notes.pdf"}}, key_b64=KEY))
    assert telegram.add_candidate_to_space("user-1", confirm.candidate["id"], SPACE["id"]) == ("added", "Research")
    name, data, kw = stored_files[0]
    assert name == "notes.pdf" and data == b"%PDF-1.4 d" and kw["extra_metadata"]["source_provider"] == "telegram"
    assert not confirm.created and len(confirm.added) == 1


def test_file_with_wrong_contents_is_refused_not_retried(confirm, monkeypatch, stored_files):
    from app.api.routes import uploads
    from app.core.errors import AppError
    def bad(*a, **k): raise AppError("nope", code="invalid_file", status_code=415)
    monkeypatch.setattr(uploads, "store_file", bad)
    confirm.candidate = _candidate(encrypted_payload=encrypt_provider_credentials({"file": {"file_id": "d", "name": "x.pdf"}}, key_b64=KEY))
    assert telegram.add_candidate_to_space("user-1", confirm.candidate["id"], None) == ("unsupported", None)
    assert any("SET status=%s" in sql and params[0] == "dismissed" for sql, params in confirm.cursor.statements)


def test_bot_download_never_exposes_the_token():
    def handler(request):
        if request.url.path.endswith("/getFile"):
            return httpx.Response(200, json={"ok": True, "result": {"file_path": "docs/a.pdf"}})
        raise httpx.ConnectError("boom", request=request)
    bot = TelegramBot("123:SECRET", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(TelegramAPIError) as exc:
        bot.download("d", max_bytes=10)
    assert "SECRET" not in str(exc.value) and exc.value.__cause__ is None


def test_pipeline_failure_is_not_reported_as_added(confirm, monkeypatch):
    def broken(*args): raise RuntimeError("queue down")
    monkeypatch.setattr(telegram.spaces, "add_items", broken)
    assert telegram.add_candidate_to_space("user-1", confirm.candidate["id"], SPACE["id"]) == ("failed", None)
    assert any("status='failed'" in sql for sql, _ in confirm.cursor.statements)


# --- Webhook, linking and secrets ------------------------------------------

def test_webhook_requires_secret_and_tolerates_bad_payloads(monkeypatch):
    handled = []
    monkeypatch.setattr(routes, "get_settings", lambda: SimpleNamespace(telegram_enabled=True, telegram_webhook_secret="s3cret"))
    monkeypatch.setattr(routes, "get_bot", lambda: Bot())
    monkeypatch.setattr(routes.telegram, "handle_update", lambda update, bot: handled.append(update))
    with TestClient(create_app()) as client:
        url = "/api/v1/webhooks/telegram"
        assert client.post(url, json={"update_id": 1}).status_code == 401
        assert client.post(url, json={"update_id": 1}, headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"}).status_code == 401
        assert not handled
        good = {"X-Telegram-Bot-Api-Secret-Token": "s3cret"}
        assert client.post(url, content=b"{not json", headers=good).status_code == 200
        assert not handled
        assert client.post(url, json={"update_id": 1}, headers=good).status_code == 200
    assert handled == [{"update_id": 1}]


def test_link_token_is_stored_only_as_a_digest(monkeypatch):
    monkeypatch.setattr(telegram, "get_settings", lambda: SimpleNamespace(telegram_enabled=True, telegram_bot_token="t", telegram_bot_username="@contexo_bot"))
    cursor = Cursor([])
    result = telegram.create_link(Conn(cursor), "user-1")
    token = result["link"].split("start=")[1]
    assert result["link"].startswith("https://t.me/contexo_bot?start=")
    insert = next(params for sql, params in cursor.statements if sql.startswith("INSERT"))
    assert token not in str(insert) and insert[0] == telegram._digest(token)


def test_disabled_flag_turns_everything_off(monkeypatch):
    off = SimpleNamespace(telegram_enabled=False, telegram_webhook_secret="s3cret", telegram_bot_token="t", telegram_bot_username="bot")
    monkeypatch.setattr(routes, "get_settings", lambda: off)
    monkeypatch.setattr(telegram, "get_settings", lambda: off)
    handled = []
    monkeypatch.setattr(routes.telegram, "handle_update", lambda update, bot: handled.append(update))
    with TestClient(create_app()) as client:
        response = client.post("/api/v1/webhooks/telegram", json={"update_id": 1}, headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
    assert response.status_code == 404 and not handled
    with pytest.raises(Exception) as exc:
        telegram.create_link(Conn(Cursor([])), "user-1")
    assert getattr(exc.value, "code", None) == "telegram_not_configured"
    monkeypatch.setattr(telegram.sys, "argv", ["telegram", "poll"])
    with pytest.raises(SystemExit, match="disabled"):
        telegram.main()


def test_expired_link_token_does_not_link(monkeypatch):
    @contextmanager
    def database():
        yield Conn(Cursor([]))  # consume_telegram_link_token returns nothing
    monkeypatch.setattr(telegram, "get_connection", database)
    bot = Bot()
    telegram._start(bot, 42, {"id": 99}, "used-token")
    assert bot.sent[0][1] == telegram.LINK_EXPIRED_TEXT


def test_bot_errors_never_contain_the_token():
    def fail(request): raise httpx.ConnectError("boom", request=request)
    bot = TelegramBot("123:SECRET", client=httpx.Client(transport=httpx.MockTransport(fail)))
    with pytest.raises(TelegramAPIError) as exc:
        bot.call("getMe")
    assert "SECRET" not in str(exc.value) and exc.value.__cause__ is None and exc.value.__suppress_context__
    assert "SECRET" not in repr(bot)


# --- Albums and Space paging ---------------------------------------------------

def _album_message(message_id):
    return {"update_id": message_id, "message": {"message_id": message_id, "date": 1_700_000_000, "media_group_id": "g1",
            "chat": {"id": 42, "type": "private"}, "from": {"id": 99}, "photo": [{"file_id": f"f{message_id}"}]}}


@pytest.mark.parametrize("count, prompted", [(3, True), (6, False)])
def test_album_gets_one_prompt_up_to_five_items(gate, monkeypatch, count, prompted):
    ids = [uuid4() for _ in range(count)]
    monkeypatch.setattr(telegram, "_store_candidate", lambda *a: gate.stored.append(a) or ids[len(gate.stored) - 1])
    monkeypatch.setattr(telegram, "ALBUM_WAIT_SECONDS", 0)
    monkeypatch.setattr(telegram, "_album_members", lambda conn, subject, cid, lock=False: [{"id": i} for i in ids])
    closed = []
    monkeypatch.setattr(telegram, "_close_candidates", lambda conn, subject, cids, status: closed.append((cids, status)))
    bot = Bot()
    for n in range(count):
        telegram.handle_update(_album_message(n + 1), bot)
    assert gate.stored[0][-1]["album"] == "g1" and not gate.ingested
    assert len(bot.sent) == 1  # only the first item prompts
    if prompted:
        assert "Received 3 items" in bot.sent[0][1] and bot.sent[0][2][0][0]["callback_data"] == telegram._pack("s", ids[0])
    else:
        assert bot.sent[0][1] == telegram.ALBUM_TOO_BIG_TEXT and closed == [(ids, "dismissed")]


def test_confirming_an_album_saves_every_item(confirm, monkeypatch):
    confirm.candidate = _candidate(encrypted_payload=encrypt_provider_credentials({"text": "a", "album": "g1"}, key_b64=KEY))
    members = [{**_candidate(), "payload": {"text": t}} for t in ("a", "b")]
    monkeypatch.setattr(telegram, "_album_members", lambda conn, subject, cid, lock=False: members)
    assert telegram.add_candidate_to_space("user-1", confirm.candidate["id"], SPACE["id"]) == ("added", "Research")
    assert [c["extracted_text"] for c in confirm.created] == ["a", "b"]
    assert confirm.added == [(SPACE["id"], ["item-1", "item-1"])]
    assert sum("status='added'" in sql for sql, _ in confirm.cursor.statements) == 2


def test_space_list_pages_with_more_and_previous():
    candidate = uuid4()
    rows = [{"id": uuid4(), "name": f"S{n}"} for n in range(10)]
    first = telegram._space_buttons(candidate, rows)
    assert [r[0]["text"] for r in first[:8]] == [f"S{n}" for n in range(8)]
    assert [b["text"] for b in first[8]] == ["More ›"] and telegram._unpack(first[8][0]["callback_data"]) == ("a1", candidate, None)
    second = telegram._space_buttons(candidate, rows, 1)
    assert [r[0]["text"] for r in second[:2]] == ["S8", "S9"] and [b["text"] for b in second[2]] == ["‹ Previous"]
    assert second[-1][0]["text"] == "Back"


# --- /addtospace: saved items into a Space without re-sending ----------------

RECENT = {"id": uuid4(), "title": "Trip photo.jpg", "content_type": "image", "source_url": None,
          "saved_at": datetime.now(timezone.utc), "chat_id": 42, "message_id": 31, "space_ids": []}


@pytest.fixture
def saved(gate, monkeypatch):
    added = []
    # Stamped per test: the item's age is shown to the user, and the module may have been imported minutes earlier.
    monkeypatch.setitem(RECENT, "saved_at", datetime.now(timezone.utc))
    # Only items the bot saved are listed; the fake knows just one.
    monkeypatch.setattr(telegram, "_telegram_items", lambda conn, subject, limit, offset=0, item_id=None:
                        [RECENT] if offset == 0 and item_id in (None, RECENT["id"]) else [])
    monkeypatch.setattr(telegram.spaces, "get_space", lambda conn, space_id, user_id: SPACE)
    monkeypatch.setattr(telegram.spaces, "add_items", lambda conn, space_id, user_id, ids: added.append((space_id, ids)))
    return added


def test_addtospace_lists_recents_then_spaces_then_confirms(saved):
    bot = Bot()
    telegram.handle_update(message("/addtospace"), bot)
    text, buttons = bot.sent[0][1], bot.sent[0][2]
    assert text == telegram.PICK_RECENT_TEXT and buttons[0][0]["text"] == "🖼 Trip photo.jpg · just now"
    telegram.handle_update(callback(buttons[0][0]["callback_data"]), bot)
    assert bot.replies[-1] == 31  # replies to the original photo so the user sees which one it is
    assert [r[0]["text"] for r in bot.sent[-1][2]] == ["Research", "Back", "Cancel"]
    telegram.handle_update(callback(telegram._pack("q", RECENT["id"], SPACE["id"])), bot)
    assert "Research" in bot.edits[0][0] and bot.edits[0][1][0][0]["text"] == "Confirm"
    assert not saved  # nothing added before Confirm
    telegram.handle_update(callback(telegram._pack("k", RECENT["id"], SPACE["id"])), bot)
    assert saved == [(SPACE["id"], [RECENT["id"]])] and bot.edits[-1][0].startswith("Added to “Research”")


def test_addtospace_never_offers_items_not_sent_through_telegram(saved):
    bot = Bot()
    telegram.handle_update(callback(telegram._pack("k", uuid4(), SPACE["id"])), bot)  # e.g. a web upload's id
    assert not saved and "isn’t available" in bot.edits[0][0]


def test_photos_are_named_by_caption_or_date():
    assert telegram._photo_name({"caption": "Beach / sunset\nmore", "date": 1_700_000_000}) == "Beach sunset.jpg"
    assert telegram._photo_name({"date": 1_700_000_000}) == "Telegram photo, 14 Nov 2023.jpg"


def test_recents_page_callback_has_no_ids():
    assert telegram._unpack("R1") == ("R1", None, None)


def test_item_already_in_a_space_is_ticked_and_cannot_be_added_again(saved, monkeypatch):
    monkeypatch.setitem(RECENT, "space_ids", [SPACE["id"]])
    assert telegram._item_label(RECENT) == "🖼 Trip photo.jpg · just now"  # ticks only appear in the Space list
    bot = Bot()
    telegram.handle_update(callback(telegram._pack("i", RECENT["id"])), bot)
    ticked = bot.sent[-1][2][0][0]
    assert ticked["text"] == "✓ Research (added)"
    telegram.handle_update(callback(ticked["callback_data"]), bot)
    assert bot.answers[-1] == "Already in this Space." and not saved


def test_cancel_closes_the_picker(gate):
    bot = Bot()
    telegram.handle_update(callback("X"), bot)
    assert bot.edits == [("Cancelled. Nothing was changed.", None)]


def test_messages_expire_after_one_hour():
    assert telegram.CANDIDATE_TTL.total_seconds() == 3600 and "1 hour" in telegram.RECEIVED_TEXT


def test_addtospace_menu_expires_after_one_hour(saved):
    bot = Bot()
    old = callback(telegram._pack("k", RECENT["id"], SPACE["id"]))
    old["callback_query"]["message"]["date"] = int(datetime.now(timezone.utc).timestamp()) - 3601
    telegram.handle_update(old, bot)
    assert bot.edits == [(telegram.MENU_EXPIRED_TEXT, None)] and not saved


def test_back_from_the_space_list_removes_the_reply(saved):
    bot = Bot()
    telegram.handle_update(callback(telegram._pack("i", RECENT["id"])), bot)
    back = bot.sent[-1][2][-2][0]
    assert back["text"] == "Back"
    telegram.handle_update(callback(back["callback_data"]), bot)
    assert ("deleteMessage", {"chat_id": 42, "message_id": 5}) in bot.calls and not bot.edits
