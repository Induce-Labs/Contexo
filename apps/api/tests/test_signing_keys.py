"""Invalid tokens cannot cause key downloads at will, and key rotation still works."""
import base64
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import auth
from app.core.errors import UnauthorizedError
from app.core.signing_keys import FRESH_SECONDS, RETRY_SECONDS, STALE_SECONDS, SigningKeys, SigningKeysUnavailable

ISSUER = "https://auth.example.test"


def jwk(kid, private):
    raw = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return {"kid": kid, "kty": "OKP", "crv": "Ed25519", "x": base64.urlsafe_b64encode(raw).decode().rstrip("=")}


class Service:
    """The sign-in service: counts downloads, can rotate, fail or be slow."""

    def __init__(self):
        self.now, self.downloads, self.fail, self.delay = 0.0, 0, False, 0.0
        self.private = {"one": Ed25519PrivateKey.generate()}
        self.keys = SigningKeys(self.download, clock=lambda: self.now)

    def download(self):
        self.downloads += 1
        time.sleep(self.delay)
        if self.fail:
            raise SigningKeysUnavailable()
        return {"keys": [jwk(kid, private) for kid, private in self.private.items()]}


@pytest.fixture
def service():
    return Service()


def test_known_keys_are_downloaded_once_per_period(service):
    for _ in range(50):
        assert service.keys.get("one")
    assert service.downloads == 1
    service.now = FRESH_SECONDS
    assert service.keys.get("one") and service.downloads == 2


def test_unknown_key_ids_share_one_download_per_retry_period(service):
    service.keys.get("one")
    service.now = 60
    for number in range(500):
        assert service.keys.get(f"made-up-{number}") is None
    assert service.downloads == 2
    service.now += RETRY_SECONDS
    assert service.keys.get("another") is None
    assert service.downloads == 3


def test_a_rotated_key_works_at_once_and_soon_even_during_an_attack(service):
    service.keys.get("one")
    service.now = 60
    service.private = {"two": Ed25519PrivateKey.generate()}
    assert service.keys.get("two") and service.downloads == 2
    assert service.keys.get("one") is None  # withdrawn

    service.now = 120
    service.keys.get("made-up")
    service.private["three"] = Ed25519PrivateKey.generate()
    assert service.keys.get("three") is None
    service.now += RETRY_SECONDS
    assert service.keys.get("three")


def test_simultaneous_requests_share_one_download(service):
    service.delay = 0.2
    start = threading.Barrier(20)

    def ask(number):
        start.wait()
        return service.keys.get("one" if number % 2 else "made-up")

    with ThreadPoolExecutor(20) as pool:
        answers = list(pool.map(ask, range(20)))
    assert service.downloads == 1
    assert [answer is not None for answer in answers] == [bool(number % 2) for number in range(20)]


def test_requests_with_an_older_known_key_do_not_wait_for_a_slow_download(service):
    service.keys.get("one")
    service.now, service.delay = FRESH_SECONDS, 1.0
    slow = threading.Thread(target=service.keys.get, args=("one",))
    slow.start()
    while service.downloads < 2:
        time.sleep(0.005)
    began = time.perf_counter()
    assert service.keys.get("one")
    assert time.perf_counter() - began < 0.5
    slow.join()


def test_an_outage_keeps_known_keys_for_a_while_and_is_not_hammered(service):
    service.keys.get("one")
    service.fail, service.now = True, FRESH_SECONDS
    for _ in range(50):
        assert service.keys.get("one")
        with pytest.raises(SigningKeysUnavailable):
            service.keys.get("new")
    assert service.downloads == 2
    service.now = STALE_SECONDS
    with pytest.raises(SigningKeysUnavailable):
        service.keys.get("one")
    service.fail = False
    service.now += RETRY_SECONDS
    assert service.keys.get("one")


def test_an_outage_at_startup_recovers(service):
    service.fail = True
    for _ in range(20):
        with pytest.raises(SigningKeysUnavailable):
            service.keys.get("one")
    assert service.downloads == 1
    service.fail, service.now = False, RETRY_SECONDS
    assert service.keys.get("one")


@pytest.mark.parametrize("payload", [None, [], {}, {"keys": []}, {"keys": "x"}, {"keys": 5}, {"keys": None}, {"keys": [None, {"kid": "one"}]}])
def test_a_useless_answer_does_not_replace_good_keys(service, payload):
    service.keys.get("one")
    service.now = FRESH_SECONDS
    service.keys._download = lambda: payload
    assert service.keys.get("one")


def test_one_damaged_key_does_not_hide_the_others(service):
    good = jwk("one", service.private["one"])
    keys = SigningKeys(lambda: {"keys": [{**good, "kid": "bad", "x": "AAAA"}, {**good, "kid": "rsa", "kty": "RSA"}, good]})
    assert keys.get("one") and keys.get("bad") is None and keys.get("rsa") is None


# ---- through the API's own sign-in check ----

@pytest.fixture
def api(monkeypatch, service):
    requests = []

    def respond(url, **_):
        requests.append(url)
        if service.fail:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=service.download(), request=httpx.Request("GET", url))

    monkeypatch.setattr(auth.httpx, "get", respond)
    monkeypatch.setattr(auth, "_signing_keys", SigningKeys(auth._download_jwks))
    monkeypatch.setattr(auth, "_auth_origin", lambda: ISSUER)
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(
        neon_auth_jwks_url=f"{ISSUER}/jwks", neon_auth_base_url=ISSUER, self_hosted_auth=False,
        staging_prototype_issuer=None, is_staging=False))
    return requests


def token(private, kid="one", **changes):
    claims = {"iss": ISSUER, "aud": ISSUER, "sub": "someone", "exp": int(time.time()) + 300, **changes}
    return jwt.encode(claims, private, algorithm="EdDSA", headers={"kid": kid})


def test_malformed_tokens_never_cause_a_download(api):
    part = lambda value: base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
    for header in ({"alg": "none", "kid": "x"}, {"alg": "HS256", "kid": "x"}, {"alg": "EdDSA"}, {"alg": "EdDSA", "kid": ""},
                   {"alg": "EdDSA", "kid": 5}, {"alg": "EdDSA", "kid": "k" * 5000}, []):
        with pytest.raises(UnauthorizedError):
            auth.verify_access_token(f"{part(header)}.{part({})}.AAAA")
    for text in ("", "x", "a.b.c", "é.é.é"):
        with pytest.raises(UnauthorizedError):
            auth.verify_access_token(text)
    assert api == []


def test_forged_tokens_are_refused_with_two_downloads_at_most(api, service):
    assert auth.verify_access_token(token(service.private["one"])).user_id == "someone"
    stranger = Ed25519PrivateKey.generate()
    for number in range(100):
        for kid in ("one", f"made-up-{number}"):
            with pytest.raises(UnauthorizedError):
                auth.verify_access_token(token(stranger, kid))
    assert len(api) <= 2
    assert auth.verify_access_token(token(service.private["one"])).user_id == "someone"


def test_the_server_answers_other_requests_during_a_slow_download(api, service):
    app = FastAPI()

    @app.get("/me")
    async def me(user=Depends(auth.get_current_user)):
        return user.user_id

    @app.get("/health")
    async def health():
        return "ok"

    service.delay = 1.5
    with TestClient(app) as client, ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(client.get, "/me", headers={"Authorization": f"Bearer {token(service.private['one'])}"})
        while not api:
            time.sleep(0.005)
        began = time.perf_counter()
        assert client.get("/health").status_code == 200
        assert time.perf_counter() - began < 1
        assert waiting.result().json() == "someone"


def test_an_unexpected_download_error_is_not_later_reported_as_an_unknown_key(service):
    def broken():
        raise RuntimeError("unexpected")

    service.keys._download = broken
    with pytest.raises(RuntimeError):
        service.keys.get("one")
    # Still within the retry period: this is an outage, not a bad token.
    with pytest.raises(SigningKeysUnavailable):
        service.keys.get("one")
