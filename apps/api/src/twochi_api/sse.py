"""The turn's events on the wire, as Server-Sent Events (TWO-71).

A POST with its own headers cannot be an `EventSource`, so the front reads the stream
with `fetch`; the format is the standard one all the same: `event:` and `data:` lines,
a blank line between events and comments (lines that start with a colon) that no reader
takes as an event. Two comments are ours: the one the connection opens with, so the
headers and the first bytes leave before the pet has said anything, and the heartbeat,
so nothing on the way (CloudFront, a proxy) takes a pet that thinks for a stream gone
quiet.

The turn does not depend on whoever reads it: it runs in a task of its own, and a
client that goes away half-way leaves it finishing, with its answer stored for the
front to ask for by the key of the message.
"""

import asyncio
import logging
from collections.abc import AsyncIterator

from fastapi.sse import format_sse_event
from pydantic import BaseModel

from twochi_api.chat import TurnStateOut, TurnTextOut, turn_out
from twochi_application.chat import (
    TurnEnd,
    TurnEvent,
    TurnReplacement,
    TurnState,
    TurnText,
)

_log = logging.getLogger(__name__)

# What the connection opens with, and what keeps it alive: both comments.
OPEN = b": open\n\n"
HEARTBEAT = b": ping\n\n"

# The turns running by themselves: the loop only keeps a weak reference to a task.
_running: set[asyncio.Task[None]] = set()


def event_frame(event: TurnEvent) -> bytes:
    """One turn event as the bytes of its SSE frame. The names are the contract's."""
    match event:
        case TurnState(emotion=emotion, animation=animation):
            return _frame("estado", TurnStateOut(emotion=emotion, animation=animation))
        case TurnText(text=text):
            return _frame("texto", TurnTextOut(text=text))
        case TurnEnd(result=result):
            return _frame("fin", turn_out(result))
        case TurnReplacement(result=result):
            return _frame("reemplazo", turn_out(result))


def _frame(name: str, data: BaseModel) -> bytes:
    return format_sse_event(data_str=data.model_dump_json(), event=name)


def serve_events(
    events: AsyncIterator[TurnEvent], *, heartbeat: float
) -> AsyncIterator[bytes]:
    """The body of the response: the open comment, each event as it happens and, while
    nothing happens, a heartbeat every `heartbeat` seconds, until the turn ends.

    The turn starts here, not when the body is first read: a client that leaves before
    that leaves it running all the same."""
    frames: asyncio.Queue[bytes | None] = asyncio.Queue()

    async def run() -> None:
        try:
            async for event in events:
                frames.put_nowait(event_frame(event))
        except Exception as error:
            # The turn never raises; if it did, the reader is left without an end and
            # asks for the answer by the key of its message. Only the type is logged.
            _log.error("turn stream broke: %s", type(error).__name__)
        finally:
            frames.put_nowait(None)

    task = asyncio.create_task(run())
    _running.add(task)
    task.add_done_callback(_running.discard)

    async def body() -> AsyncIterator[bytes]:
        yield OPEN
        while True:
            try:
                frame = await asyncio.wait_for(frames.get(), timeout=heartbeat)
            except TimeoutError:
                yield HEARTBEAT
                continue
            if frame is None:
                return
            yield frame

    return body()
