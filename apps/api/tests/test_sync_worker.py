from contextlib import contextmanager
from uuid import uuid4

import pytest

from app.integrations.types import RateLimited, RevokedAccess
from app.services import sync_worker


class Connection:
    def __init__(self): self.commits = 0; self.rollbacks = 0; self.statements = []
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, *args): self.statements.append(args)
    def fetchone(self): return {"provider": "notion", "user_id": "test-owner"}
    def commit(self): self.commits += 1
    def rollback(self): self.rollbacks += 1


class Adapter:
    def __init__(self): self.applied = []
    def fetch(self, job): return ["batch"]
    def apply(self, conn, job, batch): self.applied.append((conn, job, batch))


def test_worker_commits_cursor_and_completion_together(monkeypatch):
    conn = Connection()
    @contextmanager
    def database(): yield conn
    job = {"id": uuid4(), "connected_account_id": uuid4(), "lease_token": uuid4()}
    monkeypatch.setattr(sync_worker.sync_queue, "claim", lambda conn, **kw: job)
    monkeypatch.setattr(sync_worker.sync_queue, "lock_lease", lambda conn, **kw: True)
    monkeypatch.setattr(sync_worker.sync_queue, "complete", lambda conn, **kw: True)
    adapter = Adapter()
    assert sync_worker.run_once({"notion": adapter}, connection_factory=database)
    assert adapter.applied[0][2] == ["batch"]
    # One more with RLS: registering the account is committed before anything is applied.
    assert conn.commits == 2 + bool(sync_worker.get_settings().rls_enabled)
    if sync_worker.get_settings().rls_enabled:
        assert adapter.applied[0][1]["user_id"] == "test-owner"
        assert any("set_config('app.auth_subject'" in args[0] and args[1] == ("test-owner",) for args in conn.statements)


def test_worker_rolls_back_when_lease_expires_after_apply(monkeypatch):
    conn = Connection()
    @contextmanager
    def database(): yield conn
    job = {"id": uuid4(), "connected_account_id": uuid4(), "lease_token": uuid4()}
    monkeypatch.setattr(sync_worker.sync_queue, "claim", lambda conn, **kw: job)
    monkeypatch.setattr(sync_worker.sync_queue, "lock_lease", lambda conn, **kw: True)
    monkeypatch.setattr(sync_worker.sync_queue, "complete", lambda conn, **kw: False)
    adapter = Adapter()
    assert sync_worker.run_once({"notion": adapter}, connection_factory=database)
    assert conn.rollbacks == 1
    assert conn.commits == 1 + bool(sync_worker.get_settings().rls_enabled)


def test_empty_adapter_registry_does_not_claim_jobs():
    assert sync_worker.enqueue_due(None, providers=()) == 0


def test_worker_preserves_provider_retry_delay_and_marks_revocation(monkeypatch):
    conn = Connection()
    @contextmanager
    def database(): yield conn
    job = {"id": uuid4(), "connected_account_id": uuid4(), "root_id": uuid4(), "lease_token": uuid4()}
    monkeypatch.setattr(sync_worker.sync_queue, "claim", lambda conn, **kw: job)
    failures = []
    monkeypatch.setattr(sync_worker.sync_queue, "fail", lambda conn, **kw: failures.append(kw) or True)
    class FailingAdapter(Adapter):
        error = RateLimited(25)
        def fetch(self, job): raise self.error
    adapter = FailingAdapter()
    assert sync_worker.run_once({"notion": adapter}, connection_factory=database)
    assert failures[-1]["retry_after"] == 25 and failures[-1]["retryable"] is True
    adapter.error = RevokedAccess()
    assert sync_worker.run_once({"notion": adapter}, connection_factory=database)
    assert failures[-1]["retryable"] is False


@pytest.mark.parametrize("staging", [False, True])
def test_request_connection_releases_the_account_lock_before_the_callers_queries(monkeypatch, staging):
    from types import SimpleNamespace
    from app.core import db

    events = []

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, sql, params=None): events.append(sql)

    class Pooled:
        closed = broken = False
        info = SimpleNamespace(transaction_status=None)
        def cursor(self): return Cursor()
        @contextmanager
        def pipeline(self): yield
        def commit(self): events.append("COMMIT")
        def close(self): pass

    monkeypatch.setattr(db, "_checkout", Pooled)
    monkeypatch.setattr(db, "get_settings", lambda: SimpleNamespace(rls_enabled=True, database_api_url="x",
        is_staging=staging, self_hosted_auth=False, permits_staging_subject=lambda subject: False))
    monkeypatch.setattr(db, "_authorize_hosted_subject", lambda cur, subject, settings: cur.execute("AUTHORIZE"))
    token = db.set_auth_subject("subject")
    try:
        with db.get_connection():
            events.append("CALLER")
    finally:
        db.reset_auth_subject(token)
    locked = events.index("AUTHORIZE" if staging else "SELECT register_current_app_user()")
    assert events[locked + 1] == "COMMIT"
    again = ["SELECT set_config('app.auth_subject', %s, true)"]
    if staging:
        again.append("SELECT set_config('contexo.extraction_mode', 'scoped', true)")
    assert events[locked + 2:] == again + ["CALLER", "COMMIT"]
