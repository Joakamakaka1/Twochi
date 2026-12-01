"""The local stand-in for the schedule that runs the sweep every fifteen minutes (the
cloud's own is TWO-78): it sweeps, waits and sweeps again, and a sweep that fails does
not stop it."""

import asyncio

import pytest

from twochi_worker.sweeping import sweep_forever

pytestmark = pytest.mark.anyio


async def test_it_sweeps_again_after_each_wait_and_survives_a_failing_sweep() -> None:
    calls: list[int] = []

    async def sweep() -> int:
        calls.append(len(calls))
        if len(calls) == 1:
            raise RuntimeError("the queue is down")
        return 0

    task = asyncio.create_task(sweep_forever(sweep, every=0.01))
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(calls) >= 3


async def test_it_sweeps_at_once_and_not_only_after_the_first_wait() -> None:
    calls: list[int] = []

    async def sweep() -> int:
        calls.append(1)
        return 0

    task = asyncio.create_task(sweep_forever(sweep, every=3600))
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert calls == [1]
