"""The worker end to end, locally as in the cloud: a turn enqueues its job in SQS, the
poller reads the queue and hands each message to the handler, which runs in CPython and
folds the summary against local Supabase. The summarizer is a double.
"""

import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from conftest import API_URL, WORKER_URL, Couples, TestCouple, TestQueue

from twochi_application.chat import TakeTurn, take_turn
from twochi_application.jobs import ExtractMemories, TurnRecorded
from twochi_application.testing import (
    FakeEmbedder,
    FakeInputScreen,
    FakeMemoryExtractor,
    FakePetVoice,
    FakeSessionSummarizer,
    FixedClock,
)
from twochi_data.database import PostgresDatabase
from twochi_data.sql import int_at, optional_text_at, uuid_at
from twochi_domain.ids import ConversationId
from twochi_domain.turn import Animation, Emotion, Turn
from twochi_messaging.sqs import SqsJobQueue
from twochi_worker.handler import handle_body
from twochi_worker.poller import poll_once

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
HELLO = Turn(Emotion.HAPPY, Animation.HAPPY, "¡Hola!")


@pytest.fixture
async def api() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
async def worker() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(WORKER_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def long_conversation(couples: Couples, couple: TestCouple, pairs: int) -> None:
    """Bruno's conversation with Alice's pet, open at T0, with `pairs` exchanges."""
    conversation = ConversationId(uuid4())
    await couples.admin.execute(
        "insert into app.conversations (id, couple_id, pet_id, user_id, mode, "
        "started_at, last_message_at) values ($1, $2, $3, $4, 'normal', $5, $5)",
        conversation,
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
        T0 - timedelta(minutes=5),
    )
    for number in range(pairs):
        rows = await couples.admin.fetch(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, status, client_message_id) "
            "values ($1, $2, $3, 'user', $4, 'done', $5) returning id",
            couple.id,
            conversation,
            couple.bruno,
            f"pregunta {number}",
            f"m-{uuid4()}",
        )
        await couples.admin.execute(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, reply_to, emotion, animation, model) "
            "values ($1, $2, $3, 'pet', $4, $5, 'happy', 'happy', 'test-model')",
            couple.id,
            conversation,
            couple.bruno,
            f"respuesta {number}",
            int_at(rows[0], "id"),
        )


async def summary_of(couples: Couples, couple: TestCouple) -> str | None:
    rows = await couples.admin.fetch(
        "select summary from app.conversations where couple_id = $1", couple.id
    )
    return optional_text_at(rows[0], "summary")


async def test_a_turn_reaches_the_worker_through_sqs_and_folds_the_summary(
    couples: Couples,
    queue: TestQueue,
    api: PostgresDatabase,
    worker: PostgresDatabase,
) -> None:
    couple = await couples.create()
    await long_conversation(couples, couple, 6)
    await take_turn(
        TakeTurn(
            actor=couple.actor(couple.bruno),
            pet_id=couple.pet_of_alice.id,
            client_message_id="m-new",
            text="¿Y ahora?",
        ),
        db=api,
        voice=FakePetVoice(HELLO),
        queue=SqsJobQueue(queue.client, queue.url),
        clock=FixedClock(T0),
    )
    summarizer = FakeSessionSummarizer(summary="Hablaron de muchas cosas.")

    async def handle(body: str) -> None:
        await handle_body(
            body,
            db=worker,
            summarizer=summarizer,
            extractor=FakeMemoryExtractor(),
            embedder=FakeEmbedder(),
            clock=FixedClock(T0),
        )

    handled = await poll_once(queue.client, queue.url, handle, wait_seconds=2)

    assert handled == 1
    assert await summary_of(couples, couple) == "Hablaron de muchas cosas."
    # The message is deleted once handled: nothing comes back.
    assert await poll_once(queue.client, queue.url, handle, wait_seconds=0) == 0


async def test_a_turn_reaches_the_worker_through_sqs_and_its_message_is_screened(
    couples: Couples,
    queue: TestQueue,
    api: PostgresDatabase,
    worker: PostgresDatabase,
) -> None:
    couple = await couples.create()
    await take_turn(
        TakeTurn(
            actor=couple.actor(couple.bruno),
            pet_id=couple.pet_of_alice.id,
            client_message_id="m-new",
            text="¿Y ahora?",
        ),
        db=api,
        voice=FakePetVoice(HELLO),
        queue=SqsJobQueue(queue.client, queue.url),
        clock=FixedClock(T0),
    )
    screen = FakeInputScreen()

    async def handle(body: str) -> None:
        await handle_body(
            body,
            db=worker,
            summarizer=FakeSessionSummarizer(),
            extractor=FakeMemoryExtractor(),
            embedder=FakeEmbedder(),
            clock=FixedClock(T0),
            screen=screen,
        )

    handled = await poll_once(queue.client, queue.url, handle, wait_seconds=2)

    assert handled == 1
    assert screen.texts == ["¿Y ahora?"]
    rows = await couples.admin.fetch(
        "select count(*) as n from app.messages "
        "where couple_id = $1 and screening is not null",
        couple.id,
    )
    assert int_at(rows[0], "n") == 1


async def test_a_message_the_handler_fails_on_comes_back_for_another_try(
    queue: TestQueue,
) -> None:
    await SqsJobQueue(queue.client, queue.url).enqueue(
        TurnRecorded(ConversationId(UUID(int=1)))
    )
    attempts: list[str] = []

    async def failing(body: str) -> None:
        attempts.append(body)
        raise RuntimeError("the summarizer is down")

    first = await poll_once(queue.client, queue.url, failing, wait_seconds=2)
    # The queue of the tests hides a message for one second after it is read.
    second = await poll_once(queue.client, queue.url, failing, wait_seconds=3)

    assert (first, second) == (0, 0)
    assert len(attempts) == 2
    assert attempts[0] == attempts[1]


async def test_a_body_that_is_no_job_is_dropped_so_it_never_loops(
    worker: PostgresDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    summarizer = FakeSessionSummarizer()

    with caplog.at_level(logging.WARNING):
        await handle_body(
            json.dumps({"type": "mystery"}),
            db=worker,
            summarizer=summarizer,
            extractor=FakeMemoryExtractor(),
            embedder=FakeEmbedder(),
            clock=FixedClock(T0),
        )

    assert summarizer.requests == []
    assert "mystery" not in caplog.text


async def test_the_extraction_of_a_closed_conversation_reaches_the_worker_through_sqs(
    couples: Couples,
    queue: TestQueue,
    worker: PostgresDatabase,
) -> None:
    couple = await couples.create()
    await long_conversation(couples, couple, 1)  # its last message was at T0 - 5 min
    rows = await couples.admin.fetch(
        "select id from app.conversations where couple_id = $1", couple.id
    )
    conversation = ConversationId(uuid_at(rows[0], "id"))
    await SqsJobQueue(queue.client, queue.url).enqueue(ExtractMemories(conversation))
    extractor = FakeMemoryExtractor(episode="Hablaron de lo de siempre.")

    async def handle(body: str) -> None:
        await handle_body(
            body,
            db=worker,
            summarizer=FakeSessionSummarizer(),
            extractor=extractor,
            embedder=FakeEmbedder(),
            clock=FixedClock(T0 + timedelta(minutes=30)),
        )

    handled = await poll_once(queue.client, queue.url, handle, wait_seconds=2)

    assert handled == 1
    stored = await couples.admin.fetch(
        "select content, kind from app.memories where couple_id = $1", couple.id
    )
    assert [(row["content"], row["kind"]) for row in stored] == [
        ("Hablaron de lo de siempre.", "episode")
    ]
