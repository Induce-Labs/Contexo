from types import SimpleNamespace
from contextlib import nullcontext
from unittest.mock import Mock

import psycopg
import pytest

from app.core import db
from app.core.config import Settings
from app.core.errors import ForbiddenError


class FakeConn:
    def __init__(self):
        self.closed = False; self.broken = False; self.commits = 0; self.rollbacks = 0
        self.info = SimpleNamespace(transaction_status=psycopg.pq.TransactionStatus.IDLE)
    def commit(self): self.commits += 1
    def rollback(self): self.rollbacks += 1
    def close(self): self.closed = True
    def cursor(self): return self
    def pipeline(self): return nullcontext()
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def execute(self, *args): pass


def test_connections_are_reused_and_errors_roll_back(monkeypatch):
    made = []
    monkeypatch.setattr(db, '_idle', [])
    monkeypatch.setattr(db, '_connect', lambda: made.append(FakeConn()) or made[-1])
    with db.get_connection() as first: pass
    with db.get_connection() as second: pass
    assert first is second and len(made) == 1 and first.commits == 2
    with pytest.raises(ValueError):
        with db.get_connection() as conn: raise ValueError()
    assert conn.rollbacks == 1 and db._idle  # still reusable after a clean rollback
    db._idle[0][0].broken = True
    with db.get_connection() as fresh: pass
    assert fresh is not first and len(made) == 2  # broken connections are discarded


@pytest.mark.parametrize("subject,allowed,exception",[
    ("approved-existing",True,True),
    ("synthetic",False,False),
    ("another-existing",False,None),
])
def test_staging_owner_cutoff_allows_only_explicit_existing_owner(monkeypatch,subject,allowed,exception):
    settings = Settings(_env_file=None,ENVIRONMENT="staging",RLS_ENABLED=True,DATABASE_API_URL="restricted",
                        STAGING_TEST_SUBJECTS="synthetic",STAGING_EXISTING_OWNER_SUBJECTS="approved-existing",
                        STAGING_OWNER_CREATED_AFTER="2026-12-01T00:00:00Z")
    conn = FakeConn()
    conn.execute = Mock()
    conn.fetchone = Mock(return_value=(1,) if allowed else None)
    monkeypatch.setattr(db,"get_settings",lambda:settings)
    monkeypatch.setattr(db,"_checkout",lambda:conn)
    monkeypatch.setattr(db,"_idle",[])
    context = db.set_auth_subject(subject)
    try:
        if allowed:
            with db.get_connection() as checked:
                assert checked is conn
        else:
            with pytest.raises(ForbiddenError), db.get_connection():
                pytest.fail("An unapproved existing owner passed staging authorization")
        owner_checks = [call.args[1] for call in conn.execute.call_args_list if "created_at" in call.args[0]]
        assert owner_checks == ([] if exception is None else [(subject,settings.staging_owner_created_after,exception)])
    finally:
        db.reset_auth_subject(context)


def test_staging_existing_owner_setting_is_ignored_outside_staging():
    settings = Settings(_env_file=None,ENVIRONMENT="production",STAGING_EXISTING_OWNER_SUBJECTS="approved-existing")
    assert settings.staging_existing_owners == set()


def test_subject_is_set_without_rls_for_owner_checking_functions(monkeypatch):
    conn = FakeConn()
    conn.execute = Mock()
    monkeypatch.setattr(db,"get_settings",lambda:Settings(_env_file=None,RLS_ENABLED=False))
    monkeypatch.setattr(db,"_checkout",lambda:conn)
    monkeypatch.setattr(db,"_idle",[])  # or the fake is returned to the real pool
    context = db.set_auth_subject("user-1")
    try:
        with db.get_connection(): pass
    finally:
        db.reset_auth_subject(context)
    assert [call.args for call in conn.execute.call_args_list] == [("SELECT set_config('app.auth_subject', %s, true)", ("user-1",))]
