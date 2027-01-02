"""REST accepts an app's OAuth token only for the REST audience and an allowed app."""

from __future__ import annotations

import base64
import re
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from app.api.routes import mcp_oauth_grants
from app.core import auth
from app.core.config import get_settings
from app.core.errors import ForbiddenError, UnauthorizedError
from app.main import create_app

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
    assert auth.verify_access_token(token(), ("GET", "/items")).user_id == "user-1"


@pytest.mark.parametrize("changes", [
    {"azp": "https://claude.ai/oauth/mcp-oauth-client-metadata"},
    {"azp": None},
    {"iss": "https://elsewhere.test"},
    {"exp": int(time.time()) - 3600},
    {"aud": "https://api.test/knowledge/mcp"},
])
def test_other_tokens_are_refused(changes):
    with pytest.raises(UnauthorizedError):
        auth.verify_access_token(token(**changes), ("GET", "/items"))


def test_off_unless_configured(monkeypatch):
    monkeypatch.delenv("REST_OAUTH_AUDIENCE")
    get_settings.cache_clear()
    with pytest.raises(UnauthorizedError):
        auth.verify_access_token(token())


def test_web_session_token_still_works():
    web = token(iss="https://id.test", aud="https://id.test", azp=None)
    assert auth.verify_access_token(web).user_id == "user-1"


def test_app_token_is_refused_when_no_route_is_named():
    with pytest.raises(ForbiddenError):
        auth.verify_access_token(token())


def _signed_in_routes():
    """Every method and path in the API that asks for a signed-in user."""
    client = TestClient(create_app())
    prefix = get_settings().api_prefix
    for path, operations in client.app.openapi()["paths"].items():
        for method, operation in operations.items():
            if path.startswith(prefix) and operation.get("security"):
                yield method.upper(), path.removeprefix(prefix)


def test_app_token_reaches_only_the_approved_routes(monkeypatch):
    """Each route is called over HTTP, so the check sees the path the router really matched."""
    class Stop(Exception):
        pass

    def reached(*_args):
        raise Stop

    # The subject is set straight after the token check, before any handler or database.
    monkeypatch.setattr(auth, "set_auth_subject", reached)
    routes = set(_signed_in_routes())
    assert auth.APP_ROUTES <= routes, auth.APP_ROUTES - routes
    assert len(routes - auth.APP_ROUTES) > 30
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        refused = 0
        for method, path in sorted(routes):
            address = get_settings().api_prefix + re.sub(r"\{[^}]+\}", "11111111-1111-1111-1111-111111111111", path)
            response = client.request(method, address, headers={"authorization": f"Bearer {token()}"})
            if (method, path) in auth.APP_ROUTES:
                assert response.status_code == 500, (method, path, response.status_code)
            else:
                # 404: a switched-off feature answers before sign-in is checked. Neither reaches the user.
                assert response.status_code in (403, 404), (method, path, response.status_code)
                refused += response.status_code == 403
        assert refused > 30


def test_one_apps_grant_can_be_asked_for_by_name(monkeypatch):
    seen = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def execute(self, query, params):
            seen.append((query, params))
            return self

        def fetchall(self):
            return []

    monkeypatch.setenv("MCP_OAUTH_ENABLED", "true")
    get_settings.cache_clear()
    monkeypatch.setattr(mcp_oauth_grants, "get_connection", Connection)
    app = create_app()
    app.dependency_overrides[auth.get_current_user] = lambda: auth.AuthenticatedUser("user-1", None, None, {})
    response = TestClient(app).get(f"{get_settings().api_prefix}/mcp-oauth-grants", params={"client_id": "one"})
    assert response.status_code == 200 and response.json() == {"items": []}
    query, params = seen[0]
    assert "client_id=%(client_id)s" in query and params == {"client_id": "one"}
