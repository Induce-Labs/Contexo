"""Migration 082 must count exactly what a worker can claim.

Same throwaway database as test_event_dispatch_postgres. The workers are marked contexo_staging_worker, as
on live and staging, so 063 limits them to enrolled owners. Every check runs as the API, which is not marked.
"""

from types import SimpleNamespace

import psycopg
import pytest
from psycopg.rows import dict_row

from app.core import db as core_db
from app.core.config import get_settings
from app.services import coordinator, derivation_worker, scoped_extraction, wakeup
from test_event_dispatch_postgres import ADMIN, add_text_items, db, due  # noqa: F401  (db is a fixture)

pytestmark = pytest.mark.skipif(not ADMIN, reason="Throwaway local database not configured")

WORKER_LOGINS = """SELECT DISTINCT l.rolname FROM pg_roles l, (VALUES ('contexo_dispatch_scope'),
    ('contexo_derivation_scope'),('contexo_processor_scope')) s(scope)
    WHERE l.rolcanlogin AND NOT l.rolsuper AND pg_has_role(l.oid,s.scope,'USAGE')"""


def sql(statement, params=()):
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        cursor = admin.execute(statement, params)
        return cursor.fetchall() if cursor.description else []


def empty_queues():
    sql("""UPDATE extraction_jobs SET status='dead',scoped_processor_login=NULL,scoped_capability_digest=NULL,
           lease_expires_at=NULL WHERE status IN ('pending','running')""")
    sql("""UPDATE content_derivation_jobs SET status='cancelled',processor_login=NULL,capability_digest=NULL,
           lease_expires_at=NULL WHERE status IN ('pending','running')""")


@pytest.fixture
def fenced(db):
    empty_queues()
    forget_history()
    logins = [row[0] for row in sql(WORKER_LOGINS)]
    for login in logins:
        sql(f"GRANT contexo_staging_worker TO {login}")
    try:
        yield db
    finally:
        empty_queues()
        for login in logins:
            sql(f"REVOKE contexo_staging_worker FROM {login}")


def items_for(db, *, enrolled, count=1):
    items = add_text_items(db, count)
    if enrolled:
        sql("""INSERT INTO staging_worker_owners(owner_id)
               SELECT DISTINCT owner_id FROM saved_items WHERE id=ANY(%s) ON CONFLICT DO NOTHING""", (items,))
    return items


def health(db):
    with psycopg.connect(db["recovery"], row_factory=dict_row) as api:
        return {row["queue"]: row for row in api.execute("select * from extraction_lease.queue_health()")}


def quiet(rows):
    """Nothing claimable anywhere: only ineligible counts may be reported."""
    return all(not any(row[key] for key in ("waiting", "scheduled", "running", "expired_leases", "unclaimable"))
               for row in rows.values())


THRESHOLDS = dict(worker_extraction_stall_seconds=900, worker_indexing_stall_seconds=600,
                  worker_extraction_max_age_seconds=21600, worker_indexing_max_age_seconds=21600,
                  worker_extraction_heartbeat_seconds=180)


def forget_history():
    sql("UPDATE extraction_job_attempts SET started_at=started_at-interval '1 day',finished_at=finished_at-interval '1 day'")
    sql("UPDATE content_derivation_jobs SET attempts=0")


def recovery_pass(db, monkeypatch):
    """One real coordinator pass with the API credential. Returns (workers woken, alerts)."""
    monkeypatch.setenv("DATABASE_URL", db["recovery"])
    monkeypatch.setenv("RLS_ENABLED", "false")
    monkeypatch.setattr(core_db, "_idle", [])
    get_settings.cache_clear()
    woken, alerts = [], []
    monkeypatch.setattr(wakeup, "alert", lambda event, **_: alerts.append(event))
    subject = coordinator.Coordinator(SimpleNamespace(
        worker_recovery_seconds=600, worker_wake_token="t" * 32, **THRESHOLDS,
        dispatcher_wake_url="http://d/wake", derivation_wake_url="http://i/wake"))
    for name, waker in subject.wakers.items():
        waker.wake = lambda name=name: woken.append(name)
    try:
        subject.step()
    finally:
        for connection, _ in core_db._idle:
            connection.close()
        get_settings.cache_clear()
    return woken, alerts


def overdue(items):
    sql("UPDATE extraction_jobs SET available_at=clock_timestamp()-interval '1 hour' WHERE item_id=ANY(%s)", (items,))


def test_jobs_of_an_owner_who_is_not_enrolled_wake_nobody_and_never_alert(fenced, monkeypatch):
    overdue(items_for(fenced, enrolled=False))
    assert scoped_extraction.claim(fenced["dispatcher"], fenced["login"]) is None
    assert due(fenced, "dispatcher", "extraction_next_due") is None
    assert due(fenced, "recovery", "extraction_next_due") is None
    assert quiet(health(fenced))
    assert recovery_pass(fenced, monkeypatch) == ([], [])


def test_only_the_enrolled_owner_is_counted_and_claimed(fenced, monkeypatch):
    other, mine = items_for(fenced, enrolled=False), items_for(fenced, enrolled=True)
    overdue(other + mine)
    assert due(fenced, "recovery", "extraction_next_due") == due(fenced, "dispatcher", "extraction_next_due") == 0
    assert health(fenced)["extraction"]["waiting"] == 1
    assert recovery_pass(fenced, monkeypatch) == (["extraction_next_due"], ["job_queue_stalled_extraction"])
    claimed = scoped_extraction.claim(fenced["dispatcher"], fenced["login"])
    assert sql("SELECT item_id FROM extraction_jobs WHERE id=%s", (claimed.job_id,)) == [(mine[0],)]
    assert health(fenced)["extraction"]["waiting"] == 0 and health(fenced)["extraction"]["running"] == 1


def test_an_unmarked_worker_login_lifts_the_owner_limit(fenced):
    """Where workers are not fenced (no contexo_staging_worker), every owner's job is claimable."""
    items_for(fenced, enrolled=False)
    login = psycopg.conninfo.conninfo_to_dict(fenced["dispatcher"])["user"]
    sql(f"REVOKE contexo_staging_worker FROM {login}")
    try:
        assert due(fenced, "recovery", "extraction_next_due") == 0
        assert scoped_extraction.claim(fenced["dispatcher"], fenced["login"]) is not None
    finally:
        sql(f"GRANT contexo_staging_worker TO {login}")


def test_legacy_jobs_are_ignored_without_a_legacy_worker(fenced, monkeypatch):
    items = items_for(fenced, enrolled=True)
    sql("UPDATE extraction_jobs SET processing_mode='legacy' WHERE item_id=ANY(%s)", (items,))
    overdue(items)
    assert due(fenced, "recovery", "extraction_next_due") is None
    assert quiet(health(fenced))
    assert recovery_pass(fenced, monkeypatch) == ([], [])


def test_nothing_is_due_without_a_usable_processor(fenced):
    items_for(fenced, enrolled=True)
    sql("DELETE FROM extraction_lease.processors")
    try:
        assert due(fenced, "recovery", "extraction_next_due") is None
        row = health(fenced)["extraction"]
        assert row["unclaimable"] == 1 and row["waiting"] == 0
    finally:
        sql("INSERT INTO extraction_lease.processors(login) VALUES (%s)", (fenced["login"],))


@pytest.mark.parametrize("enrolled", [True, False])
def test_expired_leases_and_retries(fenced, enrolled):
    items = items_for(fenced, enrolled=True)
    job = scoped_extraction.claim(fenced["dispatcher"], fenced["login"])
    if not enrolled:  # enrolment withdrawn after the claim: the worker can no longer take it back
        sql("""DELETE FROM staging_worker_owners WHERE owner_id IN
               (SELECT owner_id FROM saved_items WHERE id=ANY(%s))""", (items,))
    sql("UPDATE extraction_jobs SET lease_expires_at=clock_timestamp()-interval '30 minutes' WHERE id=%s", (job.job_id,))
    if enrolled:
        assert due(fenced, "recovery", "extraction_next_due") == 0
        row = health(fenced)["extraction"]
        assert row["expired_leases"] == 1
    else:
        assert due(fenced, "recovery", "extraction_next_due") is None and quiet(health(fenced))
    sql("""UPDATE extraction_jobs SET status='pending',scoped_processor_login=NULL,scoped_capability_digest=NULL,
           lease_expires_at=NULL,available_at=clock_timestamp()+interval '5 minutes' WHERE id=%s""", (job.job_id,))
    assert scoped_extraction.claim(fenced["dispatcher"], fenced["login"]) is None
    if enrolled:
        assert 290 < due(fenced, "recovery", "extraction_next_due") <= 300
        row = health(fenced)["extraction"]
        assert row["scheduled"] == 1 and row["waiting"] == 0 and row["oldest_waiting_seconds"] is None
    else:
        assert due(fenced, "recovery", "extraction_next_due") is None and quiet(health(fenced))


@pytest.mark.parametrize("enrolled", [True, False])
def test_indexing_follows_the_same_owner_rule(fenced, monkeypatch, enrolled):
    items = items_for(fenced, enrolled=True)
    scoped_extraction.process(fenced["processor"], scoped_extraction.claim(fenced["dispatcher"], fenced["login"]),
                              anyapi_key=None)
    if not enrolled:
        sql("""DELETE FROM staging_worker_owners WHERE owner_id IN
               (SELECT owner_id FROM saved_items WHERE id=ANY(%s))""", (items,))
    sql("""UPDATE content_derivation_jobs SET available_at=clock_timestamp()-interval '1 hour'
           WHERE item_id=ANY(%s)""", (items,))
    if not enrolled:
        assert derivation_worker.claim(fenced["derivation"]) is None
        assert due(fenced, "recovery", "derivation_next_due") is None and quiet(health(fenced))
        assert recovery_pass(fenced, monkeypatch) == ([], [])
        return
    assert due(fenced, "recovery", "derivation_next_due") == 0
    assert recovery_pass(fenced, monkeypatch) == (["derivation_next_due"], ["job_queue_stalled_indexing"])
    assert derivation_worker.claim(fenced["derivation"]) is not None
    assert 0 < due(fenced, "recovery", "derivation_next_due") <= 120
    sql("""UPDATE content_derivation_jobs SET lease_expires_at=clock_timestamp()-interval '30 minutes'
           WHERE item_id=ANY(%s)""", (items,))
    assert health(fenced)["indexing"]["expired_leases"] == 1
    assert due(fenced, "recovery", "derivation_next_due") == 0


def test_a_job_out_of_retries_stays_due_until_a_worker_closes_it(fenced):
    items = items_for(fenced, enrolled=True)
    sql("UPDATE extraction_jobs SET attempts=5 WHERE item_id=ANY(%s)", (items,))
    assert due(fenced, "recovery", "extraction_next_due") == 0
    assert scoped_extraction.claim(fenced["dispatcher"], fenced["login"]) is None  # marks it dead
    assert due(fenced, "recovery", "extraction_next_due") is None and quiet(health(fenced))


def test_a_leased_indexing_job_does_not_hide_another_claimable_one(fenced):
    items_for(fenced, enrolled=True, count=2)
    for _ in range(2):
        scoped_extraction.process(fenced["processor"],
                                  scoped_extraction.claim(fenced["dispatcher"], fenced["login"]), anyapi_key=None)
    assert derivation_worker.claim(fenced["derivation"]) is not None
    assert due(fenced, "recovery", "derivation_next_due") == 0
    assert derivation_worker.claim(fenced["derivation"]) is not None


FUNCTIONS = ("extraction_next_due()", "derivation_next_due()", "queue_health()", "unfenced_worker(name)")


@pytest.mark.parametrize(("role", "allowed"), [
    ("contexo_api", {"extraction_next_due()", "derivation_next_due()", "queue_health()"}),
    ("contexo_dispatch_scope", {"extraction_next_due()"}),
    ("contexo_derivation_scope", {"derivation_next_due()"}),
    ("contexo_processor_scope", set()),
    ("contexo_worker", set()),
    ("public", set()),
])
def test_each_role_has_only_the_functions_it_needs(role, allowed):
    granted = {name for name in FUNCTIONS if sql(
        "SELECT has_function_privilege(%s,%s,'execute')", (role, "extraction_lease." + name))[0][0]}
    assert granted == allowed
