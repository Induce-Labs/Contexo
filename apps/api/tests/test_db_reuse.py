from types import SimpleNamespace

import psycopg
import pytest

from app.core import db


class FakeConn:
    def __init__(self):
        self.closed = False; self.broken = False; self.commits = 0; self.rollbacks = 0
        self.info = SimpleNamespace(transaction_status=psycopg.pq.TransactionStatus.IDLE)
    def commit(self): self.commits += 1
    def rollback(self): self.rollbacks += 1
    def close(self): self.closed = True
    def cursor(self): return self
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
