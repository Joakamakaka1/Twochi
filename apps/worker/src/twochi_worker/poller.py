"""Local stand-in for the cloud's queue trigger: it reads the queue and hands each
message to a handler, deleting what the handler took. What fails stays in the queue and
comes back when its visibility timeout ends, as SQS does with a Lambda."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from twochi_messaging.sqs import SqsClient

_log = logging.getLogger(__name__)

# Messages a read may bring back, one handler after another.
_BATCH = 10
# After an SQS error that is not a handler's, the poller waits before asking again.
_BACKOFF_SECONDS = 5.0


async def poll_once(
    client: SqsClient,
    queue_url: str,
    handle: Callable[[str], Awaitable[None]],
    *,
    wait_seconds: int = 20,
) -> int:
    """Read the queue once, waiting up to `wait_seconds` for a message, and handle each
    one that came; how many the handler took. A message whose handler raised is not
    deleted. Only the error's type is logged: its message may hold what was said."""
    reply = await asyncio.to_thread(
        client.receive_message,
        QueueUrl=queue_url,
        MaxNumberOfMessages=_BATCH,
        WaitTimeSeconds=wait_seconds,
    )
    messages: list[dict[str, Any]] = reply.get("Messages", [])
    handled = 0
    for message in messages:
        try:
            await handle(message["Body"])
        except Exception as error:
            _log.warning("job failed, it will come back: %s", type(error).__name__)
            continue
        await asyncio.to_thread(
            client.delete_message,
            QueueUrl=queue_url,
            ReceiptHandle=message["ReceiptHandle"],
        )
        handled += 1
    return handled


async def poll_forever(
    client: SqsClient,
    queue_url: str,
    handle: Callable[[str], Awaitable[None]],
    *,
    wait_seconds: int = 20,
) -> None:
    """Poll until cancelled. A queue that cannot be reached is tried again."""
    while True:
        try:
            await poll_once(client, queue_url, handle, wait_seconds=wait_seconds)
        except Exception as error:
            _log.warning("queue unreachable: %s", type(error).__name__)
            await asyncio.sleep(_BACKOFF_SECONDS)
