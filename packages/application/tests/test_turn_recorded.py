"""The turn hands the slow work to the worker (Arquitectura y convenciones, «Un caso de
uso de principio a fin»): once its answer is stored it enqueues `TurnRecorded`, and a
queue that fails or hangs never breaks the turn.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from conftest import ADMIN_URL, API_URL, Couples, TestCouple
from twochi_application.jobs import TurnRecorded

from twochi_application.chat import TakeTurn, TurnResult, take_turn
from twochi_application.ports import JobQueueError, VoiceFailure
from twochi_application.testing import FakeJobQueue, FakePetVoice, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_data.sql import Connection, connect, int_at, text_at, uuid_at
from twochi_domain.chat import ENQUEUE_TIMEOUT, ChatMode
from twochi_domain.ids import ConversationId
from twochi_domain.turn import Animation, Emotion, Turn

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
HELLO = Turn(Emotion.HAPPY, Animation.HAPPY, "¡Hola!")


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def say(
    db: PostgresDatabase,
    couple: TestCouple,
    voice: FakePetVoice,
    queue: FakeJobQueue,
    *,
    key: str | None = None,
) -> TurnResult:
    return await take_turn(
        TakeTurn(
            actor=couple.actor(couple.bruno),
            pet_id=couple.pet_of_alice.id,
            client_message_id=key or str(uuid4()),
            text="Hola",
        ),
        db=db,
        voice=voice,
        queue=queue,
        clock=FixedClock(T0),
    )


async def conversation_id(couples: Couples, couple: TestCouple) -> ConversationId:
    rows = await couples.admin.fetch(
        "select id from app.conversations where couple_id = $1", couple.id
    )
    (row,) = rows
    return ConversationId(uuid_at(row, "id"))


class CommittedQueue(FakeJobQueue):
    """Counts the messages a worker would read the moment the job arrives."""

    def __init__(self, admin: Connection) -> None:
        super().__init__()
        self._admin = admin
        self.visible: list[int] = []

    async def enqueue(self, job: TurnRecorded) -> None:
        rows = await self._admin.fetch(
            "select count(*) as n from app.messages where conversation_id = $1",
            job.conversation_id,
        )
        self.visible.append(int_at(rows[0], "n"))
        await super().enqueue(job)


async def test_the_answered_turn_enqueues_its_conversation(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    queue = FakeJobQueue()

    result = await say(db, couple, FakePetVoice(HELLO), queue)

    assert result.turn == HELLO
    assert queue.jobs == [TurnRecorded(await conversation_id(couples, couple))]


async def test_the_job_arrives_after_the_answer_is_committed(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    admin = await connect(ADMIN_URL)
    queue = CommittedQueue(admin)
    try:
        await say(db, couple, FakePetVoice(HELLO), queue)
    finally:
        await admin.close()

    assert queue.visible == [2]


async def test_a_queue_that_fails_never_breaks_the_turn(
    couples: Couples, db: PostgresDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    couple = await couples.create()
    queue = FakeJobQueue(error=JobQueueError("sqs is down"))

    with caplog.at_level(logging.INFO):
        result = await say(db, couple, FakePetVoice(HELLO), queue, key="m-1")

    assert result == TurnResult(turn=HELLO, mode=ChatMode.NORMAL)
    # Both messages are kept, and a retry of the same message gets the stored answer.
    again = await say(db, couple, FakePetVoice(HELLO), queue, key="m-1")
    assert again.turn == HELLO
    rows = await couples.admin.fetch(
        "select role from app.messages where couple_id = $1 order by id", couple.id
    )
    assert [text_at(row, "role") for row in rows] == ["user", "pet"]
    # Only the type of the failure is logged: the job names a conversation.
    assert "JobQueueError" in caplog.text
    assert "sqs is down" not in caplog.text


async def test_a_queue_that_hangs_is_given_up_after_its_timeout(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    queue = FakeJobQueue(gate=asyncio.Event())

    result = await asyncio.wait_for(
        say(db, couple, FakePetVoice(HELLO), queue),
        timeout=ENQUEUE_TIMEOUT.total_seconds() + 3,
    )

    assert result.turn == HELLO


@pytest.mark.parametrize("failure", list(VoiceFailure))
async def test_a_fixed_phrase_enqueues_nothing(
    couples: Couples, db: PostgresDatabase, failure: VoiceFailure
) -> None:
    couple = await couples.create()
    queue = FakeJobQueue()

    result = await say(db, couple, FakePetVoice(HELLO, error=failure), queue)

    assert result.fallback is not None
    assert queue.jobs == []


async def test_a_replayed_message_enqueues_nothing_more(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    queue = FakeJobQueue()

    await say(db, couple, FakePetVoice(HELLO), queue, key="m-1")
    await say(db, couple, FakePetVoice(HELLO), queue, key="m-1")

    assert len(queue.jobs) == 1
