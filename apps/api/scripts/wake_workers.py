"""Manual recovery: wake the event-mode workers and show the queues.

Run inside the api service (it needs the private network and that service's variables):
    python scripts/wake_workers.py            # wake both workers, then show the queues
    python scripts/wake_workers.py --status   # show the queues only

Waking is safe to repeat: workers claim through the normal leases. Prints no secrets.
Exit code 1 means a wake-up was not delivered or a queue has a problem.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.services import coordinator, wakeup  # noqa: E402


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    settings = get_settings()
    failed = False
    if "--status" not in argv:
        for name, url in (("dispatcher", settings.dispatcher_wake_url), ("derivation", settings.derivation_wake_url)):
            waker = wakeup.waker_for(url, settings.worker_wake_token)
            if waker is None:
                print(f"{name}: no wake URL configured")
                failed = True
                continue
            delivered = waker.send()
            print(f"{name}: {'woken' if delivered else 'NOT DELIVERED'} ({waker.target})")
            failed = failed or not delivered
    rows = coordinator._health()
    if not rows:
        print("queues: empty, or migration 082 is not applied")
    for row in rows:
        found = coordinator.problems(row, settings)
        failed = failed or bool(found)
        ages = " ".join(f"{key}={'-' if row[key] is None else int(row[key])}" for key in coordinator.AGES)
        print(f"{row['queue']}: " + " ".join(f"{key}={row[key]}" for key in coordinator.COUNTS) + " " + ages
              + (" PROBLEM: " + ", ".join(found) if found else ""))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
