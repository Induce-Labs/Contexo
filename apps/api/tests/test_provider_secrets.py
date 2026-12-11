from __future__ import annotations

import base64
import json
from uuid import uuid4

import pytest

from app.core.errors import ForbiddenError
from app.core.provider_secrets import decrypt_provider_credentials, encrypt_provider_credentials
from app.services.connections import get_provider_credentials_for_user, store_provider_credentials_for_user


KEY = base64.urlsafe_b64encode(bytes(range(32))).decode("ascii")


def test_provider_credentials_are_authenticated_and_round_trip() -> None:
    credentials = {"access_token": "provider-access-value", "refresh_token": "provider-refresh-value"}
    encrypted = encrypt_provider_credentials(credentials, key_b64=KEY)

    assert "provider-access-value" not in encrypted
    assert "provider-refresh-value" not in encrypted
    assert decrypt_provider_credentials(encrypted, key_b64=KEY) == credentials


def test_provider_credentials_reject_tampering_and_wrong_key() -> None:
    encrypted = encrypt_provider_credentials({"access_token": "secret"}, key_b64=KEY)
    parts = encrypted.split(".")
    parts[-1] = ("A" if parts[-1][0] != "A" else "B") + parts[-1][1:]

    with pytest.raises(ValueError):
        decrypt_provider_credentials(".".join(parts), key_b64=KEY)
    with pytest.raises(ValueError):
        decrypt_provider_credentials(encrypted, key_b64=base64.urlsafe_b64encode(b"x" * 32).decode())


class _Cursor:
    def __init__(self, owner_id: str) -> None:
        self.owner_id = owner_id
        self.result = None
        self.secret_write_attempted = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, query: str, params=None):
        if "FROM connected_accounts" in query:
            self.result = {
                "id": params[0],
                "user_id": self.owner_id,
                "encrypted_payload": "test-envelope",
            }
        elif "INSERT INTO connected_account_secrets" in query:
            self.secret_write_attempted = True

    def fetchone(self):
        return self.result


class _Connection:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor

    def cursor(self):
        return self._cursor


def test_provider_credentials_cannot_be_written_to_another_users_connection(monkeypatch) -> None:
    connection_id = uuid4()
    cursor = _Cursor(owner_id="user-b")
    monkeypatch.setattr(
        "app.services.connections.encrypt_provider_credentials",
        lambda value: json.dumps(value),
    )

    with pytest.raises(ForbiddenError):
        store_provider_credentials_for_user(
            _Connection(cursor),
            connection_id=connection_id,
            user_id="user-a",
            credentials={"access_token": "secret"},
        )

    assert cursor.secret_write_attempted is False


def test_provider_credentials_cannot_be_read_from_another_users_connection(monkeypatch) -> None:
    connection_id = uuid4()
    cursor = _Cursor(owner_id="user-b")
    monkeypatch.setattr(
        "app.services.connections.decrypt_provider_credentials",
        lambda value: {"access_token": value},
    )

    with pytest.raises(ForbiddenError):
        get_provider_credentials_for_user(
            _Connection(cursor), connection_id=connection_id, user_id="user-a"
        )
