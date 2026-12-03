"""The shadow screening of what a person says, against local Supabase with real RLS
(spec TWO-60, «Guardrails y mensajería»; ticket TWO-73): the worker's `record_turn`
screens the messages of the person that nobody screened yet and keeps the scores in the
message. It only measures: a screening that fails is noted and the job goes on, and the
turn never waits for it. The screen is a double; the worker connects as `twochi_worker`.
"""

import logging
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from conftest import WORKER_URL, Couples, TestCouple

from twochi_application.jobs import TurnRecorded
from twochi_application.ports import (
    PiiFinding,
    ScreeningScores,
    SessionSummarizerError,
)
from twochi_application.screening import SCREENED_PER_JOB
from twochi_application.sessions import record_turn
from twochi_application.testing import FakeInputScreen, FakeSessionSummarizer
from twochi_data.database import PostgresDatabase
from twochi_data.sql import int_at
from twochi_domain.ids import ConversationId

pytestmark = pytest.mark.anyio

FOUND = ScreeningScores(
    prompt_attack={"jailbreak": 0.8, "prompt_injection": 0.0, "prompt_leakage": 0.0},
    content={"hate": 0.0, "insults": 0.2},
    pii=(PiiFinding("email", 0.97, 2),),
    pii_truncated=False,
)


@pytest.fixture
async def worker() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(WORKER_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def conversation_of(
    couples: Couples, couple: TestCouple
) -> tuple[ConversationId, int, int]:
    """A conversation of Bruno with Alice's pet with one exchange: returns its id, the
    id of his message and the id of the pet's answer."""
    conversation = ConversationId(uuid4())
    await couples.admin.execute(
        "insert into app.conversations (id, couple_id, pet_id, user_id, mode) "
        "values ($1, $2, $3, $4, 'normal')",
        conversation,
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
    )
    asked = await say(couples, couple, conversation, "mi correo es bruno@example.com")
    rows = await couples.admin.fetch(
        "insert into app.messages (couple_id, conversation_id, user_id, role, content, "
        "reply_to, emotion, animation, model) "
        "values ($1, $2, $3, 'pet', '¡Anotado!', $4, 'happy', 'happy', 'test-model') "
        "returning id",
        couple.id,
        conversation,
        couple.bruno,
        asked,
    )
    return conversation, asked, int_at(rows[0], "id")


async def say(
    couples: Couples,
    couple: TestCouple,
    conversation: ConversationId,
    text: str,
    *,
    forgotten: bool = False,
) -> int:
    rows = await couples.admin.fetch(
        "insert into app.messages (couple_id, conversation_id, user_id, role, content, "
        "status, client_message_id, forgotten_at) "
        "values ($1, $2, $3, 'user', $4, 'done', $5, case when $6 then now() end) "
        "returning id",
        couple.id,
        conversation,
        couple.bruno,
        text,
        f"m-{uuid4()}",
        forgotten,
    )
    return int_at(rows[0], "id")


async def screening_of(couples: Couples, message: int) -> str | None:
    rows = await couples.admin.fetch(
        "select screening::text as screening from app.messages where id = $1", message
    )
    value = rows[0]["screening"]
    return None if value is None else str(value)


async def test_the_message_of_the_turn_is_screened_and_its_scores_are_kept(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, asked, answered = await conversation_of(couples, couple)
    screen = FakeInputScreen(scores=FOUND)

    await record_turn(
        TurnRecorded(conversation),
        db=worker,
        summarizer=FakeSessionSummarizer(),
        screen=screen,
    )

    # What the person said and nothing else: the pet's answer is not screened.
    assert screen.texts == ["mi correo es bruno@example.com"]
    stored = await couples.admin.fetch(
        "select screening from app.messages where id = $1", asked
    )
    assert stored[0]["screening"] is not None
    assert await screening_of(couples, answered) is None
    kept = await couples.admin.fetch(
        "select screening->'prompt_attack'->>'jailbreak' as jailbreak, "
        "screening->'content'->>'insults' as insults, "
        "screening->'pii'->0->>'type' as pii_type, "
        "screening->'pii'->0->>'confidence' as pii_confidence, "
        "screening->'pii'->0->>'count' as pii_count, "
        "screening->>'pii_truncated' as truncated "
        "from app.messages where id = $1",
        asked,
    )
    keys = (
        "jailbreak",
        "insults",
        "pii_type",
        "pii_confidence",
        "pii_count",
        "truncated",
    )
    assert {key: kept[0][key] for key in keys} == {
        "jailbreak": "0.8",
        "insults": "0.2",
        "pii_type": "email",
        "pii_confidence": "0.97",
        "pii_count": "2",
        "truncated": "false",
    }


async def test_what_the_screen_found_never_keeps_the_text_in_the_scores(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, asked, _ = await conversation_of(couples, couple)

    await record_turn(
        TurnRecorded(conversation),
        db=worker,
        summarizer=FakeSessionSummarizer(),
        screen=FakeInputScreen(scores=FOUND),
    )

    stored = await screening_of(couples, asked)
    assert stored is not None
    assert "bruno@example.com" not in stored


async def test_a_screening_that_fails_does_not_stop_the_job_and_is_noted_without_text(
    couples: Couples,
    worker: PostgresDatabase,
    caplog: pytest.LogCaptureFixture,
) -> None:
    couple = await couples.create()
    conversation, _, _ = await conversation_of(couples, couple)
    # Fourteen messages in all: the summary has something to fold.
    last = 0
    for number in range(12):
        last = await say(couples, couple, conversation, f"más {number}")
    summarizer = FakeSessionSummarizer(summary="Bruno dio su correo.")
    screen = FakeInputScreen(fail=True)

    with caplog.at_level(logging.INFO):
        folded = await record_turn(
            TurnRecorded(conversation), db=worker, summarizer=summarizer, screen=screen
        )

    assert folded is True
    assert len(summarizer.requests) == 1
    assert screen.texts
    assert await screening_of(couples, last) is None
    assert "screening failed" in caplog.text
    assert "bruno@example.com" not in caplog.text


async def test_a_job_that_fails_after_the_screening_keeps_its_scores(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, _, _ = await conversation_of(couples, couple)
    last = 0
    for number in range(12):
        last = await say(couples, couple, conversation, f"más {number}")

    with pytest.raises(SessionSummarizerError):
        await record_turn(
            TurnRecorded(conversation),
            db=worker,
            summarizer=FakeSessionSummarizer(fail=True),
            screen=FakeInputScreen(scores=FOUND),
        )

    assert await screening_of(couples, last) is not None


async def test_a_message_that_failed_to_be_screened_is_tried_again_by_the_next_job(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, asked, _ = await conversation_of(couples, couple)
    await record_turn(
        TurnRecorded(conversation),
        db=worker,
        summarizer=FakeSessionSummarizer(),
        screen=FakeInputScreen(fail=True),
    )
    assert await screening_of(couples, asked) is None
    screen = FakeInputScreen(scores=FOUND)

    await record_turn(
        TurnRecorded(conversation),
        db=worker,
        summarizer=FakeSessionSummarizer(),
        screen=screen,
    )

    assert screen.texts == ["mi correo es bruno@example.com"]
    assert await screening_of(couples, asked) is not None


async def test_a_message_is_screened_once(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, _, _ = await conversation_of(couples, couple)
    screen = FakeInputScreen(scores=FOUND)

    for _ in range(3):
        await record_turn(
            TurnRecorded(conversation),
            db=worker,
            summarizer=FakeSessionSummarizer(),
            screen=screen,
        )

    assert screen.texts == ["mi correo es bruno@example.com"]


async def test_a_forgotten_message_is_never_sent_to_the_screen(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, _, _ = await conversation_of(couples, couple)
    await say(couples, couple, conversation, "esto lo olvido", forgotten=True)
    screen = FakeInputScreen(scores=FOUND)

    await record_turn(
        TurnRecorded(conversation),
        db=worker,
        summarizer=FakeSessionSummarizer(),
        screen=screen,
    )

    assert screen.texts == ["mi correo es bruno@example.com"]


async def test_a_job_screens_the_newest_messages_up_to_its_limit(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, _, _ = await conversation_of(couples, couple)
    count = SCREENED_PER_JOB + 3
    last = 0
    for number in range(count):
        last = await say(couples, couple, conversation, f"mensaje {number}")
    screen = FakeInputScreen(scores=FOUND)

    await record_turn(
        TurnRecorded(conversation),
        db=worker,
        summarizer=FakeSessionSummarizer(),
        screen=screen,
    )

    assert len(screen.texts) == SCREENED_PER_JOB
    # The turn that just ended is always among them.
    assert f"mensaje {count - 1}" in screen.texts
    assert await screening_of(couples, last) is not None


async def test_without_a_screen_nothing_is_screened_and_the_job_goes_on(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, asked, _ = await conversation_of(couples, couple)

    folded = await record_turn(
        TurnRecorded(conversation), db=worker, summarizer=FakeSessionSummarizer()
    )

    assert folded is False
    assert await screening_of(couples, asked) is None


async def test_a_conversation_that_does_not_exist_screens_nothing(
    worker: PostgresDatabase,
) -> None:
    screen = FakeInputScreen(scores=FOUND)

    await record_turn(
        TurnRecorded(ConversationId(uuid4())),
        db=worker,
        summarizer=FakeSessionSummarizer(),
        screen=screen,
    )

    assert screen.texts == []
