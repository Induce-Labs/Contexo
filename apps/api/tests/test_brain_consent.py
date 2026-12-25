"""Migration 081: consent, switches, budgets and billing. Synthetic data only; no provider is ever reached."""
from __future__ import annotations

import os
import secrets
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

import brain_controls
from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import reset_auth_subject, set_auth_subject
from app.services import brain_worker, scoped_extraction
from test_item_deletion_workers import (InBackground, User, concepts_from, env, extracted, isolated,  # noqa: F401
                                        user)

pytestmark = pytest.mark.skipif(
    not (os.environ.get("CONTEXO_VERIFY_DATABASE") and os.environ.get("CONTEXO_VERIFY_COMMITS") == "1"),
    reason="needs a throwaway database: CONTEXO_VERIFY_DATABASE and CONTEXO_VERIFY_COMMITS=1")

ANSWER = {"choices": [{"message": {"content": "{}"}}]}


@pytest.fixture(autouse=True)
def controls(env, isolated):
    brain_controls.reset(env["admin"])
    yield
    brain_controls.reset(env["admin"])


@pytest.fixture
def provider(monkeypatch):
    """A fake provider. `calls` holds every request that would have left the process."""
    class Provider:
        calls, result, during = [], ("billed", 0.01, 100, 10, ANSWER, None), None

        def send(self, key, body):
            self.calls.append(body)
            if self.during:
                self.during()
            return self.result
    fake = Provider()
    fake.calls = []
    monkeypatch.setattr(brain_worker, "send", fake.send)
    monkeypatch.setattr(brain_worker, "read_concepts", lambda answer, passages: concepts_from(passages))
    return fake


def one(env, statement, *params):
    return env["admin"].execute(statement, params).fetchone()


def job_of(env, result):
    return one(env, "SELECT status,attempts,last_error,consent_id FROM brain_concept_jobs "
                    "WHERE result_id=%s AND recipe_version='brain-v1'", result["id"])


def filed(env, user):
    item = user.text()
    space = user.file(item)
    result = extracted(env, user, item)
    env["admin"].execute("UPDATE content_derivation_jobs SET status='dead' WHERE result_id=%s", (result["id"],))
    return item, space, result


def ready(env, user, *, limit=100):
    brain_controls.switch_on(env["admin"], global_limit=limit, user_limit=limit)
    brain_controls.allow(env["admin"], user.id)
    brain_controls.consent(env["admin"], user.id)
    return filed(env, user)


def claim(env):
    return brain_worker.claim(env["derive"])


def authorize(env, assignment, size=1000, dsn=None):
    return scoped_extraction.query(dsn or env["derive"], "select * from extraction_lease.brain_authorize(%s,%s,%s,%s)",
                                   (*assignment.params, size))


def settle(env, spend, assignment, outcome="billed", cost=0.01, dsn=None):
    return scoped_extraction.query(dsn or env["derive"], "select extraction_lease.brain_settle(%s,%s,%s,%s::numeric,%s,%s)",
                                   (spend, assignment.capability, outcome, cost, 100, 10))[0]


def run(env, assignment):
    brain_worker.process(env["derive"], assignment, api_key="fake")


def spend(env, user):
    return env["admin"].execute("SELECT status,reserved_usd::float AS reserved,cost_usd::float AS cost "
                                "FROM brain_spend WHERE owner_id=%s ORDER BY created_at", (user.id,)).fetchall()


def events(env, user):
    return [r["event"] for r in env["admin"].execute(
        "SELECT event FROM brain_audit WHERE owner_id=%s ORDER BY id", (user.id,)).fetchall()]


def due(env):
    env["admin"].execute("UPDATE brain_concept_jobs SET available_at=clock_timestamp() WHERE status='pending'")


# ---- consent ----------------------------------------------------------------

def test_nothing_is_queued_or_claimed_by_default(env, user):
    _, _, result = filed(env, user)
    assert job_of(env, result) is None
    assert claim(env) is None


def test_a_job_queued_without_consent_is_never_processed(env, user):
    _, _, result = filed(env, user)
    # What a job that predates 081 looks like.
    env["admin"].execute("INSERT INTO brain_concept_jobs(owner_id,extraction_id,result_id) VALUES(%s,%s,%s)",
                         (user.id, result["extraction_id"], result["id"]))
    brain_controls.switch_on(env["admin"])
    brain_controls.allow(env["admin"], user.id)
    brain_controls.consent(env["admin"], user.id)
    assert claim(env) is None
    assert job_of(env, result) == {"status": "pending", "attempts": 0, "last_error": None, "consent_id": None}


def test_opt_in_does_not_backfill_and_withdrawal_cancels(env, user):
    brain_controls.switch_on(env["admin"])
    brain_controls.allow(env["admin"], user.id)
    _, _, earlier = filed(env, user)
    brain_controls.consent(env["admin"], user.id)
    assert job_of(env, earlier) is None
    _, _, later = filed(env, user)
    assert job_of(env, later)["status"] == "pending"
    brain_controls.consent(env["admin"], user.id, False)
    assert job_of(env, later)["status"] == "cancelled" and job_of(env, later)["last_error"] == "consent_withdrawn"
    brain_controls.consent(env["admin"], user.id)
    assert job_of(env, later)["status"] == "cancelled" and claim(env) is None
    assert [e for e in events(env, user) if e.startswith("consent")] == ["consent_granted", "consent_withdrawn",
                                                                          "consent_granted"]


@pytest.mark.parametrize("change", ["withdrawn", "withdrawn_then_granted", "new_policy"])
def test_consent_change_after_claim_stops_the_call(env, user, provider, change):
    ready(env, user)
    assignment = claim(env)
    if change == "new_policy":
        env["admin"].execute("UPDATE brain_settings SET policy_version='brain-consent-2'")
    else:
        brain_controls.consent(env["admin"], user.id, False)
        if change == "withdrawn_then_granted":
            brain_controls.consent(env["admin"], user.id)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        authorize(env, assignment)
    run(env, assignment)
    assert not provider.calls and not spend(env, user)


def test_withdrawal_during_the_call_records_the_cost_and_stores_nothing(env, user, provider):
    _, _, result = ready(env, user)
    provider.during = lambda: brain_controls.consent(env["admin"], user.id, False)
    run(env, claim(env))
    assert spend(env, user) == [{"status": "settled", "reserved": pytest.approx(spend(env, user)[0]["reserved"]), "cost": 0.01}]
    assert not user.rows("brain_result_concepts", "result_id", result["id"])
    assert job_of(env, result)["status"] == "cancelled"


def test_success_stores_concepts_and_the_actual_cost(env, user, provider):
    _, _, result = ready(env, user)
    run(env, claim(env))
    assert job_of(env, result)["status"] == "completed"
    assert user.rows("brain_result_concepts", "result_id", result["id"])
    assert [(r["status"], r["cost"]) for r in spend(env, user)] == [("settled", 0.01)]
    assert provider.calls[0]["provider"]["zdr"] is True and provider.calls[0]["model"] == "synthetic/model"
    assert events(env, user)[-2:] == ["authorized", "cost_billed"]


@pytest.mark.parametrize("trigger", ["second_space", "refile", "regrant"])
def test_content_from_before_consent_is_never_queued(env, user, trigger):
    brain_controls.switch_on(env["admin"])
    brain_controls.allow(env["admin"], user.id)
    item, space, result = filed(env, user)
    # What the jobs that predate 081 look like.
    env["admin"].execute("INSERT INTO brain_concept_jobs(owner_id,extraction_id,result_id) VALUES(%s,%s,%s)",
                         (user.id, result["extraction_id"], result["id"]))
    brain_controls.consent(env["admin"], user.id)
    if trigger == "regrant":
        brain_controls.consent(env["admin"], user.id, False)
        brain_controls.consent(env["admin"], user.id)
    if trigger != "second_space":
        with user.api() as conn:
            conn.execute("DELETE FROM space_saved_items WHERE space_id=%s", (space,))
    user.file(item, "Again")
    job = job_of(env, result)
    assert job["consent_id"] is None and job["status"] in ("pending", "cancelled")
    assert claim(env) is None


def test_refiling_a_covered_item_reopens_its_job(env, user):
    item, space, result = ready(env, user)
    with user.api() as conn:
        conn.execute("DELETE FROM space_saved_items WHERE space_id=%s", (space,))
    assert job_of(env, result)["status"] == "cancelled"
    user.file(item, "Again")
    assert job_of(env, result)["status"] == "pending" and claim(env) is not None


# ---- switches and budgets ---------------------------------------------------

def test_kill_switch_stops_claiming_and_authorizing(env, user, provider):
    _, _, result = ready(env, user)
    env["admin"].execute("UPDATE brain_settings SET processing_enabled=false")
    assert claim(env) is None and job_of(env, result)["attempts"] == 0
    env["admin"].execute("UPDATE brain_settings SET processing_enabled=true")
    assignment = claim(env)
    env["admin"].execute("UPDATE brain_settings SET processing_enabled=false")
    run(env, assignment)
    assert not provider.calls and not spend(env, user)
    assert job_of(env, result) | {"consent_id": None} == {"status": "pending", "attempts": 0,
                                                          "last_error": "kill_switch", "consent_id": None}


def test_only_eligible_users_are_claimed(env, user, provider):
    _, _, result = ready(env, user)
    env["admin"].execute("UPDATE brain_user_controls SET eligible=false")
    assert claim(env) is None
    env["admin"].execute("UPDATE brain_user_controls SET eligible=true")
    assignment = claim(env)
    env["admin"].execute("UPDATE brain_user_controls SET eligible=false")
    run(env, assignment)
    assert not provider.calls and job_of(env, result)["last_error"] == "not_eligible"


@pytest.mark.parametrize("limit", ["user", "global", "user_override", "zero"])
def test_budget_exhaustion_defers_until_tomorrow(env, user, provider, limit):
    _, _, result = ready(env, user)
    env["admin"].execute({"user": "UPDATE brain_settings SET user_daily_limit_usd=0.000001",
                          "global": "UPDATE brain_settings SET global_daily_limit_usd=0.000001",
                          "user_override": "UPDATE brain_user_controls SET daily_limit_usd=0.000001",
                          "zero": "UPDATE brain_settings SET user_daily_limit_usd=0"}[limit])
    run(env, claim(env))
    assert not provider.calls and not spend(env, user)
    job = job_of(env, result)
    assert (job["status"], job["attempts"], job["last_error"]) == (
        "pending", 0, "global_limit" if limit == "global" else "user_limit")
    assert one(env, "SELECT available_at >= date_trunc('day',clock_timestamp(),'UTC')+interval '1 day' AS later "
                    "FROM brain_concept_jobs WHERE result_id=%s", result["id"])["later"]
    assert claim(env) is None and events(env, user)[-1] == "deferred"


def test_an_oversized_request_is_never_sent(env, user, provider):
    _, _, result = ready(env, user)
    env["admin"].execute("UPDATE brain_settings SET max_input_bytes=10")
    run(env, claim(env))
    assert not provider.calls and job_of(env, result)["status"] == "dead"


def test_concurrent_authorizations_cannot_exceed_the_limit(env, user):
    brain_controls.switch_on(env["admin"])
    brain_controls.allow(env["admin"], user.id)
    brain_controls.consent(env["admin"], user.id)
    for _ in range(6):
        filed(env, user)
    assignments = [claim(env) for _ in range(6)]
    # Room for two reservations of (1000 input + 2000 output tokens) at 1 USD per million.
    env["admin"].execute("UPDATE brain_settings SET user_daily_limit_usd=0.0065")
    threads = [InBackground(lambda a=a: authorize(env, a)) for a in assignments]
    decisions = [t.finish() for t in threads]
    assert not [t.error for t in decisions if t.error]
    assert sorted(t.result[0] for t in decisions) == ["authorized"] * 2 + ["user_limit"] * 4
    assert sum(r["reserved"] for r in spend(env, user)) <= 0.0065


def test_concurrent_claims_take_each_job_once(env, user):
    brain_controls.switch_on(env["admin"])
    brain_controls.allow(env["admin"], user.id)
    brain_controls.consent(env["admin"], user.id)
    for _ in range(3):
        filed(env, user)
    threads = [InBackground(lambda: claim(env)) for _ in range(8)]
    claimed = [t.finish().result for t in threads]
    ids = [a.job_id for a in claimed if a]
    assert len(ids) == len(set(ids)) == 3


# ---- duplicates and retries -------------------------------------------------

def test_one_attempt_is_authorized_once_and_one_result_queued_once(env, user):
    _, space, result = ready(env, user)
    item = one(env, "SELECT item_id FROM space_saved_items WHERE space_id=%s", space)["item_id"]
    user.file(item, "Second")
    assert one(env, "SELECT count(*) AS n FROM brain_concept_jobs WHERE result_id=%s", result["id"])["n"] == 1
    assignment = claim(env)
    assert authorize(env, assignment)[0] == "authorized"
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        authorize(env, assignment)


def test_a_call_that_never_left_may_be_retried(env, user, provider):
    _, _, result = ready(env, user)
    provider.result = ("not_sent", None, None, None, None, httpx.ConnectError("down"))
    run(env, claim(env))
    assert job_of(env, result)["status"] == "pending"
    due(env)
    provider.result = ("billed", 0.01, 100, 10, ANSWER, None)
    run(env, claim(env))
    assert [r["status"] for r in spend(env, user)] == ["released", "settled"]
    assert job_of(env, result)["status"] == "completed"


@pytest.mark.parametrize("outcome", ["unknown", "billed_unusable"])
def test_a_possibly_billed_result_is_not_paid_for_twice(env, user, provider, monkeypatch, outcome):
    _, _, result = ready(env, user)
    if outcome == "unknown":
        provider.result = ("unknown", None, None, None, None, httpx.ReadTimeout("slow"))
    else:
        def unusable(answer, passages):
            raise ValueError("Invalid concept response")
        monkeypatch.setattr(brain_worker, "read_concepts", unusable)
    run(env, claim(env))
    due(env)
    run(env, claim(env))
    assert len(provider.calls) == 1
    assert job_of(env, result)["last_error"] == ("billing_unconfirmed" if outcome == "unknown" else "already_paid")
    assert job_of(env, result)["status"] == "dead"


def test_an_expired_lease_blocks_a_second_call_and_the_late_cost_is_kept(env, user):
    _, _, result = ready(env, user)
    first = claim(env)
    reservation = authorize(env, first)[1]
    env["admin"].execute("UPDATE brain_concept_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' "
                         "WHERE result_id=%s", (result["id"],))
    assert authorize(env, claim(env))[0] == "billing_unconfirmed"
    assert settle(env, reservation, first) is True
    assert settle(env, reservation, first, cost=9) is False
    assert [(r["status"], r["cost"]) for r in spend(env, user)] == [("settled", 0.01)]


def test_an_earlier_recipe_does_not_block_a_new_one(env, user):
    _, _, result = ready(env, user)
    env["admin"].execute(
        "INSERT INTO brain_spend(owner_id,job_id,generation,result_id,recipe_version,model,login,capability_digest,"
        "reserved_usd,cost_usd,status) VALUES(%s,%s,1,%s,'brain-v0','old',session_user,'x',0.01,0.01,'settled')",
        (user.id, uuid4(), result["id"]))
    assert authorize(env, claim(env))[0] == "authorized"


def test_a_stale_snapshot_cannot_authorize(env, user):
    brain_controls.switch_on(env["admin"])
    brain_controls.allow(env["admin"], user.id)
    brain_controls.consent(env["admin"], user.id)
    filed(env, user), filed(env, user)
    first, second = claim(env), claim(env)
    with psycopg.connect(env["derive"], prepare_threshold=None) as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.execute("SELECT 1")
        assert authorize(env, first)[0] == "authorized"
        with pytest.raises(psycopg.errors.SerializationFailure):
            conn.execute("select * from extraction_lease.brain_authorize(%s,%s,%s,1000)", second.params)


@pytest.mark.parametrize("cost", [float("nan"), float("inf"), -1.0])
def test_an_impossible_cost_is_rejected(env, user, cost):
    ready(env, user)
    assignment = claim(env)
    reservation = authorize(env, assignment)[1]
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        settle(env, reservation, assignment, cost=cost)


# ---- cost records -----------------------------------------------------------

@pytest.mark.parametrize("removal", ["item_deleted", "job_deleted", "job_cancelled"])
def test_cost_is_recorded_whatever_happens_to_the_job(env, user, provider, removal):
    item, space, result = ready(env, user)

    def remove():
        if removal == "item_deleted":
            user.delete(item)
        elif removal == "job_deleted":
            env["admin"].execute("DELETE FROM brain_concept_jobs WHERE result_id=%s", (result["id"],))
        else:
            with user.api() as conn:
                conn.execute("DELETE FROM space_saved_items WHERE space_id=%s", (space,))
    provider.during = remove
    run(env, claim(env))
    assert [(r["status"], r["cost"]) for r in spend(env, user)] == [("settled", 0.01)]
    assert not user.rows("brain_result_concepts", "result_id", result["id"])


def test_output_needs_a_recorded_cost(env, user):
    ready(env, user)
    assignment = claim(env)
    finish = "select extraction_lease.finish_brain(%s,%s,%s,'synthetic/model',%s)"
    arguments = (*assignment.params, Jsonb([]))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        scoped_extraction.query(env["derive"], finish, arguments)
    authorize(env, assignment)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        scoped_extraction.query(env["derive"], finish, arguments)


# ---- authorization ----------------------------------------------------------

def test_only_the_leasing_worker_may_spend_or_settle(env, user):
    ready(env, user)
    assignment = claim(env)
    admin, name, password = env["admin"], f"del_other_{uuid4().hex[:8]}", secrets.token_urlsafe(32)
    admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(name), sql.Literal(password)))
    try:
        admin.execute(sql.SQL("GRANT contexo_derivation_scope TO {}").format(sql.Identifier(name)))
        other = make_conninfo(**(conninfo_to_dict(env["owner"]) | {"user": name, "password": password}))
        for dsn in (env["api"], env["worker"], other):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                authorize(env, assignment, dsn=dsn)
        reservation = authorize(env, assignment)[1]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            settle(env, reservation, assignment, dsn=other)
        for statement in ("UPDATE brain_settings SET processing_enabled=true", "DELETE FROM brain_spend",
                          "SELECT * FROM brain_consents", "INSERT INTO brain_audit(event) VALUES('x')"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                scoped_extraction.query(env["derive"], statement)
    finally:
        admin.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename=%s", (name,))
        admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))


def test_users_control_only_their_own_consent(env, user):
    stranger = User(env)
    brain_controls.consent(env["admin"], stranger.id)
    with user.api() as conn:
        assert conn.execute("SELECT count(*) AS n FROM brain_consents").fetchone()["n"] == 0
        assert conn.execute("UPDATE brain_consents SET granted=false").rowcount == 0
    for statement, params in (
            ("INSERT INTO brain_consents(owner_id,granted,policy_version) VALUES(%s,true,'x')", (uuid4(),)),
            ("INSERT INTO brain_user_controls(owner_id,eligible) VALUES(%s,true)", (user.id,)),
            ("UPDATE brain_settings SET processing_enabled=true", ()),
            ("SELECT * FROM brain_spend", ()), ("SELECT * FROM brain_audit", ())):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), user.api() as conn:
            conn.execute(statement, params)


@pytest.mark.parametrize("statement", ["UPDATE brain_audit SET event='x'", "DELETE FROM brain_audit",
                                       "TRUNCATE brain_audit"])
def test_the_audit_record_is_append_only(env, user, statement):
    brain_controls.consent(env["admin"], user.id)
    with pytest.raises(psycopg.errors.RaiseException):
        env["admin"].execute(statement)


def test_consent_api(env, user):
    from app.main import app

    async def signed_in():
        # What the real dependency does after verifying a token.
        token = set_auth_subject(user.subject)
        try:
            yield AuthenticatedUser(user_id=user.subject, email=None, name=None, claims={})
        finally:
            reset_auth_subject(token)
    app.dependency_overrides[get_current_user] = signed_in
    try:
        client = TestClient(app)
        url = "/api/v1/brain/consent"
        first = client.get(url).json()
        assert first == {"granted": False, "policy_version": "brain-consent-1", "needs_renewal": False,
                         "consented_at": None, "processing_enabled": False, "eligible": False,
                         "provider": "OpenRouter", "model": None, "zero_retention_required": True,
                         "items": {"waiting": 0, "processing": 0, "done": 0, "skipped": 0, "stopped": 0},
                         "reasons": {}}
        assert client.put(url, json={"granted": True, "policy_version": "old"}).status_code == 409
        assert client.put(url, json={"granted": True, "policy_version": "brain-consent-1"}).json()["granted"]
        _, _, result = filed(env, user)
        assert job_of(env, result)["status"] == "pending"
        brain_controls.allow(env["admin"], user.id)
        env["admin"].execute("UPDATE brain_concept_jobs SET last_error='user_limit' WHERE result_id=%s", (result["id"],))
        waiting = client.get(url).json()
        assert waiting["eligible"] and waiting["consented_at"]
        assert waiting["items"]["waiting"] == 1 and waiting["reasons"] == {"user_limit": 1}
        # Another account sees none of it.
        stranger = User(env)
        brain_controls.consent(env["admin"], stranger.id)
        filed(env, stranger)
        assert client.get(url).json()["items"]["waiting"] == 1
        env["admin"].execute("UPDATE brain_settings SET policy_version='brain-consent-2'")
        assert client.get(url).json()["needs_renewal"] is True
        withdrawn = client.put(url, json={"granted": False, "policy_version": "brain-consent-1"}).json()
        assert withdrawn["granted"] is False and withdrawn["needs_renewal"] is False
        assert job_of(env, result)["status"] == "cancelled"
    finally:
        app.dependency_overrides.clear()


def test_direct_requests_cannot_start_processing(env, user, provider):
    """A hand-written request can record the caller's own consent and nothing else."""
    from app.main import app

    async def signed_in():
        token = set_auth_subject(user.subject)
        try:
            yield AuthenticatedUser(user_id=user.subject, email=None, name=None, claims={})
        finally:
            reset_auth_subject(token)
    app.dependency_overrides[get_current_user] = signed_in
    try:
        client = TestClient(app)
        answer = client.put("/api/v1/brain/consent", json={
            "granted": True, "policy_version": "brain-consent-1", "processing_enabled": True, "eligible": True,
            "model": "x", "daily_limit_usd": 100, "owner_id": str(User(env).id)}).json()
        assert answer["granted"] and not answer["processing_enabled"] and not answer["eligible"]
        assert answer["model"] is None
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            for path in ("overview", "search", "jobs", "process", "settings", "nodes/x"):
                assert client.request(method, f"/api/v1/brain/{path}", json={}).status_code in (404, 405)
    finally:
        app.dependency_overrides.clear()
    _, _, result = filed(env, user)
    assert job_of(env, result)["status"] == "pending"  # it waits; it is not claimed
    assert claim(env) is None and not provider.calls and not spend(env, user)
    # The API's own database role cannot do it either.
    for statement in ("UPDATE brain_settings SET processing_enabled=true",
                      "INSERT INTO brain_user_controls(owner_id,eligible) VALUES(app_current_owner_id(),true)",
                      "UPDATE brain_concept_jobs SET status='running'",
                      "SELECT * FROM extraction_lease.claim_brain()"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), user.api() as conn:
            conn.execute(statement)
