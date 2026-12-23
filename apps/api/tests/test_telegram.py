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

    def send_message(self, chat_id, text, *, buttons=None):
        self.sent.append((chat_id, text, buttons))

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
    assert "has not been added" in text
    assert buttons[0][0]["text"] == "Research" and buttons[-1][0]["text"] == "Dismiss"


@pytest.mark.parametrize("text", ["/start", "/help", "/privacy", "/unknown"])
def test_commands_do_not_ingest(gate, text):
    telegram.handle_update(message(text), Bot())
    assert not gate.stored and not gate.ingested


def test_group_messages_are_rejected(gate):
    bot = Bot()
    telegram.handle_update(message("hello group", chat_type="group"), bot)
    assert bot.calls == [("leaveChat", {"chat_id": 42})]
    assert not gate.stored and not gate.ingested


def test_attachments_are_not_stored_or_downloaded(gate):
    bot = Bot()
    telegram.handle_update(message(photo=[{"file_id": "x"}], caption="pic"), bot)
    assert bot.sent[0][1] == telegram.TEXT_ONLY_TEXT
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


@pytest.mark.parametrize("action", ["p", "b", "d"])
def test_picking_going_back_or_dismissing_does_not_ingest(gate, monkeypatch, action):
    monkeypatch.setattr(telegram.spaces, "get_space", lambda conn, space_id, user_id: SPACE)
    candidate = uuid4()
    data = telegram._pack(action, candidate, SPACE["id"] if action == "p" else None)
    bot = Bot()
    telegram.handle_update(callback(data), bot)
    assert not gate.ingested
    assert bot.edits, "the message should be updated"
    if action == "p":
        consent = bot.edits[0][0]  # shown before Confirm
        assert all(word in consent for word in ("extraction", "chunking", "embeddings", "this one message"))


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
