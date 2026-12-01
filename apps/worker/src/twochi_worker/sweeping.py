"""Local stand-in for the cloud's schedule (TWO-78): it runs the sweep that finds the
conversations left alone and enqueues the extraction of their memories, then waits and
runs it again. A sweep that fails is tried again at the next turn of the loop."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

_log = logging.getLogger(__name__)


async def sweep_forever(sweep: Callable[[], Awaitable[int]], *, every: float) -> None:
    """Sweep at once and then every `every` seconds, until cancelled. Only the error's
    type is logged: its message may hold what was said."""
    while True:
        try:
            await sweep()
        except Exception as error:
            _log.warning("sweep failed, it will run again: %s", type(error).__name__)
        await asyncio.sleep(every)
