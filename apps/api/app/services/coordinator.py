"""The API's single recovery timer in event mode.

One pass after each write request and at least every WORKER_RECOVERY_SECONDS:
wake only the workers that have due jobs, pick up import jobs, and on the
recovery beat let the sync schedule run. Sharing one beat lets Neon sleep
between passes.
"""

from __future__ import annotations

import time

import psycopg

from app.core.db import get_connection
from app.core.logging import get_logger
from app.services import sync_suggestions, wakeup

LOG = get_logger(__name__)
_current = None
# Write requests arriving together share a pass. Matches the old workers' 3 s idle latency.
MIN_GAP_SECONDS = 3


def nudge():
    """Jobs may have been created. No-op unless the coordinator is running."""
    if _current is not None:
        _current.drainer.wake()


def _due(function):
    # The API's own credential: every deployment has it and migration 082 grants it. The queue-worker
    # credential is absent on staging and belongs to a different role on the live API.
    def run(statement):
        with get_connection() as conn:
            return (conn.execute(statement).fetchone()["due"],)

    due = wakeup.seconds_until_due(run, function)
    if due is wakeup.UNKNOWN:
        LOG.warning("job_due_check_unavailable", function=function)
    return due


def _health():
    """One row per queue, or nothing when migration 082 is not available."""
    try:
        with get_connection() as conn:
            return conn.execute("select * from extraction_lease.queue_health()").fetchall()
    except (psycopg.errors.UndefinedFunction, psycopg.errors.InsufficientPrivilege):
        return []


class Coordinator:
    def __init__(self, settings, *, scan_imports=None, due=_due, health=_health):
        self.recovery = settings.worker_recovery_seconds
        self.scan_imports, self.due, self.health = scan_imports, due, health
        self.stall_seconds = getattr(settings, "worker_stall_seconds", 900)
        self.wakers = {
            "extraction_next_due": wakeup.waker_for(settings.dispatcher_wake_url, settings.worker_wake_token),
            "derivation_next_due": wakeup.waker_for(settings.derivation_wake_url, settings.worker_wake_token),
        }
        if getattr(settings, "is_staging", False) and not all(self.wakers.values()):
            # Failing to start is better than accepting jobs that nothing would be told about.
            raise ValueError("Event mode requires DISPATCHER_WAKE_URL and DERIVATION_WAKE_URL")
        self.sync = None
        if scan_imports:
            self.sync = wakeup.Drainer(
                sync_suggestions.tick_and_wait, sync_suggestions.seconds_until_next_check, name="sync-suggestions")
        self.drainer = wakeup.Drainer(self.step, lambda: self.next_due,
                                      fallback=self.recovery, min_gap=MIN_GAP_SECONDS, name="coordinator")
        self.next_due = self.recovery
        self._beat = None

    def step(self):
        now = time.monotonic()
        if self._beat is None:
            self._beat = now
            self.check_health()
        elif now - self._beat >= self.recovery - 1:
            self._beat = now
            self.check_health()
            if self.sync:
                self.sync.wake()
        waits = [max(1, self._beat + self.recovery - now)]  # writes must not push the beat back
        for function, waker in self.wakers.items():
            if waker is None:
                continue
            due = self.due(function)
            if due is wakeup.UNKNOWN or (due is not None and due <= 0):
                waker.wake()
            if due is not wakeup.UNKNOWN and due is not None:
                waits.append(due)
        if self.scan_imports:
            running = self.scan_imports()
            if running is not None:
                waits.append(running)
        self.next_due = min(waits)
        return False

    def check_health(self):
        """Makes jobs that are not moving visible, whatever the reason wake-ups are not working."""
        for row in self.health():
            fields = {key: row[key] for key in ("queue", "waiting", "running", "expired_leases")}
            fields["oldest_overdue_seconds"] = int(row["oldest_overdue_seconds"] or 0)
            if fields["oldest_overdue_seconds"] >= self.stall_seconds:
                wakeup.alert(f"job_queue_stalled_{row['queue']}", **fields)
            elif fields["waiting"] or fields["expired_leases"]:
                LOG.info("job_queue_health", **fields)

    def start(self):
        global _current
        _current = self
        if self.sync:
            self.sync.start(initial_delay=60)
        self.drainer.start()
        return self

    def stop(self):
        global _current
        _current = None
        self.drainer.stop()
        if self.sync:
            self.sync.stop()
        for waker in self.wakers.values():
            if waker:
                waker.stop()


class NudgeAfterWrites:
    """Every job the API creates comes from a write request; background tasks finish inside the call."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        try:
            await self.app(scope, receive, send)
        finally:
            if scope.get("type") == "http" and scope.get("method") not in {"GET", "HEAD", "OPTIONS"}:
                nudge()
