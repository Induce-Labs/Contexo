"""A backlog that is being worked through is healthy. Work that stopped moving is not.

Same throwaway database as test_event_dispatch_postgres.
"""

from types import SimpleNamespace

import pytest

from app.api.routes import import_jobs
from app.services import coordinator, derivation_worker, scoped_extraction, wakeup
from test_event_dispatch_postgres import ADMIN, db  # noqa: F401  (db is a fixture)
from test_event_eligibility_postgres import (THRESHOLDS, fenced, health,  # noqa: F401
                                             items_for, recovery_pass, sql)

pytestmark = pytest.mark.skipif(not ADMIN, reason="Throwaway local database not configured")

SETTINGS = SimpleNamespace(**THRESHOLDS)


def found(db, queue="extraction"):
    rows = health(db)
    return coordinator.problems(rows[queue], SETTINGS) if queue in rows else []


def age(items, hours=1):
    for table in ("extraction_jobs", "content_derivation_jobs"):
        sql(f"UPDATE {table} SET available_at=clock_timestamp()-make_interval(hours=>%s) WHERE item_id=ANY(%s)",
            (hours, items))


def claim(db):
    return scoped_extraction.claim(db["dispatcher"], db["login"])


def extract(db, assignment):
    scoped_extraction.process(db["processor"], assignment, anyapi_key=None)


def test_a_large_extraction_backlog_is_healthy_while_a_job_is_running(fenced, monkeypatch):
    items = items_for(fenced, enrolled=True, count=40)
    assert claim(fenced) is not None
    age(items)  # every waiting job is older than the stall threshold
    row = health(fenced)["extraction"]
    assert row["waiting"] == 39 and row["running"] == 1 and row["oldest_waiting_seconds"] > 3500
    assert found(fenced) == []
    assert recovery_pass(fenced, monkeypatch)[1] == []


def test_jobs_waiting_behind_others_are_healthy_between_two_jobs(fenced):
    items = items_for(fenced, enrolled=True, count=3)
    age(items)
    extract(fenced, claim(fenced))  # nothing running now, but a job finished a moment ago
    row = health(fenced)["extraction"]
    assert row["running"] == 0 and row["waiting"] == 2 and row["idle_seconds"] < 60
    assert found(fenced) == []


def test_ready_work_with_no_worker_activity_is_stalled(fenced, monkeypatch):
    items = items_for(fenced, enrolled=True, count=2)
    age(items)
    assert found(fenced) == ["job_queue_stalled_extraction"]
    assert recovery_pass(fenced, monkeypatch) == (["extraction_next_due"], ["job_queue_stalled_extraction"])


def test_old_activity_does_not_hide_a_stall(fenced):
    items = items_for(fenced, enrolled=True, count=2)
    extract(fenced, claim(fenced))
    sql("""UPDATE extraction_job_attempts SET started_at=started_at-interval '2 hours',
           finished_at=finished_at-interval '2 hours'""")
    age(items)
    assert found(fenced) == ["job_queue_stalled_extraction"]


def test_a_queue_that_moves_but_never_catches_up_still_alerts(fenced):
    items = items_for(fenced, enrolled=True, count=2)
    assert claim(fenced) is not None
    age(items, hours=7)
    assert found(fenced) == ["job_queue_backlog_old_extraction"]


def test_a_long_running_job_with_heartbeats_is_healthy(fenced):
    items_for(fenced, enrolled=True)
    job = claim(fenced)
    sql("""UPDATE extraction_job_attempts SET started_at=clock_timestamp()-interval '25 minutes'
           WHERE job_id=%s""", (job.job_id,))
    scoped_extraction.query(fenced["processor"], "select extraction_lease.renew_job_lease(%s,%s,%s)", job.params)
    assert found(fenced) == []


def test_missing_heartbeats_are_reported_before_the_lease_expires(fenced):
    items_for(fenced, enrolled=True)
    job = claim(fenced)
    sql("UPDATE extraction_jobs SET updated_at=clock_timestamp()-interval '4 minutes' WHERE id=%s", (job.job_id,))
    row = health(fenced)["extraction"]
    assert row["running"] == 1 and row["expired_leases"] == 0
    assert found(fenced) == ["job_queue_missed_heartbeat_extraction"]


@pytest.mark.parametrize("queue", ["extraction", "indexing"])
def test_an_abandoned_job_is_reported_and_a_restarted_worker_recovers_it(fenced, queue):
    """Expired lease, then a fresh drainer (the restart) takes it with no wake-up."""
    items = items_for(fenced, enrolled=True)
    if queue == "indexing":
        extract(fenced, claim(fenced))
        assert derivation_worker.claim(fenced["derivation"]) is not None
        table = "content_derivation_jobs"
    else:
        assert claim(fenced) is not None
        table = "extraction_jobs"
    sql(f"UPDATE {table} SET lease_expires_at=clock_timestamp()-interval '1 minute' WHERE item_id=ANY(%s)", (items,))
    assert f"job_queue_expired_lease_{queue}" in found(fenced, queue)

    def step():
        if queue == "indexing":
            return derivation_worker.claim(fenced["derivation"]) is not None
        assignment = claim(fenced)
        if assignment:
            extract(fenced, assignment)
        return assignment is not None

    wakeup.Drainer(step).drain()
    assert found(fenced, queue) == []


def test_a_scheduled_retry_is_not_a_stall(fenced, monkeypatch):
    items = items_for(fenced, enrolled=True)
    job = claim(fenced)
    scoped_extraction.query(fenced["processor"], "select extraction_lease.fail_job(%s,%s,%s,%s,%s)",
                            (*job.params, True, "provider_timeout"))
    sql("UPDATE extraction_jobs SET created_at=clock_timestamp()-interval '2 days' WHERE item_id=ANY(%s)", (items,))
    row = health(fenced)["extraction"]
    assert row["scheduled"] == 1 and row["waiting"] == 0
    assert found(fenced) == []
    assert recovery_pass(fenced, monkeypatch) == ([], [])


def test_permanent_failures_are_counted(fenced):
    items_for(fenced, enrolled=True)
    job = claim(fenced)
    scoped_extraction.query(fenced["processor"], "select extraction_lease.fail_job(%s,%s,%s,%s,%s)",
                            (*job.params, False, "unsupported_source"))
    assert health(fenced)["extraction"]["recent_failures"] >= 1


def test_ineligible_jobs_are_shown_but_never_alert(fenced, monkeypatch):
    age(items_for(fenced, enrolled=False, count=3), hours=48)
    row = health(fenced)["extraction"]
    assert row["ineligible"] == 3 and row["waiting"] == 0
    assert found(fenced) == []
    assert recovery_pass(fenced, monkeypatch) == ([], [])


def test_no_eligible_processor_is_its_own_alert_and_wakes_nobody(fenced, monkeypatch):
    age(items_for(fenced, enrolled=True))
    sql("DELETE FROM extraction_lease.processors")
    try:
        assert found(fenced) == ["job_queue_unclaimable_extraction"]
        assert recovery_pass(fenced, monkeypatch) == ([], ["job_queue_unclaimable_extraction"])
    finally:
        sql("INSERT INTO extraction_lease.processors(login) VALUES (%s)", (fenced["login"],))


def test_a_large_indexing_backlog_is_healthy_until_it_stops(fenced, monkeypatch):
    items = items_for(fenced, enrolled=True, count=8)
    for _ in items:
        extract(fenced, claim(fenced))
    age(items)
    assert derivation_worker.claim(fenced["derivation"]) is not None
    row = health(fenced)["indexing"]
    assert row["waiting"] == 7 and row["running"] == 1
    assert found(fenced, "indexing") == []
    assert recovery_pass(fenced, monkeypatch)[1] == []
    # The worker dies and stays dead.
    sql("""UPDATE content_derivation_jobs SET lease_expires_at=clock_timestamp()-interval '30 minutes',
           updated_at=clock_timestamp()-interval '30 minutes' WHERE status='running'""")
    assert found(fenced, "indexing") == ["job_queue_expired_lease_indexing", "job_queue_stalled_indexing"]


def test_an_import_with_a_heartbeat_is_left_running(monkeypatch):
    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def cursor(self):
            return self

        def execute(self, *_):
            pass

        def fetchall(self):
            return [{"id": "job", "ready": False}]  # the query marks a fresh heartbeat as not ready

    started = []
    monkeypatch.setattr(import_jobs, "get_worker_connection", Connection)
    monkeypatch.setattr(import_jobs._executor, "submit", lambda *args: started.append(args))
    assert import_jobs.scan_once() == 180.0 and not started
