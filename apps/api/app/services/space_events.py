"""Coalesced notifications for live Space extraction status."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from threading import Event, Lock, Thread

import psycopg

from app.core.logging import get_logger


@dataclass(eq=False)
class Subscription:
    space_id: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[None]


_lock = Lock()
_subscribers: dict[str, set[Subscription]] = {}
_wanted = Event()  # set while any stream is open


def subscribe(space_id: str) -> Subscription:
    subscription = Subscription(
        space_id=space_id,
        loop=asyncio.get_running_loop(),
        queue=asyncio.Queue(maxsize=1),
    )
    with _lock:
        _subscribers.setdefault(space_id, set()).add(subscription)
        _wanted.set()
    return subscription


def unsubscribe(subscription: Subscription) -> None:
    with _lock:
        listeners = _subscribers.get(subscription.space_id)
        if listeners is None:
            return
        listeners.discard(subscription)
        if not listeners:
            _subscribers.pop(subscription.space_id, None)
        if not _subscribers:
            _wanted.clear()


def _signal(queue: asyncio.Queue[None]) -> None:
    if queue.empty():
        try:
            queue.put_nowait(None)
        except asyncio.QueueFull:
            pass


def publish(space_id: str) -> None:
    """Wake subscribers after a committed status or membership change.

    Notifications are coalesced. The stream handler reads the latest state from
    Neon, so intermediate progress ticks can be collapsed without losing state.
    """
    with _lock:
        listeners = tuple(_subscribers.get(space_id, ()))
    for subscription in listeners:
        try:
            subscription.loop.call_soon_threadsafe(_signal, subscription.queue)
        except RuntimeError:
            # The request loop was shut down while this notification was queued.
            unsubscribe(subscription)


def publish_many(space_ids: set[str] | list[str]) -> None:
    for space_id in set(space_ids):
        publish(space_id)


def start_listener(database_url: str, *, on_demand: bool = False) -> Event:
    """Bridge committed worker updates to existing, authorized SSE streams."""
    logger = get_logger(__name__)
    stopped = Event()

    def listen() -> None:
        while not stopped.is_set():
            # On demand, hold no database connection while nobody is watching.
            if on_demand and not _wanted.wait(1):
                continue
            try:
                with psycopg.connect(database_url, autocommit=True, connect_timeout=10) as conn:
                    conn.execute("LISTEN contexo_extraction_changed")
                    _publish_to_active_spaces()
                    while not stopped.is_set() and (not on_demand or _wanted.is_set()):
                        for _ in conn.notifies(timeout=1):
                            _publish_to_active_spaces()
            except psycopg.Error as exc:
                logger.warning("extraction_events_disconnected", error_type=type(exc).__name__)
                stopped.wait(3)

    Thread(target=listen, name="space-extraction-notifications", daemon=True).start()
    return stopped


def _publish_to_active_spaces() -> None:
    # The notification carries no tenant data. Each stream reads with its own auth.
    with _lock:
        space_ids = list(_subscribers)
    publish_many(space_ids)
