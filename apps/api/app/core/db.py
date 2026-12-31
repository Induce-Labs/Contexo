"""PostgreSQL connection helpers. Secrets never leave server-side config."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import time
from threading import Lock
from urllib.parse import urlsplit, unquote

import psycopg
from psycopg.rows import dict_row

from app.core.config import get_settings
from app.core.errors import AppError, ForbiddenError


class DatabaseNotConfiguredError(AppError):
    def __init__(self) -> None:
        super().__init__(
            "DATABASE_URL is not configured",
            code="database_not_configured",
            status_code=503,
        )


def get_database_url() -> str:
    settings = get_settings()
    url = settings.database_api_url if settings.rls_enabled else settings.database_url
    if not url:
        raise DatabaseNotConfiguredError()
    return url


def get_worker_database_url() -> str:
    """Return the dedicated queue-worker credential when row-level security is enabled."""
    settings = get_settings()
    url = settings.database_worker_url if settings.rls_enabled else settings.database_url
    if not url:
        raise DatabaseNotConfiguredError()
    return url


def get_extraction_database_url(role: str) -> str:
    """Return only the explicitly configured extraction credential for this process."""
    settings = get_settings()
    if role not in {"dispatcher", "processor"}:
        raise ValueError("Unknown extraction role")
    url = settings.extraction_dispatcher_database_url if role == "dispatcher" else settings.extraction_processor_database_url
    if not url:
        raise DatabaseNotConfiguredError()
    parsed = urlsplit(url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname or not parsed.username:
        raise DatabaseNotConfiguredError()
    username = unquote(parsed.username)
    for broad_url in (settings.database_url, settings.database_api_url, settings.database_worker_url):
        if broad_url and unquote(urlsplit(broad_url).username or "") == username:
            raise DatabaseNotConfiguredError()
    other = settings.extraction_processor_database_url if role == "dispatcher" else settings.extraction_dispatcher_database_url
    if other and unquote(urlsplit(other).username or "") == username:
        raise DatabaseNotConfiguredError()
    return url


# Opening a TLS connection to Neon costs ~0.5-1s, so finished connections are kept for reuse.
# shortcut: minimal in-process pool; switch to psycopg_pool if we need sizing/health metrics.
_idle: list[tuple[psycopg.Connection, float]] = []
_idle_lock = Lock()
_MAX_IDLE = 10
_MAX_IDLE_SECONDS = 120  # stay well under Neon's idle/suspend timeouts
_auth_subject: ContextVar[str | None] = ContextVar("contexo_auth_subject", default=None)


def set_auth_subject(subject: str | None):
    """Set the already-verified Neon Auth subject for this request context."""
    return _auth_subject.set(subject)


def reset_auth_subject(token) -> None:
    _auth_subject.reset(token)


def bind_provider_callback_subject(conn: psycopg.Connection, subject: str) -> None:
    """Restore transaction-local RLS identity from a consumed OAuth state."""
    settings = get_settings()
    if not settings.rls_enabled:
        return
    with conn.cursor() as cur:
        cur.execute("SELECT set_config('app.auth_subject', %s, true)", (subject,))
        if settings.is_staging:
            _authorize_hosted_subject(cur,subject,settings)


def _authorize_hosted_subject(cur,subject,settings) -> None:
    if settings.self_hosted_auth:
        cur.execute("SELECT public.authorize_self_hosted_account(%s, %s) AS owner_id",
                    (settings.staging_owner_created_after, subject in settings.staging_existing_owners))
        if not cur.fetchone()["owner_id"]:
            raise ForbiddenError()
    elif not settings.permits_staging_subject(subject):
        if not settings.hosted_new_accounts:
            raise ForbiddenError()
        cur.execute("SELECT public.authorize_verified_hosted_account(%s) AS owner_id",
                    (settings.staging_owner_created_after,))
        if not cur.fetchone()["owner_id"]:
            raise ForbiddenError()
    else:
        cur.execute("""SELECT 1 FROM public.app_users WHERE auth_subject=%s
                       AND deleted_at IS NULL AND (created_at>%s OR %s)""",
                    (subject, settings.staging_owner_created_after, subject in settings.staging_existing_owners))
        if not cur.fetchone():
            raise ForbiddenError()
    cur.execute("SELECT set_config('contexo.extraction_mode', 'scoped', true)")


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


@contextmanager
def get_worker_connection() -> Iterator[psycopg.Connection]:
    """Open a non-tenant connection for trusted background work.

    When RLS is enabled this uses the separately provisioned worker credential.
    It is intentionally not pooled with request connections and never inherits
    a request's auth-subject context.
    """
    settings = get_settings()
    url = get_worker_database_url()
    if settings.rls_enabled and not settings.database_worker_url:
        raise DatabaseNotConfiguredError()
    conn = psycopg.connect(url, row_factory=dict_row, connect_timeout=10, prepare_threshold=None)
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
        if not conn.closed:
            conn.close()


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
        subject = _auth_subject.get()
        settings = get_settings()
        if settings.rls_enabled:
            if not settings.database_api_url:
                raise DatabaseNotConfiguredError()
            with conn.cursor() as cur:
                if subject:
                    # Keep the subject and authorization operations ordered in
                    # the same transaction before allowing caller queries.
                    with conn.pipeline():
                        cur.execute("SELECT set_config('app.auth_subject', %s, true)", (subject,))
                        if settings.is_staging:
                            if settings.permits_staging_subject(subject) and not settings.self_hosted_auth:
                                cur.execute("SELECT register_current_app_user()")
                            _authorize_hosted_subject(cur,subject,settings)
                        else:
                            cur.execute("SELECT register_current_app_user()")
                        # Both of those lock the account row, and workers need it for foreign-key checks.
                        # Holding it for the whole request deadlocks against them, so commit now and bind
                        # the subject again: these settings last only for one transaction.
                        conn.commit()
                        cur.execute("SELECT set_config('app.auth_subject', %s, true)", (subject,))
                        if settings.is_staging:
                            cur.execute("SELECT set_config('contexo.extraction_mode', 'scoped', true)")
        elif subject:
            # No RLS locally, but owner-checking functions (e.g. record_verified_uploaded_input for uploads) still read it.
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('app.auth_subject', %s, true)", (subject,))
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
