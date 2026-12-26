"""OpenRouter stays available to indexing, search and MCP while Brain extraction stays off.

The fake provider sits at the network layer, below every client in the application, so a call made from any
code path is counted and nothing leaves this computer. COMMITS synthetic rows, like test_item_deletion_workers.py.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from fastmcp.server.auth import AccessToken

import brain_controls
from app import mcp_server
from app.core import config
from app.services import brain_worker, content_derivation, derivation_worker, mcp_tokens
from app.services.embeddings import EmbeddingConfig
from test_brain_consent import claim, job_of, one, spend
from test_item_deletion_workers import User, client, env, extracted, isolated, user  # noqa: F401

pytestmark = pytest.mark.skipif(
    not (os.environ.get("CONTEXO_VERIFY_DATABASE") and os.environ.get("CONTEXO_VERIFY_COMMITS") == "1"),
    reason="needs a throwaway database: CONTEXO_VERIFY_DATABASE and CONTEXO_VERIFY_COMMITS=1")

KEY = "configured-test-key"
# A word the source never uses, which the fake model places next to "railway".
SYNONYM = {"locomotive": "railway"}


def vector(text):
    """Texts sharing words get similar vectors."""
    values = [0.0] * 1536
    for word in re.findall(r"[a-z]+", text.lower()):
        word = SYNONYM.get(word, word)
        weight = 20.0 if word == "railway" else 0.1
        values[int(hashlib.sha256(word.encode()).hexdigest(), 16) % 1536] += weight
    return values


class OpenRouter:
    def __init__(self):
        self.calls, self.down = [], False

    def paths(self):
        return [path for path, _ in self.calls]

    def handle(self, _transport, request):
        assert request.url.host == "openrouter.ai", f"unexpected provider {request.url.host}"
        assert request.headers["authorization"] == f"Bearer {KEY}"
        body = json.loads(request.read())
        path = request.url.path.removeprefix("/api/v1")
        self.calls.append((path, body))
        if self.down:
            return httpx.Response(503, request=request)
        if path == "/embeddings":
            data = [{"index": n, "embedding": vector(text)} for n, text in enumerate(body["input"])]
            return httpx.Response(200, request=request, json={"model": body["model"], "data": data})
        if path == "/rerank":
            results = [{"index": n, "relevance_score": 0.9} for n in range(len(body["documents"]))]
            return httpx.Response(200, request=request, json={"results": results})
        return httpx.Response(200, request=request, json={
            "choices": [{"message": {"content": json.dumps({"concepts": []})}}],
            "usage": {"cost": 0.001, "prompt_tokens": 10, "completion_tokens": 5}})


@pytest.fixture(autouse=True)
def openrouter(env, isolated, monkeypatch):  # noqa: F811
    """OpenRouter is configured and working. Brain is left exactly as migration 081 leaves it."""
    fake = OpenRouter()
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    monkeypatch.setenv("DERIVATION_DATABASE_URL", env["derive"])
    monkeypatch.delenv("BRAIN_PROVIDER_CALLS_ENABLED", raising=False)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda transport, request: fake.handle(transport, request))
    config.get_settings.cache_clear()
    brain_controls.reset(env["admin"])
    yield fake
    brain_controls.reset(env["admin"])


def index(env):  # noqa: F811
    """The indexing worker as its own command runs it, until nothing is left."""
    settings = config.get_settings()
    embedding = EmbeddingConfig.from_settings(settings)
    done = 0
    while derivation_worker.run_once(env["derive"], embedding.credential(settings), embedding=embedding):
        done += 1
    return done


def saved(env, user, kind="text"):  # noqa: F811
    item = user.upload("timetable.pdf") if kind == "pdf" else user.link() if kind == "page" else user.text()
    space = user.file(item)
    return item, space, extracted(env, user, item)


def brain_jobs(env, user):  # noqa: F811
    return one(env, "SELECT count(*) AS n FROM brain_concept_jobs WHERE owner_id=%s", user.id)["n"]


def ask(client, space, query="railway timetable", **more):  # noqa: F811
    return client[0].post("/api/v1/retrieval/search", json={"query": query, "space_ids": [str(space)], **more})


def ask_mcp(monkeypatch, user, space, query, **more):  # noqa: F811
    """The real MCP server over HTTP, for a token granted one Space."""
    async def granted(_self, token):
        return AccessToken(token=token, client_id="test", subject=user.subject, scopes=[mcp_tokens.SCOPE],
                           claims={"space_ids": [str(space)]})
    monkeypatch.setattr(mcp_server.ContexoTokenVerifier, "verify_token", granted)
    with TestClient(mcp_server.create_mcp_app(config.get_settings()), base_url="http://127.0.0.1:8000") as http:
        answer = http.post("/mcp", headers={"Authorization": "Bearer x", "Accept": "application/json, text/event-stream"},
                           json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                               "name": "search_space_knowledge", "arguments": {"query": query, **more}}})
    assert answer.status_code == 200, answer.text
    return answer.json()["result"]


# ---- A. the existing pipeline -----------------------------------------------

@pytest.mark.parametrize("kind", ["text", "pdf", "page"])
def test_indexing_and_every_search_mode_work_with_brain_off(env, user, client, openrouter, kind):  # noqa: F811
    item, space, _ = saved(env, user, kind)
    assert index(env) == 1
    assert set(openrouter.paths()) == {"/embeddings"}
    assert user.rows("chunk_embeddings", "owner_id", user.id)

    hybrid = ask(client, space).json()
    assert hybrid["retrieval_mode"] == "hybrid" and hybrid["evidence"][0]["item_id"] == str(item)
    assert set(hybrid["evidence"][0]["match_signals"]) == {"lexical", "semantic"}

    semantic = ask(client, space, "locomotive", search_mode="semantic").json()  # a word the source never uses
    assert semantic["status"] == "ok" and semantic["evidence"][0]["match_signals"] == ["semantic"]
    assert "locomotive" not in semantic["evidence"][0]["passage"].lower()

    assert set(openrouter.paths()) == {"/embeddings"}
    assert not brain_jobs(env, user) and not spend(env, user)


def test_mcp_search_works_with_brain_off(env, user, openrouter, monkeypatch):  # noqa: F811
    item, space, _ = saved(env, user)
    index(env)
    for query, mode in (("railway timetable", "hybrid"), ("locomotive", "semantic")):
        answer = ask_mcp(monkeypatch, user, space, query, search_mode=mode)
        assert not answer.get("isError"), answer
        found = answer["structuredContent"]
        assert found["retrieval_mode"] == mode and found["evidence"][0]["item_id"] == str(item)
    assert set(openrouter.paths()) == {"/embeddings"}
    # A token cannot reach a Space it was not granted, its owner's own included.
    other = user.file(user.text(), "Ungranted")
    calls = len(openrouter.calls)
    assert ask_mcp(monkeypatch, user, space, "railway", space_ids=[str(other)])["isError"]
    assert len(openrouter.calls) == calls


def test_reranking_still_uses_openrouter_when_it_is_switched_on(env, user, client, openrouter, monkeypatch):  # noqa: F811
    _, space, _ = saved(env, user)
    index(env)
    monkeypatch.setenv("RETRIEVAL_RERANK_ENABLED", "true")
    config.get_settings.cache_clear()
    assert ask(client, space).json()["reranker"]["status"] == "completed"
    assert openrouter.paths()[-1] == "/rerank"


def test_search_keeps_its_fallback_when_the_provider_fails(env, user, client, openrouter):  # noqa: F811
    item, space, _ = saved(env, user)
    index(env)
    openrouter.down = True
    keyword = ask(client, space).json()
    assert keyword["status"] == "ok" and keyword["retrieval_mode"] == "lexical"
    assert keyword["evidence"][0]["item_id"] == str(item)
    assert ask(client, space, search_mode="semantic").json()["status"] == "unavailable"


def test_a_provider_failure_leaves_indexing_queued_and_it_recovers(env, user, openrouter):  # noqa: F811
    _, _, result = saved(env, user)
    openrouter.down = True
    assert derivation_worker.run_once(env["derive"], KEY)
    assert one(env, "SELECT status FROM content_derivation_jobs WHERE result_id=%s", result["id"])["status"] == "pending"
    openrouter.down = False
    env["admin"].execute("UPDATE content_derivation_jobs SET available_at=clock_timestamp() WHERE result_id=%s", (result["id"],))
    assert index(env) == 1 and user.rows("chunk_embeddings", "owner_id", user.id)


def test_reindexing_reuses_existing_vectors_and_keeps_them(env, user, openrouter):  # noqa: F811
    _, _, result = saved(env, user)
    index(env)
    before = user.rows("chunk_embeddings", "owner_id", user.id)
    chunks = user.rows("content_chunk_sets", "result_id", result["id"])[0]["id"]
    calls = len(openrouter.calls)
    with user.api() as conn:
        assert content_derivation.reembed(conn, chunks, api_key=KEY) == 0
    assert len(openrouter.calls) == calls  # nothing is paid for twice
    with user.api() as conn:
        assert content_derivation.reembed(conn, chunks, api_key=KEY, embedding_version="another-version") == len(before)
    after = user.rows("chunk_embeddings", "owner_id", user.id)
    assert len(after) == 2 * len(before) and all(row in after for row in before)


def test_search_stays_inside_the_callers_spaces(env, user, client):  # noqa: F811
    item, space, _ = saved(env, user)
    index(env)
    empty = user.file(user.text("Unrelated gardening notes."), "Elsewhere")
    assert ask(client, empty).json()["status"] == "no_evidence"
    client[1]["subject"] = User(env).subject
    assert ask(client, space).status_code == 404
    assert ask(client, uuid4()).status_code == 404


# ---- B. Brain extraction ----------------------------------------------------

def open_every_gate(env, user):  # noqa: F811
    brain_controls.switch_on(env["admin"])
    brain_controls.allow(env["admin"], user.id)
    brain_controls.consent(env["admin"], user.id)


CLOSE = {
    "account gate": "UPDATE brain_user_controls SET eligible=false WHERE owner_id=%(owner)s",
    "account never approved": "DELETE FROM brain_user_controls WHERE owner_id=%(owner)s",
    "global switch": "UPDATE brain_settings SET processing_enabled=false",
    "consent withdrawn": "UPDATE brain_consents SET granted=false WHERE owner_id=%(owner)s",
    "user budget": "UPDATE brain_settings SET user_daily_limit_usd=0",
    "global budget": "UPDATE brain_settings SET global_daily_limit_usd=0",
}


@pytest.mark.parametrize("when", ["before claiming", "after claiming"])
@pytest.mark.parametrize("gate", CLOSE)
def test_each_closed_gate_alone_stops_brain_but_not_indexing(env, user, client, openrouter, gate, when):  # noqa: F811
    open_every_gate(env, user)
    _, space, result = saved(env, user)
    assert job_of(env, result)["status"] == "pending"
    held = claim(env) if when == "after claiming" else None
    env["admin"].execute(CLOSE[gate], {"owner": user.id})
    if held:
        brain_worker.process(env["derive"], held, api_key=KEY)
    else:
        brain_worker.run_once(env["derive"], KEY)
    assert not openrouter.calls and not spend(env, user)
    assert index(env) == 1 and ask(client, space).json()["retrieval_mode"] == "hybrid"
    assert set(openrouter.paths()) == {"/embeddings"}


def test_missing_consent_blocks_brain_with_every_other_gate_open(env, user, openrouter):  # noqa: F811
    brain_controls.switch_on(env["admin"])
    brain_controls.allow(env["admin"], user.id)
    saved(env, user)
    assert not brain_jobs(env, user)
    assert not brain_worker.run_once(env["derive"], KEY) and not openrouter.calls


def test_the_worker_switch_blocks_brain_with_every_other_gate_open(env, user, openrouter, monkeypatch):  # noqa: F811
    open_every_gate(env, user)
    _, _, result = saved(env, user)
    monkeypatch.setattr(sys, "argv", ["brain_worker", "--once"])
    with pytest.raises(SystemExit) as stopped:
        brain_worker.main()
    assert stopped.value.code == 2 and not openrouter.calls
    waiting = job_of(env, result)
    assert (waiting["status"], waiting["attempts"]) == ("pending", 0)
    # The same command with only the switch changed does reach the fake provider, so the tests above mean something.
    monkeypatch.setenv("BRAIN_PROVIDER_CALLS_ENABLED", "true")
    config.get_settings.cache_clear()
    brain_worker.main()
    assert openrouter.paths() == ["/chat/completions"] and len(spend(env, user)) == 1


def test_the_switch_off_blocks_only_brain(env, user, client, openrouter, monkeypatch):  # noqa: F811
    """The hosted setting, BRAIN_PROVIDER_CALLS_ENABLED=false, with every other gate open and both real commands."""
    monkeypatch.setenv("BRAIN_PROVIDER_CALLS_ENABLED", "false")
    config.get_settings.cache_clear()
    open_every_gate(env, user)
    item, space, result = saved(env, user)

    monkeypatch.setattr(sys, "argv", ["derivation_worker", "--once"])
    derivation_worker.main()
    indexed = one(env, "SELECT status FROM content_derivation_jobs WHERE result_id=%s", result["id"])
    assert indexed["status"] == "completed" and user.rows("chunk_embeddings", "owner_id", user.id)

    monkeypatch.setattr(sys, "argv", ["brain_worker", "--once"])
    with pytest.raises(SystemExit) as stopped:
        brain_worker.main()
    assert stopped.value.code == 2

    for query, mode in (("railway timetable", "hybrid"), ("locomotive", "semantic")):
        for found in (ask(client, space, query, search_mode=mode).json(),
                      ask_mcp(monkeypatch, user, space, query, search_mode=mode)["structuredContent"]):
            assert found["status"] == "ok" and found["retrieval_mode"] == mode
            assert found["evidence"][0]["item_id"] == str(item)
            assert "semantic" in found["evidence"][0]["match_signals"]

    waiting = job_of(env, result)
    assert (waiting["status"], waiting["attempts"]) == ("pending", 0)
    assert not spend(env, user) and not user.rows("brain_result_concepts", "owner_id", user.id)
    assert set(openrouter.paths()) == {"/embeddings"}


# ---- C. isolation -----------------------------------------------------------

def test_openrouter_alone_enables_nothing_in_brain(env, user, openrouter):  # noqa: F811
    settings = config.get_settings()
    assert settings.openrouter_api_key and settings.brain_provider_calls_enabled is False
    switches = one(env, "SELECT processing_enabled,model,user_daily_limit_usd::float AS mine,"
                        "global_daily_limit_usd::float AS everyone FROM brain_settings")
    assert switches == {"processing_enabled": False, "model": None, "mine": 0, "everyone": 0}
    saved(env, user)
    index(env)
    assert not brain_jobs(env, user) and claim(env) is None


def test_the_pipeline_never_touches_a_waiting_brain_job(env, user, client, openrouter):  # noqa: F811
    """Consent and approval are in place; only the switches are off. The job waits while everything else runs."""
    brain_controls.allow(env["admin"], user.id)
    brain_controls.consent(env["admin"], user.id)
    _, space, result = saved(env, user)
    snapshot = one(env, "SELECT * FROM brain_concept_jobs WHERE result_id=%s", result["id"])
    index(env)
    assert ask(client, space).json()["status"] == "ok"
    assert one(env, "SELECT * FROM brain_concept_jobs WHERE result_id=%s", result["id"]) == snapshot
    assert snapshot["status"] == "pending" and set(openrouter.paths()) == {"/embeddings"}
    assert not user.rows("brain_result_concepts", "owner_id", user.id)


def test_an_indexing_assignment_cannot_be_spent_as_a_brain_one(env, user, openrouter):  # noqa: F811
    open_every_gate(env, user)
    saved(env, user)
    indexing = derivation_worker.claim(env["derive"])
    brain_worker.process(env["derive"], indexing, api_key=KEY)
    assert not openrouter.calls and not spend(env, user)
    derivation_worker.process(env["derive"], indexing, api_key=KEY)
    assert set(openrouter.paths()) == {"/embeddings"}


def test_turning_brain_off_changes_no_stored_data(env, user, client, openrouter):  # noqa: F811
    open_every_gate(env, user)
    _, space, _ = saved(env, user)
    index(env)
    tables = ("chunk_embeddings", "content_chunks", "content_chunk_sets", "extraction_results")
    before = {table: user.rows(table, "owner_id", user.id) for table in tables}
    brain_controls.consent(env["admin"], user.id, False)
    brain_controls.reset(env["admin"])
    assert {table: user.rows(table, "owner_id", user.id) for table in tables} == before
    assert ask(client, space).json()["retrieval_mode"] == "hybrid"
