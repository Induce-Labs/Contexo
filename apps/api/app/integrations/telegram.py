"""Minimal Telegram Bot API client. The bot token is part of every request URL,
so errors are re-raised without the underlying httpx exception (which holds the URL)."""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import get_settings


class TelegramAPIError(Exception):
    def __init__(self, method: str, description: str | None = None) -> None:
        super().__init__(f"Telegram {method} failed" + (f": {description}" if description else ""))
        self.method = method


class TelegramBot:
    def __init__(self, token: str, *, client: httpx.Client | None = None) -> None:
        self._base = f"https://api.telegram.org/bot{token}/"
        self._file_base = f"https://api.telegram.org/file/bot{token}/"
        self._client = client or httpx.Client(timeout=15)

    def __repr__(self) -> str:
        return "TelegramBot(<redacted>)"

    def call(self, method: str, *, http_timeout: float = 15, **params: Any) -> Any:
        payload = {key: value for key, value in params.items() if value is not None}
        try:
            response = self._client.post(self._base + method, json=payload, timeout=http_timeout)
            data = response.json()
        except (httpx.HTTPError, ValueError):
            raise TelegramAPIError(method) from None
        if not isinstance(data, dict) or not data.get("ok"):
            description = data.get("description") if isinstance(data, dict) else None
            raise TelegramAPIError(method, description if isinstance(description, str) else None)
        return data.get("result")

    def download(self, file_id: str, *, max_bytes: int) -> bytes:
        info = self.call("getFile", file_id=file_id)
        path = info.get("file_path") if isinstance(info, dict) else None
        if not isinstance(path, str):
            raise TelegramAPIError("getFile")
        try:
            response = self._client.get(self._file_base + path, timeout=60)
            response.raise_for_status()
        except httpx.HTTPError:
            raise TelegramAPIError("downloadFile") from None
        if len(response.content) > max_bytes:
            raise TelegramAPIError("downloadFile", "file too large")
        return response.content

    def send_message(self, chat_id: int, text: str, *, buttons: list[list[dict]] | None = None,
                     reply_to: int | None = None) -> Any:
        markup = {"inline_keyboard": buttons} if buttons else None
        reply = {"message_id": reply_to, "allow_sending_without_reply": True} if reply_to else None
        return self.call("sendMessage", chat_id=chat_id, text=text, reply_markup=markup, reply_parameters=reply,
                         link_preview_options={"is_disabled": True})

    def edit_message(self, chat_id: int, message_id: int, text: str, *, buttons: list[list[dict]] | None = None) -> Any:
        return self.call("editMessageText", chat_id=chat_id, message_id=message_id, text=text,
                         reply_markup={"inline_keyboard": buttons or []}, link_preview_options={"is_disabled": True})

    def answer_callback(self, callback_id: str, text: str | None = None) -> Any:
        return self.call("answerCallbackQuery", callback_query_id=callback_id, text=text)


def get_bot() -> TelegramBot | None:
    token = get_settings().telegram_bot_token
    return TelegramBot(token) if token else None
