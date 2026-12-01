"""The `JobQueue` port on Amazon SQS, and the typed edge of boto3 that it and the worker
share.

boto3 ships no type hints, so strict pyright cannot see through it: this is the only
module that touches its API, and the rest sees `SqsClient`. In the cloud the client
finds its credentials where AWS tells; locally and in CI `AWS_ENDPOINT_URL` points it at
the AWS emulator (`just up`), which boto3 reads itself.
"""

import asyncio
from typing import Any, Protocol

import boto3  # pyright: ignore[reportMissingTypeStubs]
from botocore.config import Config  # pyright: ignore[reportMissingTypeStubs]

from twochi_application.jobs import Job
from twochi_application.ports import JobQueueError
from twochi_messaging.jobs import encode_job


class SqsClient(Protocol):
    """The SQS calls the adapters and the worker make; the arguments are SQS's own."""

    def send_message(self, **kwargs: Any) -> dict[str, Any]: ...

    def receive_message(self, **kwargs: Any) -> dict[str, Any]: ...

    def delete_message(self, **kwargs: Any) -> dict[str, Any]: ...

    def create_queue(self, **kwargs: Any) -> dict[str, Any]: ...

    def delete_queue(self, **kwargs: Any) -> dict[str, Any]: ...

    def get_queue_attributes(self, **kwargs: Any) -> dict[str, Any]: ...


def sqs_client(
    *, endpoint_url: str | None = None, read_timeout: float = 2.0
) -> SqsClient:
    """An SQS client that gives up fast and never retries by itself: a turn waits for
    its enqueue, and the worker's queue redelivers what fails. `endpoint_url` replaces
    `AWS_ENDPOINT_URL`; `read_timeout` must outlast a long poll's wait."""
    open_client: Any = boto3.client  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    config = Config(
        connect_timeout=2, read_timeout=read_timeout, retries={"max_attempts": 1}
    )
    client: SqsClient = open_client("sqs", endpoint_url=endpoint_url, config=config)
    return client


class SqsJobQueue:
    """The `JobQueue` port on one SQS queue. boto3 is blocking, so each call runs in a
    thread."""

    def __init__(self, client: SqsClient, queue_url: str) -> None:
        self._client = client
        self._queue_url = queue_url

    async def enqueue(self, job: Job) -> None:
        """Send the job as a message; JobQueueError if SQS did not take it."""
        try:
            await asyncio.to_thread(
                self._client.send_message,
                QueueUrl=self._queue_url,
                MessageBody=encode_job(job),
            )
        except Exception as error:
            # Only the type: boto3's messages name the queue's URL and account.
            raise JobQueueError(type(error).__name__) from error
