"""Event-driven dispatch without a database."""

import asyncio
import logging
import threading
import time
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import Settings
from app.core.logging import configure_logging
from app.services import coordinator, scoped_extraction, space_events, sync_suggestions, wakeup

TOKEN = "t" * 32


def eventually(check, seconds=3):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.01)


def test_polling_stays_the_default():
    settings = Settings(_env_file=None)
    assert settings.worker_dispatch_mode == "poll"
    assert settings.worker_recovery_seconds == 600
    assert settings.sync_background_checks_enabled is True


def test_duplicate_wakes_never_create_a_second_loop_and_the_queue_is_drained():
    jobs, done, running, peak = list(range(5)), [], [], []

    def step():
        if not jobs:
            return False
        running.append(1)
        peak.append(len(running))
        time.sleep(0.02)
        done.append(jobs.pop())
        running.pop()
        return True

    drainer = wakeup.Drainer(step).start()
    for _ in range(100):
        drainer.wake()
    eventually(lambda: len(done) == 5)
    drainer.stop()
    assert max(peak) == 1


def test_job_arriving_while_going_idle_is_not_missed():
    jobs, done, injected = [], [], []
    drainer = None

    def step():
        if not jobs:
            return False
        done.append(jobs.pop())
        return True

    def going_idle():
        if not injected:  # after the last empty claim, before the thread blocks
            injected.append(True)
            jobs.append("late")
            drainer.wake()

    drainer = wakeup.Drainer(step, going_idle)
    drainer.start()
    eventually(lambda: done == ["late"])
    drainer.stop()


def test_missed_wake_up_is_recovered_by_the_timer():
    jobs, done = [], []

    def step():
        if not jobs:
            return False
        done.append(jobs.pop())
        return True

    drainer = wakeup.Drainer(step, fallback=0.05).start()
    time.sleep(0.02)
    jobs.append(1)  # no wake()
    eventually(lambda: done == [1])
    drainer.stop()


def test_idle_drainer_runs_no_queries():
    calls = []
    drainer = wakeup.Drainer(lambda: calls.append(1) and False).start()
    eventually(lambda: calls)
    time.sleep(0.2)
    drainer.stop()
    assert len(calls) == 1


def test_work_that_cannot_be_taken_backs_off_instead_of_spinning():
    drainer = wakeup.Drainer(lambda: False, lambda: 0, fallback=600)
    assert [drainer.drain() for _ in range(6)] == [3, 6, 12, 30, 60, 600]


def test_failures_are_retried_a_bounded_number_of_times():
    def broken():
        raise RuntimeError

    drainer = wakeup.Drainer(broken)
    assert [drainer.drain() for _ in range(6)] == [3, 6, 12, 30, 60, None]


def client_returning(*statuses):
    seen = []

    def handler(request):
        status = statuses[min(len(seen), len(statuses) - 1)]
        seen.append(request.method)
        if status is None:
            raise httpx.ConnectError("asleep", request=request)
        return httpx.Response(status)

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_wake_up_survives_a_cold_start_and_gives_up_eventually():
    client, seen = client_returning(None, 502, 202)
    assert wakeup.Waker("http://worker/wake", TOKEN, delays=(0, 0, 0), client=client).send()
    assert len(seen) == 3
    client, seen = client_returning(502)
    assert not wakeup.Waker("http://worker/wake", TOKEN, delays=(0, 0, 0), client=client).send()
    assert len(seen) == 3


def test_wake_listener_requires_the_token():
    woken = []
    server = wakeup.serve_wake("127.0.0.1", 0, TOKEN, lambda: woken.append(1))
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert httpx.post(url + "/wake").status_code == 401
        assert httpx.post(url + "/wake", headers={"Authorization": "Bearer " + "x" * 32}).status_code == 401
        assert not woken
        assert httpx.post(url + "/wake", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 202
        assert httpx.get(url + "/health").status_code == 200
        assert woken == [1]
    finally:
        server.shutdown()
        server.server_close()


def test_short_wake_token_is_refused():
    with pytest.raises(ValueError):
        wakeup.require_token("short")


@pytest.mark.parametrize(("due", "statuses", "claimed"), [
    (None, (200,), False),        # empty queue: the processor is not woken
    (30.0, (200,), False),        # retry not yet due
    (0.0, (409,), False),         # processor busy
    (0.0, (None, 502, 200), True),  # cold start, then ready
])
def test_dispatcher_claims_only_when_due_and_the_processor_is_ready(monkeypatch, due, statuses, claimed):
    claims = []
    client, seen = client_returning(*statuses)
    monkeypatch.setattr(wakeup, "seconds_until_due", lambda *_: due)
    monkeypatch.setattr(wakeup, "WAKE_DELAYS", (0, 0, 0))
    monkeypatch.setattr(scoped_extraction, "dispatch_once", lambda *_: claims.append(1) or True)
    monkeypatch.setattr(scoped_extraction.processor_ready, "__defaults__", ((0, 0, 0), lambda _: None))
    assert scoped_extraction.dispatch_when_ready("dsn", "login", "https://processor", client) is claimed
    assert len(claims) == int(claimed)
    if due is None or due > 0:
        assert not seen


def test_dispatcher_never_claims_while_the_processor_is_unreachable(monkeypatch):
    client, _ = client_returning(None)
    monkeypatch.setattr(wakeup, "seconds_until_due", lambda *_: 0.0)
    monkeypatch.setattr(scoped_extraction.processor_ready, "__defaults__", ((0, 0), lambda _: None))
    monkeypatch.setattr(scoped_extraction, "claim", lambda *_: pytest.fail("claimed"))
    with pytest.raises(scoped_extraction.ProcessorUnavailable):
        scoped_extraction.dispatch_when_ready("dsn", "login", "https://processor", client)


def coordinator_with(dues):
    settings = SimpleNamespace(worker_recovery_seconds=600, worker_wake_token=TOKEN,
                               dispatcher_wake_url="http://d/wake", derivation_wake_url="http://i/wake")
    subject = coordinator.Coordinator(settings, due=lambda name: dues[name], health=list)
    woken = []
    for name, waker in subject.wakers.items():
        waker.wake = lambda name=name: woken.append(name)
    return subject, woken


def test_recovery_wakes_only_workers_with_due_jobs():
    subject, woken = coordinator_with({"extraction_next_due": None, "derivation_next_due": 0.0})
    subject.step()
    assert woken == ["derivation_next_due"]
    assert subject.next_due == 0.0

    subject, woken = coordinator_with({"extraction_next_due": 90.0, "derivation_next_due": None})
    subject.step()
    assert woken == [] and subject.next_due == 90.0


def test_without_the_migration_recovery_wakes_both():
    subject, woken = coordinator_with(
        {"extraction_next_due": wakeup.UNKNOWN, "derivation_next_due": wakeup.UNKNOWN})
    subject.step()
    assert len(woken) == 2 and subject.next_due == pytest.approx(600, abs=1)


@pytest.mark.parametrize("enabled", [True, False])
def test_background_sync_checks_can_be_turned_off_without_stopping_import_scans(enabled):
    settings = SimpleNamespace(worker_recovery_seconds=600, worker_wake_token=TOKEN, dispatcher_wake_url=None,
                               derivation_wake_url=None, sync_background_checks_enabled=enabled)
    scans = []
    subject = coordinator.Coordinator(settings, scan_imports=lambda: scans.append(1), health=list)
    subject.step()
    assert (subject.sync is not None) is enabled
    assert scans == [1]


def test_only_write_requests_nudge(monkeypatch):
    nudges = []
    monkeypatch.setattr(coordinator, "nudge", lambda: nudges.append(1))

    async def app(scope, receive, send):
        pass

    async def run():
        for method in ("GET", "HEAD", "OPTIONS", "POST", "DELETE"):
            await coordinator.NudgeAfterWrites(app)({"type": "http", "method": method}, None, None)

    asyncio.run(run())
    assert len(nudges) == 2


def test_on_demand_listener_holds_no_connection_without_streams(monkeypatch):
    connected = threading.Event()

    class Connection:
        def __enter__(self):
            connected.set()
            return self

        def __exit__(self, *_):
            connected.clear()

        def execute(self, *_):
            pass

        def notifies(self, timeout):
            time.sleep(0.01)
            return []

    monkeypatch.setattr(space_events.psycopg, "connect", lambda *_, **__: Connection())

    async def run():
        stopped = space_events.start_listener("dsn", on_demand=True)
        try:
            await asyncio.sleep(0.1)
            assert not connected.is_set()
            subscription = space_events.subscribe("space")
            await asyncio.wait_for(subscription.queue.get(), timeout=3)  # catch-up after connecting
            assert connected.is_set()
            space_events.unsubscribe(subscription)
            await asyncio.to_thread(eventually, lambda: not connected.is_set())
        finally:
            stopped.set()

    asyncio.run(run())


def test_sync_intervals_are_unchanged(monkeypatch):
    assert (sync_suggestions.DRIVE_EVERY, sync_suggestions.NOTION_EVERY) == (1800, 3600)
    now = time.monotonic()
    monkeypatch.setattr(sync_suggestions, "_last_run",
                        {("u", "google_drive"): now, ("u", "notion"): now})
    assert sync_suggestions.seconds_until_next_check() == pytest.approx(1800, abs=2)


def test_a_burst_of_wake_ups_is_debounced_without_losing_the_last_one():
    jobs, done, passes = [], [], []

    def step():
        if not jobs:
            passes.append(time.monotonic())
            return False
        done.append(jobs.pop())
        return True

    drainer = wakeup.Drainer(step, min_gap=0.2)
    drainer.start()
    eventually(lambda: passes)
    for number in range(20):
        jobs.append(number)
        drainer.wake()
        time.sleep(0.005)
    eventually(lambda: len(done) == 20)
    time.sleep(0.3)
    drainer.stop()
    assert len(passes) <= 4


@pytest.mark.parametrize("url", ["http://[not-a-host/wake", "http://worker:notaport/wake"])
def test_a_bad_wake_url_is_reported_not_fatal(url):
    assert wakeup.Waker(url, TOKEN, delays=(0,)).send() is False


def test_repeated_wake_failures_are_counted_alerted_and_show_no_secret(monkeypatch):
    events = []
    monkeypatch.setattr(wakeup, "alert", lambda event, **fields: events.append((event, fields)))
    client, _ = client_returning(401)
    waker = wakeup.Waker("http://user:pw@worker:8081/wake?k=v", TOKEN, delays=(0,), client=client)
    for _ in range(3):
        waker.send()
    assert [event for event, _ in events] == ["worker_wake_failing"]
    assert events[0][1] == {"message": "Wake-up not delivered", "target": "worker:8081",
                            "reason": "HTTP 401", "consecutive_failures": 3}


def test_alert_webhook_is_rate_limited_and_never_raises(monkeypatch):
    posts = []

    def post(url, **kwargs):
        posts.append(kwargs["json"]["text"])
        if len(posts) == 1:
            raise httpx.ConnectError("down")
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(wakeup, "get_settings", lambda: SimpleNamespace(worker_alert_webhook_url="https://hook"))
    monkeypatch.setattr(wakeup.httpx, "post", post)
    monkeypatch.setattr(wakeup, "_alerted", {})
    wakeup.alert("job_queue_stalled_extraction", waiting=2)
    wakeup.alert("job_queue_stalled_extraction", waiting=3)  # the first was not delivered, so this is sent
    wakeup.alert("job_queue_stalled_extraction", waiting=4)  # within the hour of a delivered one
    assert [text.rsplit("=", 1)[1] for text in posts] == ["2", "3"]


@pytest.mark.parametrize("url", ["worker:8081/wake", "http://worker:8081", "ftp://worker/wake"])
def test_a_malformed_wake_url_is_reported_at_start(monkeypatch, url):
    events = []
    monkeypatch.setattr(wakeup, "LOG", SimpleNamespace(error=lambda event, **_: events.append(event)))
    wakeup.Waker(url, TOKEN)
    assert events == ["worker_wake_url_invalid"]


def test_logging_setup_keeps_request_urls_out_of_the_logs():
    """The alert webhook URL is a secret; httpx would otherwise log it at INFO."""
    configure_logging(debug=True)
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
