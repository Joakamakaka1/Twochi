"""The rolling summary against local Supabase with real RLS: the worker folds the six
oldest answered messages of a conversation into its summary once more than twelve are
unsummarized, and from then on the prompt hears the summary and the later messages. The
summarizer, the voice and the clock are doubles; the worker connects as `twochi_worker`.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import API_URL, WORKER_URL, Couples, TestCouple

from twochi_application.chat import TakeTurn, take_turn
from twochi_application.jobs import TurnRecorded
from twochi_application.ports import MessageRole, SessionSummarizerError
from twochi_application.sessions import record_turn
from twochi_application.testing import (
    FakeJobQueue,
    FakePetVoice,
    FakeSessionSummarizer,
    FixedClock,
)
from twochi_data.database import PostgresDatabase
from twochi_data.sql import int_at, optional_text_at
from twochi_domain.ids import ConversationId
from twochi_domain.turn import Animation, Emotion, Turn

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
HELLO = Turn(Emotion.HAPPY, Animation.HAPPY, "¡Hola!")


@pytest.fixture
async def worker() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(WORKER_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
async def api() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def inserted(couples: Couples, query: str, *args: object) -> int:
    rows = await couples.admin.fetch(query, *args)
    return int_at(rows[0], "id")


async def conversation_of(
    couples: Couples,
    couple: TestCouple,
    pairs: int,
    *,
    forgotten: tuple[int, ...] = (),
) -> tuple[ConversationId, list[int]]:
    """A conversation of Bruno with Alice's pet, open at T0, with `pairs` answered
    exchanges. `forgotten` lists the positions (1-based) of the messages Bruno asked to
    forget. Returns its id and the ids of its messages, oldest first."""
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
    ids = await add_pairs(couples, couple, conversation, pairs)
    for position in forgotten:
        await couples.admin.execute(
            "update app.messages set forgotten_at = $2 where id = $1",
            ids[position - 1],
            T0,
        )
    return conversation, ids


async def add_pairs(
    couples: Couples,
    couple: TestCouple,
    conversation: ConversationId,
    pairs: int,
    *,
    start: int = 1,
) -> list[int]:
    """`pairs` answered exchanges numbered from `start`: "pregunta 1", "respuesta 1"."""
    ids: list[int] = []
    for number in range(start, start + pairs):
        asked = await inserted(
            couples,
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, status, client_message_id, created_at) "
            "values ($1, $2, $3, 'user', $4, 'done', $5, $6) returning id",
            couple.id,
            conversation,
            couple.bruno,
            f"pregunta {number}",
            f"m-{uuid4()}",
            T0 - timedelta(minutes=10),
        )
        answered = await inserted(
            couples,
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, reply_to, emotion, animation, created_at, model) "
            "values ($1, $2, $3, 'pet', $4, $5, 'happy', 'happy', $6, 'test-model') "
            "returning id",
            couple.id,
            conversation,
            couple.bruno,
            f"respuesta {number}",
            asked,
            T0 - timedelta(minutes=10),
        )
        ids += [asked, answered]
    return ids


async def summary_of(
    couples: Couples, conversation: ConversationId
) -> tuple[str | None, int | None]:
    row = (
        await couples.admin.fetch(
            "select summary, summary_through_message_id from app.conversations "
            "where id = $1",
            conversation,
        )
    )[0]
    through = row["summary_through_message_id"]
    return optional_text_at(row, "summary"), (
        None if through is None else int_at(row, "summary_through_message_id")
    )


async def speak(db: PostgresDatabase, couple: TestCouple, voice: FakePetVoice) -> None:
    """Bruno says one more thing to Alice's pet, in the conversation open at T0."""
    await take_turn(
        TakeTurn(
            actor=couple.actor(couple.bruno),
            pet_id=couple.pet_of_alice.id,
            client_message_id="m-new",
            text="¿Y ahora?",
        ),
        db=db,
        voice=voice,
        queue=FakeJobQueue(),
        clock=FixedClock(T0),
    )


async def test_twelve_unsummarized_messages_are_left_alone(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, _ = await conversation_of(couples, couple, 6)
    summarizer = FakeSessionSummarizer()

    folded = await record_turn(
        TurnRecorded(conversation), db=worker, summarizer=summarizer
    )

    assert folded is False
    assert summarizer.requests == []
    assert await summary_of(couples, conversation) == (None, None)


async def test_the_thirteenth_unsummarized_message_folds_the_six_oldest(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    # Fourteen messages, one forgotten: thirteen count, and the forgotten one is never
    # read.
    conversation, ids = await conversation_of(couples, couple, 7, forgotten=(2,))
    summarizer = FakeSessionSummarizer(summary="Bruno cuenta que le gusta el mar.")

    folded = await record_turn(
        TurnRecorded(conversation), db=worker, summarizer=summarizer
    )

    assert folded is True
    (request,) = summarizer.requests
    assert request.summary is None
    assert [(line.role, line.text) for line in request.lines] == [
        (MessageRole.USER, "pregunta 1"),
        (MessageRole.USER, "pregunta 2"),
        (MessageRole.PET, "respuesta 2"),
        (MessageRole.USER, "pregunta 3"),
        (MessageRole.PET, "respuesta 3"),
        (MessageRole.USER, "pregunta 4"),
    ]
    # The summary reaches the sixth message it read, the seventh of the conversation.
    assert await summary_of(couples, conversation) == (
        "Bruno cuenta que le gusta el mar.",
        ids[6],
    )


async def test_repeating_the_job_folds_nothing_more(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, ids = await conversation_of(couples, couple, 7)
    summarizer = FakeSessionSummarizer()
    job = TurnRecorded(conversation)

    first = await record_turn(job, db=worker, summarizer=summarizer)
    again = await record_turn(job, db=worker, summarizer=summarizer)

    assert (first, again) == (True, False)
    assert len(summarizer.requests) == 1
    assert (await summary_of(couples, conversation))[1] == ids[5]


async def test_two_workers_folding_the_same_messages_leave_one_fold(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, ids = await conversation_of(couples, couple, 7)
    other = PostgresDatabase(WORKER_URL, require_tls=False)
    summarizer = FakeSessionSummarizer()
    job = TurnRecorded(conversation)

    try:
        done = await asyncio.gather(
            record_turn(job, db=worker, summarizer=summarizer),
            record_turn(job, db=other, summarizer=summarizer),
        )
    finally:
        await other.close()

    assert sorted(done) == [False, True]
    assert (await summary_of(couples, conversation))[1] == ids[5]


async def test_the_next_fold_rolls_the_summary_so_far_into_the_new_one(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, ids = await conversation_of(couples, couple, 7)
    summarizer = FakeSessionSummarizer(summary="Primero.")
    await record_turn(TurnRecorded(conversation), db=worker, summarizer=summarizer)
    # Eight messages are left after the first fold; six more exchanges make twenty.
    more = await add_pairs(couples, couple, conversation, 6, start=8)
    summarizer.summary = "Primero y segundo."

    folded = await record_turn(
        TurnRecorded(conversation), db=worker, summarizer=summarizer
    )

    assert folded is True
    first, second = summarizer.requests
    assert first.summary is None
    assert second.summary == "Primero."
    assert [line.text for line in second.lines] == [
        "pregunta 4",
        "respuesta 4",
        "pregunta 5",
        "respuesta 5",
        "pregunta 6",
        "respuesta 6",
    ]
    assert await summary_of(couples, conversation) == (
        "Primero y segundo.",
        (ids + more)[11],
    )


async def test_a_summarizer_that_fails_changes_nothing_and_the_job_can_retry(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, ids = await conversation_of(couples, couple, 7)

    with pytest.raises(SessionSummarizerError):
        await record_turn(
            TurnRecorded(conversation),
            db=worker,
            summarizer=FakeSessionSummarizer(fail=True),
        )

    assert await summary_of(couples, conversation) == (None, None)
    assert await record_turn(
        TurnRecorded(conversation), db=worker, summarizer=FakeSessionSummarizer()
    )
    assert (await summary_of(couples, conversation))[1] == ids[5]


@pytest.mark.parametrize("summary", ["", "   \n ", "x" * 5000])
async def test_a_summary_the_code_cannot_use_is_never_stored(
    couples: Couples, worker: PostgresDatabase, summary: str
) -> None:
    couple = await couples.create()
    conversation, _ = await conversation_of(couples, couple, 7)

    with pytest.raises(SessionSummarizerError):
        await record_turn(
            TurnRecorded(conversation),
            db=worker,
            summarizer=FakeSessionSummarizer(summary=summary),
        )

    assert await summary_of(couples, conversation) == (None, None)


async def test_a_conversation_that_does_not_exist_is_nothing_to_fold(
    couples: Couples, worker: PostgresDatabase
) -> None:
    summarizer = FakeSessionSummarizer()

    folded = await record_turn(
        TurnRecorded(ConversationId(uuid4())), db=worker, summarizer=summarizer
    )

    assert folded is False
    assert summarizer.requests == []


async def test_a_message_that_failed_with_its_fixed_phrase_never_counts_to_fold(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, _ = await conversation_of(couples, couple, 6)
    failed = await inserted(
        couples,
        "insert into app.messages (couple_id, conversation_id, user_id, role, content, "
        "status, client_message_id) values ($1, $2, $3, 'user', 'x', 'failed', 'f-1') "
        "returning id",
        couple.id,
        conversation,
        couple.bruno,
    )
    await couples.admin.execute(
        "insert into app.messages (couple_id, conversation_id, user_id, role, content, "
        "reply_to, emotion, animation) values ($1, $2, $3, 'pet', 'Uy', $4, "
        "'surprised', 'surprised')",
        couple.id,
        conversation,
        couple.bruno,
        failed,
    )
    summarizer = FakeSessionSummarizer()

    folded = await record_turn(
        TurnRecorded(conversation), db=worker, summarizer=summarizer
    )

    assert folded is False


async def test_the_prompt_hears_the_summary_and_only_the_messages_after_it(
    couples: Couples, worker: PostgresDatabase, api: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, _ = await conversation_of(couples, couple, 7)
    await record_turn(
        TurnRecorded(conversation),
        db=worker,
        summarizer=FakeSessionSummarizer(summary="Bruno ama el mar."),
    )
    voice = FakePetVoice(HELLO)

    await speak(api, couple, voice)

    (request,) = voice.requests
    assert request.summary == "Bruno ama el mar."
    # Fourteen messages and six folded: the eight after them.
    assert [line.text for line in request.history] == [
        "pregunta 4",
        "respuesta 4",
        "pregunta 5",
        "respuesta 5",
        "pregunta 6",
        "respuesta 6",
        "pregunta 7",
        "respuesta 7",
    ]


async def test_before_any_fold_the_prompt_hears_the_last_twelve_and_no_summary(
    couples: Couples, api: PostgresDatabase
) -> None:
    couple = await couples.create()
    await conversation_of(couples, couple, 7)
    voice = FakePetVoice(HELLO)

    await speak(api, couple, voice)

    (request,) = voice.requests
    assert request.summary is None
    assert len(request.history) == 12
    assert request.history[0].text == "pregunta 2"
    assert request.history[-1].text == "respuesta 7"


async def test_the_prompt_never_hears_a_forgotten_message(
    couples: Couples, api: PostgresDatabase
) -> None:
    couple = await couples.create()
    await conversation_of(couples, couple, 5, forgotten=(2, 3))
    voice = FakePetVoice(HELLO)

    await speak(api, couple, voice)

    (request,) = voice.requests
    heard = [line.text for line in request.history]
    # Positions 2 and 3 are the first answer and the second question.
    assert heard[:3] == ["pregunta 1", "respuesta 2", "pregunta 3"]
    assert "respuesta 1" not in heard
    assert "pregunta 2" not in heard


# What the person forgot (TWO-124): the summary never carries it, even when it is
# forgotten while the summarizer is working.


async def test_a_message_forgotten_while_the_summarizer_works_is_in_no_summary(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, ids = await conversation_of(couples, couple, 7)

    async def person_forgets() -> None:
        await couples.admin.execute(
            "update app.messages set forgotten_at = now() where id = $1", ids[0]
        )

    summarizer = FakeSessionSummarizer(
        summary="Bruno contó cosas.", during_summarize=person_forgets
    )

    folded = await record_turn(
        TurnRecorded(conversation), db=worker, summarizer=summarizer
    )

    # What was read is not what is there any more: nothing is stored.
    assert folded is False
    assert await summary_of(couples, conversation) == (None, None)

    again = FakeSessionSummarizer(summary="Bruno contó otras cosas.")
    assert await record_turn(TurnRecorded(conversation), db=worker, summarizer=again)

    (request,) = again.requests
    assert "pregunta 1" not in [line.text for line in request.lines]
    assert (await summary_of(couples, conversation))[0] == "Bruno contó otras cosas."


async def test_a_summary_forgotten_with_a_message_is_rebuilt_without_it(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    conversation, ids = await conversation_of(couples, couple, 7)
    await record_turn(
        TurnRecorded(conversation),
        db=worker,
        summarizer=FakeSessionSummarizer(summary="Contó que odia el mar."),
    )
    assert (await summary_of(couples, conversation))[0] == "Contó que odia el mar."

    # The person forgets what the first message said: the summary that may have it goes.
    await couples.admin.execute(
        "update app.messages set forgotten_at = now() where id = $1", ids[0]
    )

    assert await summary_of(couples, conversation) == (None, None)
    rebuilt = FakeSessionSummarizer(summary="Contó otra cosa.")
    assert await record_turn(TurnRecorded(conversation), db=worker, summarizer=rebuilt)
    (request,) = rebuilt.requests
    # It starts again from the messages, not from the summary that was dropped.
    assert request.summary is None
    assert "pregunta 1" not in [line.text for line in request.lines]
