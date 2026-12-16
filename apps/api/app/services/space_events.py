"""Best-effort in-process notifications for live Space extraction status."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from threading import Lock


@dataclass(eq=False)
class Subscription:
    space_id: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[None]


_lock = Lock()
_subscribers: dict[str, set[Subscription]] = {}


def subscribe(space_id: str) -> Subscription:
    subscription = Subscription(
        space_id=space_id,
        loop=asyncio.get_running_loop(),
        queue=asyncio.Queue(maxsize=1),
    )
    with _lock:
        _subscribers.setdefault(space_id, set()).add(subscription)
    return subscription


def unsubscribe(subscription: Subscription) -> None:
    with _lock:
        listeners = _subscribers.get(subscription.space_id)
        if listeners is None:
            return
        listeners.discard(subscription)
        if not listeners:
            _subscribers.pop(subscription.space_id, None)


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
