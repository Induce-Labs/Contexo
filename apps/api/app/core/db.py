"""PostgreSQL connection helpers. Secrets never leave server-side config."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import time
from threading import Lock

import psycopg
from psycopg.rows import dict_row

from app.core.config import get_settings
from app.core.errors import AppError


class DatabaseNotConfiguredError(AppError):
    def __init__(self) -> None:
        super().__init__(
            "DATABASE_URL is not configured",
            code="database_not_configured",
            status_code=503,
        )


def get_database_url() -> str:
    url = get_settings().database_url
    if not url:
        raise DatabaseNotConfiguredError()
    return url


# Opening a TLS connection to Neon costs ~0.5-1s, so finished connections are kept for reuse.
# shortcut: minimal in-process pool; switch to psycopg_pool if we need sizing/health metrics.
_idle: list[tuple[psycopg.Connection, float]] = []
_idle_lock = Lock()
_MAX_IDLE = 10
_MAX_IDLE_SECONDS = 120  # stay well under Neon's idle/suspend timeouts


def _connect() -> psycopg.Connection:
    for attempt in range(3):
        try:
            # prepare_threshold=None: server-side prepared statements are unsafe behind Neon's PgBouncer.
            return psycopg.connect(get_database_url(), row_factory=dict_row, connect_timeout=10, prepare_threshold=None)
        except psycopg.OperationalError:
            if attempt == 2:
                raise
            time.sleep(0.25 * (attempt + 1))
    raise AssertionError("unreachable")


def _checkout() -> psycopg.Connection:
    now = time.monotonic()
    with _idle_lock:
        while _idle:
            conn, released = _idle.pop()
            if not conn.closed and not conn.broken and now - released < _MAX_IDLE_SECONDS:
                return conn
            conn.close()
    return _connect()


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    """Yield a connection. Commits on success, rolls back on error, like `with psycopg.connect()`."""
    conn = _checkout()
    try:
        yield conn
        if not conn.closed:
            conn.commit()
    except BaseException:
        if not conn.closed and not conn.broken:
            try:
                conn.rollback()
            except psycopg.Error:
                conn.close()
        raise
    finally:
        reusable = not conn.closed and not conn.broken and conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        with _idle_lock:
            if reusable and len(_idle) < _MAX_IDLE:
                _idle.append((conn, time.monotonic()))
                conn = None
        if conn is not None:
            conn.close()
