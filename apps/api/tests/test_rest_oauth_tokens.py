"""REST accepts an app's OAuth token only for the REST audience and an allowed app."""

from __future__ import annotations

import base64
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.core import auth
from app.core.config import get_settings
from app.core.errors import UnauthorizedError

ISSUER = "https://id.test/api/auth-prototype"
REST = "https://api.test/api/v1"
KEY = Ed25519PrivateKey.generate()


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    for name, value in {"NEON_AUTH_BASE_URL": ISSUER, "REST_OAUTH_AUDIENCE": REST,
                        "REST_OAUTH_CLIENT_IDS": "colift"}.items():
        monkeypatch.setenv(name, value)
    public = KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    jwk = {"kid": "k1", "kty": "OKP", "crv": "Ed25519", "x": base64.urlsafe_b64encode(public).decode().rstrip("=")}
    monkeypatch.setattr(auth, "_fetch_jwks", lambda: {"keys": [jwk]})
    get_settings.cache_clear()
    auth._auth_origin.cache_clear()
    yield
    get_settings.cache_clear()
    auth._auth_origin.cache_clear()


def token(**changes) -> str:
    claims = {"iss": ISSUER, "sub": "user-1", "azp": "colift", "aud": [REST, f"{ISSUER}/oauth2/userinfo"],
              "exp": int(time.time()) + 300, **changes}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, KEY, algorithm="EdDSA", headers={"kid": "k1"})


def test_allowed_app_is_the_signed_in_user():
    assert auth.verify_access_token(token()).user_id == "user-1"


@pytest.mark.parametrize("changes", [
    {"azp": "https://claude.ai/oauth/mcp-oauth-client-metadata"},
    {"azp": None},
    {"iss": "https://elsewhere.test"},
    {"exp": int(time.time()) - 3600},
    {"aud": "https://api.test/knowledge/mcp"},
])
def test_other_tokens_are_refused(changes):
    with pytest.raises(UnauthorizedError):
        auth.verify_access_token(token(**changes))


def test_off_unless_configured(monkeypatch):
    monkeypatch.delenv("REST_OAUTH_AUDIENCE")
    get_settings.cache_clear()
    with pytest.raises(UnauthorizedError):
        auth.verify_access_token(token())


def test_web_session_token_still_works():
    web = token(iss="https://id.test", aud="https://id.test", azp=None)
    assert auth.verify_access_token(web).user_id == "user-1"
