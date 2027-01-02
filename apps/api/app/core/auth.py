"""Neon Auth JWT verification for FastAPI.

Verifies EdDSA JWTs against NEON_AUTH_JWKS_URL / NEON_AUTH_BASE_URL origin.
Never trust client-supplied user IDs — derive identity from verified claims only.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, AsyncIterator
from urllib.parse import urlparse

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings
from app.core.db import get_connection, reset_auth_subject, set_auth_subject
from app.core.errors import AppError, ForbiddenError, UnauthorizedError
from app.core.logging import get_logger
from app.core.signing_keys import MAX_KEY_ID, SigningKeys, SigningKeysUnavailable

logger = get_logger(__name__)

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    """Identity derived from a verified Neon Auth JWT."""

    user_id: str
    email: str | None
    name: str | None
    claims: dict[str, Any]


class AuthMisconfiguredError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="auth_misconfigured", status_code=503)


@lru_cache
def _auth_origin() -> str:
    settings = get_settings()
    base = settings.neon_auth_base_url
    if not base:
        raise AuthMisconfiguredError("NEON_AUTH_BASE_URL is not configured")
    parsed = urlparse(base)
    if not parsed.scheme or not parsed.netloc:
        raise AuthMisconfiguredError("NEON_AUTH_BASE_URL is invalid")
    return f"{parsed.scheme}://{parsed.netloc}"


def _jwks_url() -> str:
    settings = get_settings()
    if settings.neon_auth_jwks_url:
        return settings.neon_auth_jwks_url
    base = settings.neon_auth_base_url
    if not base:
        raise AuthMisconfiguredError("NEON_AUTH_BASE_URL is not configured")
    return f"{base.rstrip('/')}/.well-known/jwks.json"


def _download_jwks() -> Any:
    try:
        # Local developer proxy settings can point at an unavailable proxy and
        # prevent JWT verification even when Neon is directly reachable.
        response = httpx.get(_jwks_url(), timeout=5.0, trust_env=False)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("jwks_fetch_failed", error_type=type(exc).__name__)
        raise SigningKeysUnavailable() from exc


_signing_keys = SigningKeys(_download_jwks)


def _public_key_for_token(token: str) -> Ed25519PublicKey:
    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    if header.get("alg") != "EdDSA" or not isinstance(kid, str) or not 0 < len(kid) <= MAX_KEY_ID:
        raise UnauthorizedError("Invalid or expired access token")
    try:
        key = _signing_keys.get(kid)
    except SigningKeysUnavailable as exc:
        raise AuthMisconfiguredError("Unable to fetch the sign-in signing keys") from exc
    if key is None:
        raise UnauthorizedError("No matching JWKS signing key for token")
    return key


# Neon Auth and the API host can disagree by a few seconds on wall clock.
# Without leeway, freshly issued JWTs fail with ImmatureSignatureError (iat in the future).
_JWT_CLOCK_SKEW_LEEWAY_SECONDS = 60


def verify_access_token(token: str) -> AuthenticatedUser:
    origin = _auth_origin()
    settings = get_settings()
    self_hosted = settings.self_hosted_auth
    # Both self-hosted sign-ins put their own address in "iss" rather than the bare origin.
    issuer = settings.neon_auth_base_url if self_hosted else settings.staging_prototype_issuer
    try:
        signing_key = _public_key_for_token(token)
        claims = jwt.decode(
            token,
            key=signing_key,
            algorithms=["EdDSA"],
            issuer=issuer or origin,
            audience=origin,
            leeway=_JWT_CLOCK_SKEW_LEEWAY_SECONDS,
            options={"require": ["iss", "aud", "exp", "sub"]} if issuer else None,
        )
    except UnauthorizedError:
        raise
    except AuthMisconfiguredError:
        raise
    except jwt.PyJWTError as exc:
        logger.warning("jwt_verification_failed", error_type=type(exc).__name__)
        raise UnauthorizedError("Invalid or expired access token") from exc

    user_id = claims.get("sub") or claims.get("id")
    if not user_id:
        raise UnauthorizedError("Token is missing subject")

    return AuthenticatedUser(
        user_id=str(user_id),
        email=claims.get("email"),
        name=claims.get("name"),
        claims=claims,
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> AsyncIterator[AuthenticatedUser]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Authentication required")
    # Off the event loop: a signing-key download must not hold up every other request.
    user = await run_in_threadpool(verify_access_token, credentials.credentials)
    settings = get_settings()
    if settings.is_staging and not settings.permits_staging_subject(user.user_id) and not settings.hosted_new_accounts:
        raise ForbiddenError()
    token = set_auth_subject(user.user_id)
    try:
        if settings.is_staging and not settings.permits_staging_subject(user.user_id):
            with get_connection():
                pass
        yield user
    finally:
        reset_auth_subject(token)
