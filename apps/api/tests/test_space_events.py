import asyncio
from concurrent.futures import ThreadPoolExecutor

from app.services import space_events


def test_notifications_from_worker_threads_are_coalesced_and_unsubscribed() -> None:
    async def exercise() -> None:
        subscription = space_events.subscribe("space-1")
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                await asyncio.get_running_loop().run_in_executor(
                    executor, lambda: space_events.publish_many(["space-1", "space-1"])
                )
            await asyncio.wait_for(subscription.queue.get(), timeout=1)
            assert subscription.queue.empty()

            space_events.unsubscribe(subscription)
            space_events.publish("space-1")
            await asyncio.sleep(0)
            assert subscription.queue.empty()
        finally:
            space_events.unsubscribe(subscription)

    asyncio.run(exercise())
