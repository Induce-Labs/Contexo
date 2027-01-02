"""Neon Auth JWT verification for FastAPI.

Verifies EdDSA JWTs against NEON_AUTH_JWKS_URL / NEON_AUTH_BASE_URL origin.
Never trust client-supplied user IDs — derive identity from verified claims only.
"""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, AsyncIterator
from urllib.parse import urlparse

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings
from app.core.db import get_connection, reset_auth_subject, set_auth_subject
from app.core.errors import AppError, ForbiddenError, UnauthorizedError
from app.core.logging import get_logger

logger = get_logger(__name__)

_bearer = HTTPBearer(auto_error=False)
_JWKS_CACHE_TTL_SECONDS = 3600

_jwks_cache: dict[str, Any] | None = None
_jwks_cache_at: float = 0.0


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


def _fetch_jwks() -> dict[str, Any]:
    global _jwks_cache, _jwks_cache_at
    now = time.time()
    if _jwks_cache is not None and (now - _jwks_cache_at) < _JWKS_CACHE_TTL_SECONDS:
        return _jwks_cache

    url = _jwks_url()
    try:
        # Local developer proxy settings can point at an unavailable proxy and
        # prevent JWT verification even when Neon is directly reachable.
        response = httpx.get(url, timeout=10.0, trust_env=False)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("jwks_fetch_failed", error_type=type(exc).__name__)
        raise AuthMisconfiguredError("Unable to fetch Neon Auth JWKS") from exc

    payload = response.json()
    if not isinstance(payload, dict) or "keys" not in payload:
        raise AuthMisconfiguredError("Neon Auth JWKS response is invalid")

    _jwks_cache = payload
    _jwks_cache_at = now
    return payload


def _public_key_for_token(token: str) -> Ed25519PublicKey:
    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    if not kid:
        raise UnauthorizedError("Token header is missing kid")

    jwks = _fetch_jwks()
    for key in jwks.get("keys", []):
        if key.get("kid") != kid:
            continue
        if key.get("kty") != "OKP" or key.get("crv") != "Ed25519":
            continue
        x = key.get("x")
        if not isinstance(x, str):
            continue
        public_key_bytes = base64.urlsafe_b64decode(x + "==")
        return Ed25519PublicKey.from_public_bytes(public_key_bytes)

    # Key rotation: refresh once
    global _jwks_cache_at
    _jwks_cache_at = 0
    jwks = _fetch_jwks()
    for key in jwks.get("keys", []):
        if key.get("kid") == kid and key.get("kty") == "OKP":
            x = key.get("x")
            if isinstance(x, str):
                public_key_bytes = base64.urlsafe_b64decode(x + "==")
                return Ed25519PublicKey.from_public_bytes(public_key_bytes)

    raise UnauthorizedError("No matching JWKS signing key for token")


# Neon Auth and the API host can disagree by a few seconds on wall clock.
# Without leeway, freshly issued JWTs fail with ImmatureSignatureError (iat in the future).
_JWT_CLOCK_SKEW_LEEWAY_SECONDS = 60


# All an app's token can reach, as method and route below the API prefix. Anything else is refused,
# including routes added later: add one here only when the app needs it.
APP_ROUTES = frozenset({
    ("GET", "/me"),
    ("GET", "/items"), ("POST", "/items"),
    ("GET", "/items/{item_id}"), ("DELETE", "/items/{item_id}"),
    ("GET", "/spaces"), ("POST", "/spaces"),
    ("DELETE", "/spaces/{space_id}"),
    ("GET", "/spaces/{space_id}/items"), ("POST", "/spaces/{space_id}/items"),
    ("DELETE", "/spaces/{space_id}/items/{item_id}"),
    ("POST", "/retrieval/search"),
    ("GET", "/mcp-oauth-grants"), ("POST", "/mcp-oauth-grants"), ("POST", "/mcp-oauth-grants/revoke"),
})


def _rest_oauth_claims(token: str) -> dict[str, Any] | None:
    """Claims of an app's OAuth token for this API, or None when the token is another kind.

    The issuer also signs tokens for AI apps, so the app named in the token must be allowed too.
    """
    settings = get_settings()
    resource = settings.rest_oauth_audience
    if not resource:
        return None
    try:
        audience = jwt.decode(token, options={"verify_signature": False}).get("aud")
    except jwt.PyJWTError:
        return None
    if resource not in (audience if isinstance(audience, list) else [audience]):
        return None
    try:
        claims = jwt.decode(
            token,
            key=_public_key_for_token(token),
            algorithms=["EdDSA"],
            issuer=settings.neon_auth_base_url,
            audience=resource,
            leeway=_JWT_CLOCK_SKEW_LEEWAY_SECONDS,
            options={"require": ["iss", "aud", "exp", "sub"]},
        )
    except jwt.PyJWTError as exc:
        logger.warning("jwt_verification_failed", error_type=type(exc).__name__)
        raise UnauthorizedError("Invalid or expired access token") from exc
    allowed = {item.strip() for item in settings.rest_oauth_client_ids.split(",") if item.strip()}
    if (claims.get("azp") or claims.get("client_id")) not in allowed:
        raise UnauthorizedError("This app is not allowed to use the API")
    return claims


def _user_from_claims(claims: dict[str, Any]) -> AuthenticatedUser:
    user_id = claims.get("sub") or claims.get("id")
    if not user_id:
        raise UnauthorizedError("Token is missing subject")

    return AuthenticatedUser(
        user_id=str(user_id),
        email=claims.get("email"),
        name=claims.get("name"),
        claims=claims,
    )


def verify_access_token(token: str, route: tuple[str, str] | None = None) -> AuthenticatedUser:
    """Verify a token. An app's token is accepted only when the caller names an approved route."""
    app_claims = _rest_oauth_claims(token)
    if app_claims is not None:
        if route not in APP_ROUTES:
            raise ForbiddenError("This app is not allowed to use this part of the API")
        return _user_from_claims(app_claims)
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

    return _user_from_claims(claims)


def _route_of(request: Request) -> tuple[str, str]:
    """The matched route's method and pattern, not the address the caller typed."""
    pattern = getattr(request.scope.get("route"), "path", "")
    return request.method, pattern.removeprefix(get_settings().api_prefix)


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> AsyncIterator[AuthenticatedUser]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Authentication required")
    user = verify_access_token(credentials.credentials, _route_of(request))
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
