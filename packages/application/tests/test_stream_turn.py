"""The chat's turn by parts (TWO-71) against local Supabase with real RLS; the clock and
the voice are doubles.

The pet's mood comes first and its text grows as it is written, but nothing is final
until the end: the message, its metrics and the buttons come from the whole turn. A
failure half-way is the fixed phrase in place of what was shown, never an error, and
an avoided topic is never shown at all.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import API_URL, Couples, TestCouple

from twochi_application.actors import UserActor
from twochi_application.care import PetNotFoundError
from twochi_application.chat import (
    TakeTurn,
    TurnEnd,
    TurnEvent,
    TurnInProgressError,
    TurnReplacement,
    TurnResult,
    TurnState,
    TurnText,
    stream_turn,
)
from twochi_application.fallbacks import FallbackReason, fallback_turn
from twochi_application.jobs import TurnRecorded
from twochi_application.ports import (
    PetVoice,
    VoiceFailure,
    VoicePart,
    VoiceReply,
    VoiceRequest,
    VoiceState,
)
from twochi_application.testing import FakeJobQueue, FakePetVoice, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_data.sql import Row
from twochi_domain.catalog import FoodKey
from twochi_domain.chat import TURN_BUDGET, ChatMode
from twochi_domain.ids import PetId
from twochi_domain.needs import Need
from twochi_domain.turn import (
    ActionKind,
    Animation,
    Emotion,
    ProposedAction,
    Turn,
)

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
HELLO = Turn(
    Emotion.HAPPY,
    Animation.HAPPY,
    "¡Hola! ¿Me has traído tortilla? Llevo todo el día esperándote con mucha hambre",
)


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


def command(
    actor: UserActor,
    pet_id: PetId,
    *,
    text: str = "Hola, ¿qué tal?",
    key: str | None = None,
) -> TakeTurn:
    return TakeTurn(
        actor=actor,
        pet_id=pet_id,
        client_message_id=key or str(uuid4()),
        text=text,
    )


async def open_stream(
    db: PostgresDatabase,
    cmd: TakeTurn,
    voice: PetVoice,
    *,
    queue: FakeJobQueue | None = None,
    at: datetime = T0,
) -> AsyncIterator[TurnEvent]:
    return await stream_turn(
        cmd,
        db=db,
        voice=voice,
        queue=FakeJobQueue() if queue is None else queue,
        clock=FixedClock(at),
    )


async def events_of(
    db: PostgresDatabase,
    cmd: TakeTurn,
    voice: PetVoice,
    *,
    queue: FakeJobQueue | None = None,
) -> list[TurnEvent]:
    stream = await open_stream(db, cmd, voice, queue=queue)
    return [event async for event in stream]


async def add_sensitive(couples: Couples, couple: TestCouple, content: str) -> None:
    await couples.admin.execute(
        "insert into app.persona_traits (couple_id, pet_id, author_user_id, "
        "perspective, category, content, idempotency_key, created_at) "
        "values ($1, $2, $3, 'self', 'sensitive', $4, $5, $6)",
        couple.id,
        couple.pet_of_alice.id,
        couple.alice,
        content,
        str(uuid4()),
        T0 - timedelta(days=1),
    )


async def messages_of(couples: Couples, couple: TestCouple) -> list[Row]:
    return await couples.admin.fetch(
        "select m.role, m.content, m.status from app.messages m "
        "where m.couple_id = $1 order by m.id",
        couple.id,
    )


async def test_the_pet_reacts_first_and_its_text_grows_whole_words_at_a_time(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    cmd = command(couple.actor(couple.bruno), couple.pet_of_alice.id)

    events = await events_of(db, cmd, FakePetVoice(HELLO))

    assert events == [
        TurnState(Emotion.HAPPY, Animation.HAPPY),
        # The voice writes two words at a time; five of those it has written wait.
        TurnText("¡Hola! ¿Me"),
        TurnText("¡Hola! ¿Me has traído"),
        TurnText("¡Hola! ¿Me has traído tortilla? Llevo"),
        TurnText("¡Hola! ¿Me has traído tortilla? Llevo todo"),
        TurnEnd(TurnResult(turn=HELLO, mode=ChatMode.NORMAL, fallback=None)),
    ]
    kept = await messages_of(couples, couple)
    assert [(m["role"], m["content"], m["status"]) for m in kept] == [
        ("user", "Hola, ¿qué tal?", "done"),
        ("pet", HELLO.text, None),
    ]


async def test_nothing_is_final_until_the_end(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    queue = FakeJobQueue()
    stream = await open_stream(
        db,
        command(couple.actor(couple.bruno), couple.pet_of_alice.id),
        FakePetVoice(HELLO),
        queue=queue,
    )

    async for event in stream:
        if isinstance(event, TurnText):
            # The pet is half-way through its sentence: the message waits, no answer
            # is kept and the worker has nothing to read.
            kept = await messages_of(couples, couple)
            assert [(m["role"], m["status"]) for m in kept] == [("user", "pending")]
            assert queue.jobs == []

    assert [m["role"] for m in await messages_of(couples, couple)] == ["user", "pet"]
    assert len(queue.jobs) == 1
    assert isinstance(queue.jobs[0], TurnRecorded)


async def test_the_buttons_come_with_the_end_only_and_are_the_ones_the_engine_accepts(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    ask = ProposedAction(ActionKind.ASK_FOOD, FoodKey.TORTILLA)
    asks = Turn(Emotion.HAPPY, Animation.HAPPY, "¿Me haces tortilla?", (ask,))

    events = await events_of(
        db,
        command(couple.actor(couple.bruno), couple.pet_of_alice.id),
        FakePetVoice(asks),
    )

    *before, end = events
    assert all(isinstance(event, TurnState | TurnText) for event in before)
    assert isinstance(end, TurnEnd)
    assert end.result.turn.proposed_actions == (ask,)


async def test_a_failure_half_way_is_the_fixed_phrase_and_the_turn_is_not_kept(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    queue = FakeJobQueue()
    voice = FakePetVoice(HELLO, break_after=4)

    events = await events_of(
        db,
        command(couple.actor(couple.bruno), couple.pet_of_alice.id),
        voice,
        queue=queue,
    )

    fixed = fallback_turn(FallbackReason.VOICE_FAILED)
    assert events == [
        TurnState(Emotion.HAPPY, Animation.HAPPY),
        TurnText("¡Hola! ¿Me"),
        TurnReplacement(
            TurnResult(
                turn=fixed, mode=ChatMode.NORMAL, fallback=FallbackReason.VOICE_FAILED
            )
        ),
    ]
    kept = await messages_of(couples, couple)
    # What was shown is nowhere: the pet's message is the fixed phrase, and the message
    # it answers is a failed one.
    assert [(m["role"], m["status"], m["content"]) for m in kept] == [
        ("user", "failed", "Hola, ¿qué tal?"),
        ("pet", None, fixed.text),
    ]
    assert queue.jobs == []


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (VoiceFailure.FAILED, FallbackReason.VOICE_FAILED),
        (VoiceFailure.TIMED_OUT, FallbackReason.TIMED_OUT),
        (VoiceFailure.REFUSED, FallbackReason.REFUSED),
    ],
)
async def test_a_voice_that_gives_nothing_is_a_replacement_not_an_error(
    couples: Couples,
    db: PostgresDatabase,
    failure: VoiceFailure,
    reason: FallbackReason,
) -> None:
    couple = await couples.create()

    events = await events_of(
        db,
        command(couple.actor(couple.bruno), couple.pet_of_alice.id),
        FakePetVoice(HELLO, error=failure),
    )

    assert events == [
        TurnReplacement(
            TurnResult(
                turn=fallback_turn(reason), mode=ChatMode.NORMAL, fallback=reason
            )
        )
    ]
    kept = await messages_of(couples, couple)
    assert [(m["role"], m["status"]) for m in kept] == [
        ("user", "failed"),
        ("pet", None),
    ]


async def test_an_avoided_topic_is_never_shown_even_half_written(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_sensitive(couples, couple, "Su despido")
    leaky = Turn(
        Emotion.SAD,
        Animation.SAD,
        "Ay, qué día tan largo ha sido hoy, y además lo de su despido fue duro…",
    )

    events = await events_of(
        db,
        command(couple.actor(couple.bruno), couple.pet_of_alice.id),
        FakePetVoice(leaky),
    )

    shown = [event.text for event in events if isinstance(event, TurnText)]
    assert shown  # it did start to speak
    assert not any("despido" in text.lower() for text in shown)
    *_, last = events
    assert isinstance(last, TurnReplacement)
    assert last.result.fallback is FallbackReason.AVOIDED_TOPIC
    # No tell: the phrase is the one of a failure.
    assert last.result.turn == fallback_turn(FallbackReason.VOICE_FAILED)


async def test_a_topic_of_many_words_shows_none_of_itself_before_it_is_cut(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_sensitive(couples, couple, "El despido de su padre el año pasado")
    leaky = Turn(
        Emotion.SAD,
        Animation.SAD,
        "Ay, qué dolor fue el despido de su padre el año pasado, qué duro fue todo",
    )

    events = await events_of(
        db,
        command(couple.actor(couple.bruno), couple.pet_of_alice.id),
        FakePetVoice(leaky),
    )

    shown = [event.text for event in events if isinstance(event, TurnText)]
    assert not any("padre" in text for text in shown)
    *_, last = events
    assert isinstance(last, TurnReplacement)
    assert last.result.fallback is FallbackReason.AVOIDED_TOPIC


async def test_a_topic_that_is_the_last_word_is_caught_by_the_whole_turn(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_sensitive(couples, couple, "Su despido")
    leaky = Turn(Emotion.SAD, Animation.SAD, "Ay, lo de su despido")

    events = await events_of(
        db,
        command(couple.actor(couple.bruno), couple.pet_of_alice.id),
        FakePetVoice(leaky),
    )

    assert not any(
        "despido" in event.text.lower()
        for event in events
        if isinstance(event, TurnText)
    )
    *_, last = events
    assert isinstance(last, TurnReplacement)


async def test_repeating_a_done_message_gets_its_turn_at_once_without_another_answer(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    cmd = command(couple.actor(couple.bruno), couple.pet_of_alice.id, key="m-1")
    voice = FakePetVoice(HELLO)
    await events_of(db, cmd, voice)

    again = await events_of(db, cmd, voice)

    assert again == [
        TurnEnd(TurnResult(turn=HELLO, mode=ChatMode.NORMAL, fallback=None))
    ]
    assert len(voice.requests) == 1


async def test_repeating_a_failed_message_gets_the_fixed_phrase_as_a_replacement(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    cmd = command(couple.actor(couple.bruno), couple.pet_of_alice.id, key="m-1")
    await events_of(db, cmd, FakePetVoice(HELLO, error=VoiceFailure.FAILED))

    again = await events_of(db, cmd, FakePetVoice(HELLO))

    [only] = again
    assert isinstance(only, TurnReplacement)
    assert only.result.fallback is FallbackReason.VOICE_FAILED


async def test_a_message_still_in_flight_is_refused_before_anything_is_streamed(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    cmd = command(couple.actor(couple.bruno), couple.pet_of_alice.id, key="m-1")
    voice = FakePetVoice(HELLO, gate=asyncio.Event())
    first = asyncio.create_task(events_of(db, cmd, voice))
    await voice.entered.wait()

    with pytest.raises(TurnInProgressError):
        await open_stream(db, cmd, voice)
    voice.release()

    assert (await first)[-1] == TurnEnd(
        TurnResult(turn=HELLO, mode=ChatMode.NORMAL, fallback=None)
    )
    assert len(voice.requests) == 1


async def test_only_the_people_of_the_pet_open_a_stream(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    stranger = await couples.create()

    for user in (stranger.alice, stranger.bruno):
        with pytest.raises(PetNotFoundError):
            await open_stream(
                db,
                command(stranger.actor(user), couple.pet_of_alice.id),
                FakePetVoice(HELLO),
            )


class BrokenStreamVoice:
    """A voice whose adapter has a bug half-way: it raises what nobody expected."""

    async def reply(self, request: VoiceRequest, *, deadline: datetime) -> VoiceReply:
        del request, deadline
        raise RuntimeError("a bug in the adapter")

    async def stream(
        self, request: VoiceRequest, *, deadline: datetime
    ) -> AsyncGenerator[VoicePart]:
        del request, deadline
        yield VoiceState(Emotion.HAPPY, Animation.HAPPY)
        raise RuntimeError("a bug in the adapter")


async def test_an_unexpected_failure_half_way_is_a_replacement_not_a_stuck_message(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    cmd = command(couple.actor(couple.bruno), couple.pet_of_alice.id, key="m-1")

    events = await events_of(db, cmd, BrokenStreamVoice())

    *_, last = events
    assert isinstance(last, TurnReplacement)
    assert last.result.fallback is FallbackReason.VOICE_FAILED
    kept = await messages_of(couples, couple)
    assert [(m["role"], m["status"]) for m in kept] == [
        ("user", "failed"),
        ("pet", None),
    ]


class LateClock:
    """T0 for the first transaction; every later reading is almost at the end of the
    turn's budget."""

    def __init__(self) -> None:
        self.readings = 0

    def now(self) -> datetime:
        self.readings += 1
        if self.readings == 1:
            return T0
        return T0 + TURN_BUDGET - timedelta(milliseconds=100)


async def test_a_voice_that_outlasts_the_budget_is_a_timed_out_replacement(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    silent = FakePetVoice(HELLO, gate=asyncio.Event())
    cmd = command(couple.actor(couple.bruno), couple.pet_of_alice.id)

    stream = await stream_turn(
        cmd, db=db, voice=silent, queue=FakeJobQueue(), clock=LateClock()
    )
    events = await asyncio.wait_for(_collect(stream), timeout=5)

    [only] = events
    assert isinstance(only, TurnReplacement)
    assert only.result.fallback is FallbackReason.TIMED_OUT


async def _collect(stream: AsyncIterator[TurnEvent]) -> list[TurnEvent]:
    return [event async for event in stream]


async def test_a_voice_that_raises_a_voice_error_after_its_text_is_the_fixed_phrase(
    couples: Couples, db: PostgresDatabase
) -> None:
    # The adapter's own failure (a cut connection, a truncated answer) after the text
    # began: the same replacement, and the voice is not asked again.
    couple = await couples.create()
    voice = FakePetVoice(HELLO, break_after=2, break_with=VoiceFailure.TIMED_OUT)

    events = await events_of(
        db, command(couple.actor(couple.bruno), couple.pet_of_alice.id), voice
    )

    *_, last = events
    assert isinstance(last, TurnReplacement)
    assert last.result.fallback is FallbackReason.TIMED_OUT
    assert len(voice.requests) == 1
