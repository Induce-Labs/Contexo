"""Event-driven job dispatch (WORKER_DISPATCH_MODE=event).

The job tables stay the durable record of work. A wake-up is only a hint: losing
one delays a job until the API's recovery pass, it never loses the job.
"""

from __future__ import annotations

import hmac
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Lock, Thread
from urllib.parse import urlsplit

import httpx
import psycopg

from app.core.config import get_settings
from app.core.logging import get_logger

LOG = get_logger(__name__)
ALERT_AFTER_FAILURES = 3  # undelivered wake-ups in a row
ALERT_EVERY_SECONDS = 3600
# Long enough to ride out a Railway cold start, then give up and leave it to recovery.
WAKE_DELAYS = (0, 1, 2, 4, 8, 16)
RETRY_DELAYS = (3, 6, 12, 30, 60)
UNKNOWN = object()  # the due-time functions (migration 082) are not available
_alerted: dict[str, float] = {}


def alert(event, **fields):
    """Log at error level and, at most hourly per event, post to the optional webhook."""
    LOG.error(event, **fields)
    try:
        url = get_settings().worker_alert_webhook_url
        now = time.monotonic()
        if not url or now - _alerted.get(event, -ALERT_EVERY_SECONDS) < ALERT_EVERY_SECONDS:
            return
        text = f"Contexo {event}: " + ", ".join(f"{key}={value}" for key, value in fields.items())
        httpx.post(url, json={"text": text, "content": text}, timeout=10, trust_env=False).raise_for_status()
        _alerted[event] = now  # only a delivered alert silences the next hour
    except Exception as exc:  # alerting must never break dispatch; the URL itself is secret
        LOG.warning("alert_not_sent", reason=type(exc).__name__)


class Drainer:
    """One thread that runs `step` until it finds no work, then blocks.

    Any number of wake() calls set one flag, so there is never a second loop. The
    flag is cleared before draining, so work announced during a drain (including
    just as it goes idle) causes another pass.
    """

    def __init__(self, step, next_due=lambda: None, *, fallback=None, min_gap=0, name="drainer"):
        self._step, self._next_due, self._fallback, self.name = step, next_due, fallback, name
        self._min_gap, self._last_pass = min_gap, None
        self._wake, self._stopped = Event(), Event()
        self._failures = self._stalls = 0

    def wake(self):
        self._wake.set()

    def stop(self):
        self._stopped.set()
        self._wake.set()

    def drain(self):
        """One pass. Returns how long to wait for a wake-up (None: indefinitely)."""
        try:
            while not self._stopped.is_set() and self._step():
                self._stalls = 0
            due = self._next_due()
        except Exception as exc:
            LOG.warning("worker_pass_failed", worker=self.name, reason=type(exc).__name__)
            self._failures += 1
            return RETRY_DELAYS[self._failures - 1] if self._failures <= len(RETRY_DELAYS) else self._fallback
        self._failures = 0
        if due is None or due is UNKNOWN:
            self._stalls = 0
            return self._fallback
        if due > 0:
            self._stalls = 0
            return due
        # Work is due but this pass could not take it: back off instead of spinning.
        self._stalls += 1
        return RETRY_DELAYS[self._stalls - 1] if self._stalls <= len(RETRY_DELAYS) else self._fallback

    def run(self, initial_delay=0):
        timeout = initial_delay
        while True:
            self._wake.wait(timeout)
            if self._stopped.is_set():
                return
            # Debounce: a burst of wake-ups becomes one pass at once and one after the gap. The flag
            # is cleared after the pause, so everything announced during it is covered by that pass.
            if self._last_pass is not None:
                pause = self._last_pass + self._min_gap - time.monotonic()
                if pause > 0 and self._stopped.wait(pause):
                    return
            self._wake.clear()
            timeout = self.drain()
            self._last_pass = time.monotonic()

    def start(self, initial_delay=0):
        Thread(target=self.run, args=(initial_delay,), name=self.name, daemon=True).start()
        return self


class Waker:
    """Sends coalesced, authenticated wake-ups to one worker without blocking the caller."""

    def __init__(self, url, token, *, delays=WAKE_DELAYS, client=None):
        self.url, self._token, self._delays, self._client = url, token, delays, client
        self._pending, self._stopped, self._lock = Event(), Event(), Lock()
        self._thread = None
        self.failures = 0
        if not self._url_looks_right():
            LOG.error("worker_wake_url_invalid", target=self.target,
                      message="Expected http(s)://host:port/wake")

    def _url_looks_right(self):
        try:
            parsed = urlsplit(self.url)
            parsed.port  # raises on a non-numeric port
            return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and parsed.path == "/wake"
        except ValueError:
            return False

    @property
    def target(self):
        """Host and port only: enough to spot a wrong URL, without paths or credentials."""
        try:
            parsed = urlsplit(self.url)
            return f"{parsed.hostname}:{parsed.port}"
        except ValueError:
            return "unreadable URL"

    def wake(self):
        with self._lock:
            self._pending.set()
            if self._thread is None:
                self._thread = Thread(target=self._run, name="waker", daemon=True)
                self._thread.start()

    def stop(self):
        self._stopped.set()
        self._pending.set()

    def _run(self):
        while True:
            self._pending.wait()
            if self._stopped.is_set():
                return
            self._pending.clear()
            self.send()

    def send(self):
        last = None
        for delay in self._delays:
            if self._stopped.wait(delay):
                return False
            try:
                headers = {"Authorization": f"Bearer {self._token}"}
                if self._client:
                    response = self._client.post(self.url, headers=headers, timeout=10)
                else:  # never route the token through an environment proxy
                    response = httpx.post(self.url, headers=headers, timeout=10, trust_env=False)
                response.raise_for_status()
                if self.failures:
                    LOG.info("worker_wake_recovered", target=self.target, after_failures=self.failures)
                    self.failures = 0
                return True
            except httpx.HTTPStatusError as exc:
                last = f"HTTP {exc.response.status_code}"
            except Exception as exc:  # a malformed URL must not kill the sender thread
                last = type(exc).__name__
        # Jobs stay pending. If this repeats, the URL, token or network is wrong.
        self.failures += 1
        fields = {"target": self.target, "reason": last, "consecutive_failures": self.failures}
        if self.failures < ALERT_AFTER_FAILURES:
            LOG.error("worker_wake_failed", message="Wake-up not delivered", **fields)
        else:
            alert("worker_wake_failing", message="Wake-up not delivered", **fields)
        return False


def require_token(token):
    if not token or len(token) < 32:
        raise ValueError("WORKER_WAKE_TOKEN must be at least 32 characters")
    return token


def waker_for(url, token):
    return Waker(url, require_token(token)) if url else None


def serve_wake(host, port, token, on_wake):
    """Private listener: POST /wake with the shared token. Bind it to private networking only."""
    expected = f"Bearer {require_token(token)}".encode()

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *_args):
            pass

        def _reply(self, status):
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            self._reply(200 if self.path == "/health" else 404)

        def do_POST(self):
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode("utf-8", "replace"), expected):
                self._reply(401)
            elif self.path != "/wake":
                self._reply(404)
            else:
                on_wake()
                self._reply(202)

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        address_family = socket.AF_INET6 if ":" in host else socket.AF_INET

        def server_bind(self):
            if self.address_family == socket.AF_INET6:  # also accept IPv4
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            super().server_bind()

    server = Server((host, port), Handler)
    Thread(target=server.serve_forever, name="wake-listener", daemon=True).start()
    return server


def seconds_until_due(run_query, function):
    """Seconds until the next job can be claimed, None if the queue is empty."""
    try:
        row = run_query(f"select extraction_lease.{function}() as due")
    except (psycopg.errors.UndefinedFunction, psycopg.errors.InsufficientPrivilege):
        return UNKNOWN
    return row[0]
