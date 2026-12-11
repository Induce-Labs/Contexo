"""Authenticated encryption for provider OAuth credentials at rest."""

from __future__ import annotations

import base64
import json
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

_VERSION = "v1"
_AAD = b"contexo:provider-credentials:v1"


def _encryption_key(key_b64: str | None = None) -> bytes:
    configured = key_b64 or get_settings().provider_token_encryption_key
    if not configured:
        raise RuntimeError("PROVIDER_TOKEN_ENCRYPTION_KEY is required to access provider credentials")
    try:
        key = base64.urlsafe_b64decode(configured.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("PROVIDER_TOKEN_ENCRYPTION_KEY must be URL-safe base64") from exc
    if len(key) != 32:
        raise RuntimeError("PROVIDER_TOKEN_ENCRYPTION_KEY must decode to exactly 32 bytes")
    return key


def encrypt_provider_credentials(
    credentials: dict[str, Any], *, key_b64: str | None = None
) -> str:
    """Encrypt a credential object with AES-256-GCM and a fresh nonce."""
    key = _encryption_key(key_b64)
    plaintext = json.dumps(credentials, separators=(",", ":"), sort_keys=True).encode("utf-8")
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, _AAD)
    encode = lambda value: base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")
    return f"{_VERSION}.{encode(nonce)}.{encode(ciphertext)}"


def decrypt_provider_credentials(
    encrypted: str, *, key_b64: str | None = None
) -> dict[str, Any]:
    """Decrypt a stored credential envelope; never return partial data."""
    parts = encrypted.split(".")
    if len(parts) != 3 or parts[0] != _VERSION:
        raise ValueError("Unsupported provider credential envelope")
    decode = lambda value: base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    try:
        nonce, ciphertext = decode(parts[1]), decode(parts[2])
        plaintext = AESGCM(_encryption_key(key_b64)).decrypt(nonce, ciphertext, _AAD)
        value = json.loads(plaintext)
    except (ValueError, InvalidTag, json.JSONDecodeError) as exc:
        raise ValueError("Provider credentials could not be decrypted") from exc
    if not isinstance(value, dict):
        raise ValueError("Provider credential payload must be an object")
    return value
