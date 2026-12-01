"""`SqsJobQueue` against the AWS emulator (Arquitectura y convenciones, «Tests»):
what it enqueues is what the worker reads, and a queue that cannot be reached is an
error of the port, not of boto3."""

from uuid import UUID

import pytest
from conftest import TestQueue

from twochi_application.jobs import TurnRecorded
from twochi_application.ports import JobQueueError
from twochi_domain.ids import ConversationId
from twochi_messaging.jobs import decode_job
from twochi_messaging.sqs import SqsJobQueue, sqs_client

pytestmark = pytest.mark.anyio

CONVERSATION = ConversationId(UUID("00000000-0000-4000-8000-0000000000c1"))


async def test_an_enqueued_job_is_the_message_the_queue_gives_back(
    queue: TestQueue,
) -> None:
    jobs = SqsJobQueue(queue.client, queue.url)

    await jobs.enqueue(TurnRecorded(CONVERSATION))

    received = queue.client.receive_message(
        QueueUrl=queue.url, WaitTimeSeconds=2, MaxNumberOfMessages=10
    )
    (message,) = received["Messages"]
    assert decode_job(message["Body"]) == TurnRecorded(CONVERSATION)


async def test_a_queue_that_does_not_exist_raises_the_ports_error(
    queue: TestQueue,
) -> None:
    jobs = SqsJobQueue(queue.client, queue.url + "-missing")

    with pytest.raises(JobQueueError):
        await jobs.enqueue(TurnRecorded(CONVERSATION))


async def test_a_queue_that_cannot_be_reached_raises_the_ports_error(
    queue: TestQueue,
) -> None:
    nowhere = sqs_client(endpoint_url="https://127.0.0.1:1")
    jobs = SqsJobQueue(nowhere, queue.url)

    with pytest.raises(JobQueueError):
        await jobs.enqueue(TurnRecorded(CONVERSATION))
