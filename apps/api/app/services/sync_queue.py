"""Durable provider sync jobs. Callers commit each operation promptly.

Job leases are fencing tokens: a worker must check its lease in the same
transaction that commits sync changes. No provider work runs in this module.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import psycopg

_MAX_ATTEMPTS = 8
_MAX_RETRY_SECONDS = 3600


def enqueue(conn: psycopg.Connection, *, root_id: UUID, user_id: str) -> bool:
    """Queue a root once; a notification during a running job queues a follow-up."""
    with conn.cursor() as cur:
        cur.execute("""SELECT c.id FROM connected_accounts c
                       JOIN provider_sync_roots r ON r.connected_account_id=c.id
                       WHERE r.id=%s AND c.user_id=%s AND c.status='connected'
                         AND r.status IN ('pending','active','error') FOR UPDATE OF c""", (root_id, user_id))
        account = cur.fetchone()
        if not account:
            return False
        cur.execute("""INSERT INTO provider_sync_jobs(connected_account_id,root_id)
                       VALUES (%s,%s) ON CONFLICT (root_id) WHERE status='pending' DO NOTHING
                       RETURNING id""", (account["id"], root_id))
        return cur.fetchone() is not None


def claim(conn: psycopg.Connection, *, lease_seconds: int = 300, providers: tuple[str, ...] | None = None) -> dict | None:
    """Claim one ready or expired job, serializing all jobs for its account."""
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    if providers is not None and not providers:
        return None
    with conn.cursor() as cur:
        cur.execute("""SELECT c.id FROM connected_accounts c
                       WHERE c.status='connected'
                         AND (%s::text[] IS NULL OR c.provider = ANY(%s::text[]))
                         AND NOT EXISTS (SELECT 1 FROM provider_sync_jobs j
                                         WHERE j.connected_account_id=c.id AND j.status='running'
                                           AND j.lease_expires_at > clock_timestamp())
                         AND EXISTS (SELECT 1 FROM provider_sync_jobs j
                                     JOIN provider_sync_roots r ON r.id=j.root_id
                                     WHERE j.connected_account_id=c.id
                                       AND ((j.status='pending' AND j.available_at <= clock_timestamp()
                                             AND r.status IN ('pending','active','error'))
                                         OR (j.status='running' AND j.lease_expires_at <= clock_timestamp())))
                       ORDER BY c.id FOR UPDATE OF c SKIP LOCKED LIMIT 1""", (list(providers) if providers is not None else None, list(providers) if providers is not None else None))
        account = cur.fetchone()
        if not account:
            return None
        # Expired jobs must be reclaimed before pending jobs because only one
        # running job is allowed per account.
        cur.execute("""SELECT j.id,j.attempts,r.status AS root_status FROM provider_sync_jobs j
                       JOIN provider_sync_roots r ON r.id=j.root_id
                       WHERE j.connected_account_id=%s
                         AND ((j.status='running' AND j.lease_expires_at <= clock_timestamp())
                           OR (j.status='pending' AND j.available_at <= clock_timestamp()
                               AND r.status IN ('pending','active','error')))
                       ORDER BY CASE WHEN j.status='running' THEN 0 ELSE 1 END,j.available_at,j.created_at
                       LIMIT 1 FOR UPDATE OF j""", (account["id"],))
        job = cur.fetchone()
        if not job:
            return None
        if job["attempts"] >= _MAX_ATTEMPTS or job["root_status"] not in ("pending", "active", "error"):
            cur.execute("""UPDATE provider_sync_jobs SET status='dead',lease_token=NULL,lease_expires_at=NULL,
                           last_error=%s,updated_at=now() WHERE id=%s""",
                        ("retry_limit_reached" if job["attempts"] >= _MAX_ATTEMPTS else "sync_inactive", job["id"]))
            return None
        token = uuid4()
        cur.execute("""UPDATE provider_sync_jobs SET status='running',attempts=attempts+1,
                       lease_token=%s,lease_expires_at=clock_timestamp()+(%s * interval '1 second'),updated_at=now()
                       WHERE id=%s RETURNING id,connected_account_id,root_id,attempts,lease_token,lease_expires_at""",
                    (token, lease_seconds, job["id"]))
        return cur.fetchone()


def lock_lease(conn: psycopg.Connection, *, job_id: UUID, lease_token: UUID) -> bool:
    """Fence writes against lease expiry, disconnect, and stopped roots."""
    with conn.cursor() as cur:
        # Lock the account first, matching enqueue/claim/fail and disconnect.
        cur.execute("""SELECT c.id FROM connected_accounts c
                       JOIN provider_sync_jobs j ON j.connected_account_id=c.id
                       WHERE j.id=%s AND c.status='connected' FOR UPDATE OF c""", (job_id,))
        if not cur.fetchone():
            return False
        cur.execute("""SELECT j.id FROM provider_sync_jobs j JOIN provider_sync_roots r ON r.id=j.root_id
                       WHERE j.id=%s AND j.status='running' AND r.status IN ('pending','active','error')
                         AND j.lease_token=%s AND j.lease_expires_at > clock_timestamp() FOR UPDATE OF r,j""", (job_id, lease_token))
        return cur.fetchone() is not None


def heartbeat(conn: psycopg.Connection, *, job_id: UUID, lease_token: UUID, lease_seconds: int = 300) -> bool:
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    with conn.cursor() as cur:
        cur.execute("""UPDATE provider_sync_jobs SET lease_expires_at=clock_timestamp()+(%s * interval '1 second'),updated_at=now()
                       WHERE id=%s AND status='running' AND lease_token=%s AND lease_expires_at > clock_timestamp()
                       RETURNING id""", (lease_seconds, job_id, lease_token))
        return cur.fetchone() is not None


def complete(conn: psycopg.Connection, *, job_id: UUID, lease_token: UUID) -> bool:
    with conn.cursor() as cur:
        cur.execute("""UPDATE provider_sync_jobs SET status='completed',lease_token=NULL,lease_expires_at=NULL,updated_at=now()
                       WHERE id=%s AND status='running' AND lease_token=%s AND lease_expires_at > clock_timestamp()
                       RETURNING id""", (job_id, lease_token))
        return cur.fetchone() is not None


def fail(conn: psycopg.Connection, *, job_id: UUID, lease_token: UUID, retryable: bool = True,
         retry_after: int | None = None) -> bool:
    """Retry with backoff or dead-letter; never persist provider error text."""
    with conn.cursor() as cur:
        # Match enqueue/claim lock ordering (account, then job).
        cur.execute("""SELECT c.id FROM connected_accounts c JOIN provider_sync_jobs j ON j.connected_account_id=c.id
                       WHERE j.id=%s FOR UPDATE OF c""", (job_id,))
        if not cur.fetchone():
            return False
        cur.execute("""SELECT id,root_id,attempts FROM provider_sync_jobs WHERE id=%s AND status='running'
                       AND lease_token=%s AND lease_expires_at > clock_timestamp() FOR UPDATE""", (job_id, lease_token))
        job = cur.fetchone()
        if not job:
            return False
        cur.execute("SELECT 1 FROM provider_sync_jobs WHERE root_id=%s AND status='pending'", (job["root_id"],))
        pending = cur.fetchone() is not None
        dead = not retryable or job["attempts"] >= _MAX_ATTEMPTS or pending
        delay = min(_MAX_RETRY_SECONDS, 2 ** min(job["attempts"], 12) * 5)
        if retry_after is not None:
            delay = max(delay, min(86400, max(0, retry_after)))
        cur.execute("""UPDATE provider_sync_jobs SET status=%s,available_at=now()+(%s * interval '1 second'),
                       lease_token=NULL,lease_expires_at=NULL,last_error=%s,updated_at=now() WHERE id=%s""",
                    ("dead" if dead else "pending", delay,
                     "superseded_by_pending" if pending else "sync_failed", job_id))
        return True
