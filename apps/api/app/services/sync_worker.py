"""Lease-fenced execution and polling for provider sync adapters.

Adapters fetch remotely before returning a batch, then apply that batch using
the supplied transaction. They must commit item changes and the new cursor
only through ``apply``; the worker commits the job in that same transaction.
"""

from __future__ import annotations

from typing import Any, Callable, Protocol

import psycopg

from app.core.config import get_settings
from app.core.db import get_worker_connection
from app.integrations.types import RateLimited, RevokedAccess
from app.services import sync_queue


class SyncAdapter(Protocol):
    def fetch(self, job: dict[str, Any]) -> Any: ...
    def apply(self, conn: psycopg.Connection, job: dict[str, Any], batch: Any) -> None: ...


def run_once(adapters: dict[str, SyncAdapter], *, connection_factory: Callable = get_worker_connection,
             lease_seconds: int = 300) -> bool:
    """Run one registered provider's job. Return whether a job was claimed."""
    rls_enabled = get_settings().rls_enabled
    with connection_factory() as conn:
        job = sync_queue.claim(conn, lease_seconds=lease_seconds, providers=tuple(adapters))
        if not job:
            conn.commit()
            return False
        with conn.cursor() as cur:
            cur.execute("SELECT provider,user_id FROM connected_accounts WHERE id=%s", (job["connected_account_id"],))
            account = cur.fetchone()
        conn.commit()
    if not account or account["provider"] not in adapters:
        return True  # The lease expires and can be reclaimed by a registered worker.
    try:
        adapter = adapters[account["provider"]]
        job = {**job, "provider": account["provider"]}
        if rls_enabled:
            if not account.get("user_id"):
                raise RuntimeError("provider sync account is missing its verified owner subject")
            job["user_id"] = account["user_id"]
        batch = adapter.fetch(job)
        with connection_factory() as conn:
            # The trusted sync worker uses the owning provider account's Auth
            # subject for owner-population triggers on any imported saved items.
            if rls_enabled:
                with conn.cursor() as cur:
                    cur.execute("SELECT set_config('app.auth_subject', %s, true)", (account["user_id"],))
                    cur.execute("SELECT register_current_app_user()")
                    # Release the account-row lock before applying, then bind the subject again.
                    conn.commit()
                    cur.execute("SELECT set_config('app.auth_subject', %s, true)", (account["user_id"],))
            if not sync_queue.lock_lease(conn, job_id=job["id"], lease_token=job["lease_token"]):
                conn.rollback()
                return True
            adapter.apply(conn, job, batch)
            if not sync_queue.complete(conn, job_id=job["id"], lease_token=job["lease_token"]):
                conn.rollback()
                return True
            conn.commit()
    except Exception as exc:
        # Provider payloads and exception text can contain credentials or file content.
        with connection_factory() as conn:
            revoked = isinstance(exc, RevokedAccess)
            failed = sync_queue.fail(conn, job_id=job["id"], lease_token=job["lease_token"],
                                     retryable=not revoked,
                                     retry_after=exc.retry_after if isinstance(exc, RateLimited) else None)
            if failed and revoked:
                with conn.cursor() as cur:
                    cur.execute("UPDATE connected_accounts SET status='error',updated_at=now() WHERE id=%s", (job["connected_account_id"],))
                    cur.execute("UPDATE provider_sync_roots SET status='needs_reconnect',last_error='provider_access_revoked',updated_at=now() WHERE id=%s", (job["root_id"],))
            conn.commit()
    return True


def enqueue_due(conn: psycopg.Connection, *, providers: tuple[str, ...], interval_minutes: int = 30,
                limit: int = 100) -> int:
    """Enqueue due roots for polling; only installed adapters are eligible."""
    if not providers:
        return 0
    if interval_minutes < 1 or limit < 1:
        raise ValueError("interval and limit must be positive")
    with conn.cursor() as cur:
        cur.execute("""SELECT r.id,c.user_id FROM provider_sync_roots r
                       JOIN connected_accounts c ON c.id=r.connected_account_id
                       WHERE c.status='connected' AND c.provider=ANY(%s::text[])
                         AND r.status IN ('pending','active','error')
                         AND r.updated_at <= now()-(%s * interval '1 minute')
                       ORDER BY r.updated_at LIMIT %s""", (list(providers), interval_minutes, limit))
        roots = cur.fetchall()
    count = 0
    for root in roots:
        if sync_queue.enqueue(conn, root_id=root["id"], user_id=root["user_id"]):
            count += 1
        with conn.cursor() as cur:
            cur.execute("UPDATE provider_sync_roots SET updated_at=now() WHERE id=%s", (root["id"],))
    return count
