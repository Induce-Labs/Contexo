"""Public keys that sign Contexo access tokens, downloaded from the sign-in service.

A token's key ID is unverified text, so it must not be able to cause a download each time. However many tokens
arrive, there is at most one download per RETRY_SECONDS, and requests that need one wait for the same download.
"""
from __future__ import annotations

import base64
import threading
import time
from typing import Any, Callable

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# Keys are downloaded again after this long, which is also how long a withdrawn key can still be accepted.
FRESH_SECONDS = 3600
# If the sign-in service cannot be reached, known keys keep working for this long.
STALE_SECONDS = 6 * 3600
# Shortest time between downloads. A new key is picked up within this time.
RETRY_SECONDS = 10
MAX_KEY_ID = 256


class SigningKeysUnavailable(Exception):
    """The keys could not be downloaded, so the token cannot be judged either way."""


def _parse(payload: Any) -> dict[str, Ed25519PublicKey]:
    keys = {}
    published = payload.get("keys") if isinstance(payload, dict) else None
    for key in published if isinstance(published, list) else []:
        try:
            if key["kty"] == "OKP" and key["crv"] == "Ed25519" and isinstance(key["kid"], str):
                raw = base64.urlsafe_b64decode(key["x"] + "==")
                keys[key["kid"]] = Ed25519PublicKey.from_public_bytes(raw)
        except (KeyError, TypeError, ValueError):
            continue  # One unusable key must not hide the others.
    if not keys:
        raise SigningKeysUnavailable("No usable signing key was published")
    return keys


class SigningKeys:
    def __init__(self, download: Callable[[], Any], clock: Callable[[], float] = time.monotonic) -> None:
        """`download` returns the decoded key set and raises SigningKeysUnavailable when it cannot."""
        self._download = download
        self._clock = clock
        self._lock = threading.Lock()
        self._keys: dict[str, Ed25519PublicKey] = {}
        self._loaded_at: float | None = None
        self._tried_at: float | None = None
        self._last_try_failed = False

    def _known(self, kid: str, max_age: float) -> Ed25519PublicKey | None:
        if self._loaded_at is None or self._clock() - self._loaded_at >= max_age:
            return None
        return self._keys.get(kid)

    def get(self, kid: str) -> Ed25519PublicKey | None:
        """The key, or None when the sign-in service does not publish it."""
        if key := self._known(kid, FRESH_SECONDS):
            return key
        usable = self._known(kid, STALE_SECONDS)
        # Someone else is already downloading: use the older key rather than wait.
        if not self._lock.acquire(blocking=usable is None):
            return usable
        try:
            if key := self._known(kid, FRESH_SECONDS):
                return key
            if self._tried_at is None or self._clock() - self._tried_at >= RETRY_SECONDS:
                # Stays set if the download fails in any way, including one nobody expected.
                self._last_try_failed = True
                try:
                    self._keys = _parse(self._download())
                    self._loaded_at = self._clock()
                    self._last_try_failed = False
                except SigningKeysUnavailable:
                    pass
                finally:
                    self._tried_at = self._clock()
            if key := self._known(kid, STALE_SECONDS):
                return key
            if self._last_try_failed:
                raise SigningKeysUnavailable("The signing keys could not be downloaded")
            return None
        finally:
            self._lock.release()
