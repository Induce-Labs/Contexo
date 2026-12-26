"""The hosted staging sign-in works, and only there."""

from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core import auth
from app.core.config import Settings
from app.core.errors import UnauthorizedError

STAGING = "https://contexo-staging.vercel.app/api/auth-prototype"
LIVE = "https://contexo-seven.vercel.app/api/auth-prototype"
ACCOUNT = "stg_ba_0f8fad5b-d9cb-469f-a165-70867728950e"


def settings(base=STAGING, environment="staging"):
    return Settings(_env_file=None, ENVIRONMENT=environment, NEON_AUTH_BASE_URL=base,
                    STAGING_TEST_SUBJECTS="listed")


def verify(monkeypatch, configured, issuer):
    key = Ed25519PrivateKey.generate()
    origin = configured.neon_auth_base_url.split("/api/")[0]
    monkeypatch.setattr(auth, "get_settings", lambda: configured)
    monkeypatch.setattr(auth, "_auth_origin", lambda: origin)
    monkeypatch.setattr(auth, "_public_key_for_token", lambda token: key.public_key())
    token = jwt.encode({"iss": issuer, "aud": origin, "sub": ACCOUNT, "exp": 4102444800}, key, algorithm="EdDSA")
    return auth.verify_access_token(token)


def test_staging_accepts_its_own_sign_in(monkeypatch):
    assert verify(monkeypatch, settings(), STAGING).user_id == ACCOUNT
    assert settings().permits_staging_subject(ACCOUNT) and settings().permits_staging_subject("listed")


def test_live_is_unchanged(monkeypatch):
    live = settings(LIVE)
    assert live.staging_prototype_issuer is None
    assert not live.permits_staging_subject(ACCOUNT) and live.permits_staging_subject("listed")
    assert verify(monkeypatch, live, LIVE).user_id == ACCOUNT
    with pytest.raises(UnauthorizedError):
        verify(monkeypatch, live, STAGING)


@pytest.mark.parametrize("configured", [settings(environment="development"),
                                        settings("https://other.example/api/auth-prototype")])
def test_the_rules_apply_nowhere_else(configured):
    assert configured.staging_prototype_issuer is None
    assert not configured.permits_staging_subject(ACCOUNT)


@pytest.mark.parametrize("subject", ["stg_ba_x", ACCOUNT + "0", "ba_" + ACCOUNT, "someone"])
def test_only_well_formed_test_accounts_are_allowed(subject):
    assert not settings().permits_staging_subject(subject)
