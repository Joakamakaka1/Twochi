"""`python -m twochi_worker`: the worker as a local process, polling its queue."""

import asyncio
import contextlib
import logging
import sys

from twochi_worker.poller import poll_forever
from twochi_worker.sweeping import sweep_forever
from twochi_worker.wiring import WAIT_SECONDS, WorkerConfigError, build_worker


async def _run() -> None:
    worker = build_worker()
    logging.getLogger(__name__).info("worker polling its queue")
    sweeping = asyncio.create_task(
        sweep_forever(worker.sweep, every=worker.sweep_every_seconds)
    )
    try:
        await poll_forever(
            worker.client, worker.queue_url, worker.handle, wait_seconds=WAIT_SECONDS
        )
    finally:
        sweeping.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sweeping
        await worker.database.close()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    try:
        asyncio.run(_run())
    except WorkerConfigError as error:
        sys.stderr.write(f"worker: {error}\n")
        return 1
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
