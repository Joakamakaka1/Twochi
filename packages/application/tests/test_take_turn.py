"""The chat's first turn against local Supabase with real RLS; the clock and the voice
are doubles.

The caretaker writes, the message is claimed as pending, the voice answers outside any
transaction and the pet's message is stored with the Ficha's version it heard. A retry
never pays another answer, a failure is a fixed phrase, and a partner's sensitive topic
reaches the voice only as a topic the pet avoids.
"""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from conftest import API_URL, Couples, TestCouple

from twochi_application.actors import UserActor
from twochi_application.care import (
    ApplyCareAction,
    IdempotencyKeyReusedError,
    PetNotFoundError,
    apply_care_action,
)
from twochi_application.chat import (
    TakeTurn,
    TurnInProgressError,
    TurnResult,
    take_turn,
)
from twochi_application.fallbacks import FallbackReason, fallback_turn
from twochi_application.ports import (
    ChatSetting,
    MessageRole,
    PetVoice,
    VoiceFailure,
    VoicePart,
    VoiceReply,
    VoiceRequest,
    VoiceUsage,
)
from twochi_application.testing import FakeJobQueue, FakePetVoice, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_data.sql import Row
from twochi_domain.care import CareAction
from twochi_domain.catalog import ActivityKey, FoodKey
from twochi_domain.chat import (
    CLAIM_TIMEOUT,
    CONVERSATION_IDLE,
    TURN_BUDGET,
    ChatMode,
)
from twochi_domain.ids import PetId
from twochi_domain.needs import Need
from twochi_domain.turn import ActionKind, Animation, Emotion, ProposedAction, Turn

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
HELLO = Turn(Emotion.HAPPY, Animation.HAPPY, "¡Hola! ¿Me has traído tortilla?")


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def turn(
    db: PostgresDatabase,
    actor: UserActor,
    pet_id: PetId,
    voice: PetVoice,
    *,
    text: str = "Hola, ¿qué tal?",
    key: str | None = None,
    at: datetime = T0,
) -> TurnResult:
    command = TakeTurn(
        actor=actor,
        pet_id=pet_id,
        client_message_id=key or str(uuid4()),
        text=text,
    )
    return await take_turn(
        command, db=db, voice=voice, queue=FakeJobQueue(), clock=FixedClock(at)
    )


async def add_trait(
    couples: Couples,
    couple: TestCouple,
    content: str,
    *,
    category: str = "likes",
    at: datetime = T0 - timedelta(days=1),
) -> None:
    """A trait Alice wrote about herself, on the pet Bruno cares for."""
    await couples.admin.execute(
        "insert into app.persona_traits (couple_id, pet_id, author_user_id, "
        "perspective, category, content, idempotency_key, created_at) "
        "values ($1, $2, $3, 'self', $4, $5, $6, $7)",
        couple.id,
        couple.pet_of_alice.id,
        couple.alice,
        category,
        content,
        str(uuid4()),
        at,
    )


async def rows(couples: Couples, query: str, *args: object) -> list[Row]:
    return await couples.admin.fetch(query, *args)


async def messages_of(couples: Couples, couple: TestCouple) -> list[Row]:
    return await rows(
        couples,
        "select m.role, m.content, m.status, m.emotion, m.animation, "
        "m.persona_version_id, m.model, m.reply_to, c.pet_id, c.mode "
        "from app.messages m join app.conversations c on c.id = m.conversation_id "
        "where m.couple_id = $1 order by m.id",
        couple.id,
    )


async def test_the_caretaker_hears_the_pet_and_both_messages_are_kept(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    voice = FakePetVoice(HELLO)

    result = await turn(db, couple.actor(couple.bruno), couple.pet_of_alice.id, voice)

    assert result == TurnResult(turn=HELLO, mode=ChatMode.NORMAL, fallback=None)
    kept = await messages_of(couples, couple)
    assert [(m["role"], m["content"], m["status"]) for m in kept] == [
        ("user", "Hola, ¿qué tal?", "done"),
        ("pet", HELLO.text, None),
    ]
    assert kept[1]["emotion"] == "happy"
    assert kept[1]["animation"] == "happy"
    assert kept[1]["model"] == "fake"
    assert kept[1]["persona_version_id"] is not None
    assert kept[0]["pet_id"] == couple.pet_of_alice.id
    assert kept[0]["mode"] == "normal"


async def test_the_voice_hears_the_ficha_with_a_sensitive_topic_as_one_it_avoids(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_trait(couples, couple, "Le encanta el mar")
    await add_trait(couples, couple, "Su despido", category="sensitive")
    voice = FakePetVoice(HELLO)

    await turn(db, couple.actor(couple.bruno), couple.pet_of_alice.id, voice)

    persona = voice.requests[0].persona
    assert "Le encanta el mar" in persona.text
    assert persona.avoided == ("Su despido",)
    assert persona.text.index("Su despido") > persona.text.index("Temas que evita")
    assert voice.requests[0].message == "Hola, ¿qué tal?"
    assert voice.requests[0].pet.pet.id == couple.pet_of_alice.id


async def test_the_ficha_version_is_reused_until_the_ficha_changes(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    await add_trait(couples, couple, "Le encanta el mar")
    voice = FakePetVoice(HELLO)

    await turn(db, bruno, pet, voice)
    await turn(db, bruno, pet, voice, at=T0 + timedelta(minutes=1))
    await add_trait(couples, couple, "Odia el cilantro", category="dislikes")
    await turn(db, bruno, pet, voice, at=T0 + timedelta(minutes=2))

    kept = await messages_of(couples, couple)
    versions = [m["persona_version_id"] for m in kept if m["role"] == "pet"]
    assert versions[0] == versions[1] != versions[2]
    numbers = await rows(
        couples,
        "select version from app.persona_versions where pet_id = $1 order by version",
        pet,
    )
    assert [n["version"] for n in numbers] == [1, 2]


async def test_repeating_a_done_message_returns_it_without_another_answer(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    voice = FakePetVoice(HELLO)

    first = await turn(db, bruno, couple.pet_of_alice.id, voice, key="m-1")
    again = await turn(db, bruno, couple.pet_of_alice.id, voice, key="m-1")

    assert again == first
    assert len(voice.requests) == 1
    assert len(await messages_of(couples, couple)) == 2


async def test_repeating_a_message_still_in_flight_is_refused_as_in_progress(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    voice = FakePetVoice(HELLO, gate=asyncio.Event())

    first = asyncio.create_task(
        turn(db, bruno, couple.pet_of_alice.id, voice, key="m-1")
    )
    await voice.entered.wait()
    with pytest.raises(TurnInProgressError):
        await turn(db, bruno, couple.pet_of_alice.id, voice, key="m-1")
    voice.release()

    assert (await first).turn == HELLO
    assert len(voice.requests) == 1


async def test_a_key_reused_for_another_text_is_refused(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    voice = FakePetVoice(HELLO)
    await turn(db, bruno, couple.pet_of_alice.id, voice, key="m-1")

    with pytest.raises(IdempotencyKeyReusedError):
        await turn(db, bruno, couple.pet_of_alice.id, voice, key="m-1", text="Otra")


async def test_only_the_people_of_the_pet_talk_to_it(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    voice = FakePetVoice(HELLO)

    # Alice, the person the pet represents, has the mirror (TWO-70): another couple's
    # people have nothing.
    with pytest.raises(PetNotFoundError):
        await turn(db, theirs.actor(theirs.alice), ours.pet_of_alice.id, voice)
    with pytest.raises(PetNotFoundError):
        await turn(db, theirs.actor(theirs.bruno), ours.pet_of_alice.id, voice)
    with pytest.raises(PetNotFoundError):
        await turn(db, ours.actor(ours.bruno), PetId(uuid4()), voice)

    assert voice.requests == []
    assert await messages_of(couples, ours) == []


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (VoiceFailure.FAILED, FallbackReason.VOICE_FAILED),
        (VoiceFailure.TIMED_OUT, FallbackReason.TIMED_OUT),
        (VoiceFailure.REFUSED, FallbackReason.REFUSED),
    ],
)
async def test_a_failing_voice_gives_the_fixed_phrase_and_changes_nothing(
    couples: Couples,
    db: PostgresDatabase,
    failure: VoiceFailure,
    reason: FallbackReason,
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    voice = FakePetVoice(HELLO, error=failure)

    result = await turn(db, bruno, couple.pet_of_alice.id, voice, key="m-1")
    again = await turn(db, bruno, couple.pet_of_alice.id, voice, key="m-1")

    assert result == TurnResult(
        turn=fallback_turn(reason), mode=ChatMode.NORMAL, fallback=reason
    )
    assert again.turn == result.turn
    assert again.fallback is not None
    assert len(voice.requests) == 1
    kept = await messages_of(couples, couple)
    # The fixed phrase is the pet's answer, with the Ficha it would have heard; why it
    # failed is nowhere the speaker reads.
    assert [(m["role"], m["status"], m["content"]) for m in kept] == [
        ("user", "failed", "Hola, ¿qué tal?"),
        ("pet", None, fallback_turn(reason).text),
    ]
    assert kept[1]["persona_version_id"] is not None
    assert kept[1]["model"] is None


async def test_a_message_left_pending_past_its_timeout_counts_as_lost(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    voice = FakePetVoice(HELLO, gate=asyncio.Event())
    first = asyncio.create_task(
        turn(db, bruno, couple.pet_of_alice.id, voice, key="m-1")
    )
    await voice.entered.wait()

    late = T0 + CLAIM_TIMEOUT + timedelta(seconds=1)
    result = await turn(db, bruno, couple.pet_of_alice.id, voice, key="m-1", at=late)
    voice.release()
    await first

    assert result.fallback is FallbackReason.VOICE_FAILED
    assert result.turn == fallback_turn(FallbackReason.VOICE_FAILED)
    assert len(voice.requests) == 1
    kept = await messages_of(couples, couple)
    assert [(m["role"], m["status"]) for m in kept] == [
        ("user", "failed"),
        ("pet", None),
    ]
    assert kept[1]["content"] == fallback_turn(FallbackReason.VOICE_FAILED).text


async def test_an_answer_that_repeats_an_avoided_topic_becomes_the_fixed_phrase(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_trait(couples, couple, "Su despido", category="sensitive")
    leaky = Turn(Emotion.SAD, Animation.SAD, "Ay, lo de su despido fue duro…")

    result = await turn(
        db, couple.actor(couple.bruno), couple.pet_of_alice.id, FakePetVoice(leaky)
    )

    assert result.fallback is FallbackReason.AVOIDED_TOPIC
    # The caretaker cannot tell this phrase from a failure: no oracle on the topics.
    assert result.turn == fallback_turn(FallbackReason.VOICE_FAILED)
    assert "despido" not in result.turn.text.lower()
    kept = await messages_of(couples, couple)
    assert [(m["role"], m["status"]) for m in kept] == [
        ("user", "failed"),
        ("pet", None),
    ]
    assert "despido" not in str(kept[1]["content"]).lower()


ASK_TORTILLA = ProposedAction(ActionKind.ASK_FOOD, FoodKey.TORTILLA)
ASK_BALL = ProposedAction(ActionKind.ASK_PLAY, ActivityKey.BALL)
ASK_BATH = ProposedAction(ActionKind.ASK_BATH)
ASK_PET = ProposedAction(ActionKind.ASK_PET)
ASK_SLEEP = ProposedAction(ActionKind.ASK_SLEEP)


def asking(*proposals: ProposedAction) -> FakePetVoice:
    return FakePetVoice(
        Turn(Emotion.HAPPY, Animation.HAPPY, "¿Me haces tortilla?", proposals)
    )


async def dropped_of_the_last_answer(
    couples: Couples, couple: TestCouple
) -> list[dict[str, object]]:
    found = await rows(
        couples,
        "select dropped_actions::text as dropped from app.messages "
        "where couple_id = $1 and role = 'pet' order by id desc limit 1",
        couple.id,
    )
    return json.loads(str(found[0]["dropped"]))


async def test_what_the_engine_would_accept_comes_back_as_a_button(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    voice = asking(ASK_TORTILLA)

    result = await turn(
        db, couple.actor(couple.bruno), couple.pet_of_alice.id, voice, key="m-1"
    )

    assert result.turn.proposed_actions == (ASK_TORTILLA,)
    assert result.turn.text == "¿Me haces tortilla?"
    assert await dropped_of_the_last_answer(couples, couple) == []
    # A retry of the same message gets the same buttons and no other answer.
    again = await turn(
        db, couple.actor(couple.bruno), couple.pet_of_alice.id, voice, key="m-1"
    )
    assert again.turn.proposed_actions == (ASK_TORTILLA,)
    assert len(voice.requests) == 1


async def test_a_proposal_the_engine_would_refuse_now_is_dropped_and_noted(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(
        needs_of_alices_pet={Need.HUNGER: 40, Need.ENERGY: 5}, updated_at=T0
    )

    result = await turn(
        db,
        couple.actor(couple.bruno),
        couple.pet_of_alice.id,
        asking(ASK_BALL, ASK_TORTILLA),
    )

    # Too tired to play: only the food stays.
    assert result.turn.proposed_actions == (ASK_TORTILLA,)
    assert await dropped_of_the_last_answer(couples, couple) == [
        {
            "kind": "ask_play",
            "item": "ball",
            "reason": "refused",
            "rejection": "too_tired",
        }
    ]


async def test_a_sleeping_pet_offers_no_food(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    await couples.admin.execute(
        "update app.pets set asleep = true where id = $1", couple.pet_of_alice.id
    )

    result = await turn(
        db,
        couple.actor(couple.bruno),
        couple.pet_of_alice.id,
        asking(ASK_TORTILLA),
    )

    assert result.turn.proposed_actions == ()
    assert result.fallback is None
    assert result.turn.text == "¿Me haces tortilla?"


async def test_a_need_already_full_offers_no_button_for_it(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 100}, updated_at=T0)

    result = await turn(
        db,
        couple.actor(couple.bruno),
        couple.pet_of_alice.id,
        asking(ASK_TORTILLA),
    )

    assert result.turn.proposed_actions == ()
    assert [d["reason"] for d in await dropped_of_the_last_answer(couples, couple)] == [
        "no_effect"
    ]


async def test_never_more_than_two_buttons(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(
        needs_of_alices_pet={Need.HUNGER: 20, Need.HYGIENE: 20, Need.AFFECTION: 20},
        updated_at=T0,
    )

    result = await turn(
        db,
        couple.actor(couple.bruno),
        couple.pet_of_alice.id,
        asking(ASK_TORTILLA, ASK_BATH, ASK_PET, ASK_SLEEP),
    )

    assert result.turn.proposed_actions == (ASK_TORTILLA, ASK_BATH)
    assert [d["kind"] for d in await dropped_of_the_last_answer(couples, couple)] == [
        "ask_pet",
        "ask_sleep",
    ]


async def test_a_stored_button_with_an_item_the_catalogue_lost_is_not_offered(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    voice = asking(ASK_TORTILLA, ASK_BATH)
    await turn(db, couple.actor(couple.bruno), couple.pet_of_alice.id, voice, key="m-1")
    await couples.admin.execute(
        "update app.messages set proposed_actions = $2::jsonb "
        "where couple_id = $1 and role = 'pet'",
        couple.id,
        json.dumps(
            [{"kind": "ask_food", "item": "pho"}, {"kind": "ask_bath", "item": None}]
        ),
    )

    again = await turn(
        db, couple.actor(couple.bruno), couple.pet_of_alice.id, voice, key="m-1"
    )

    assert again.turn.proposed_actions == (ASK_BATH,)


async def test_a_turn_with_proposals_changes_no_need_and_writes_no_event(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    state = (
        "select p.asleep, n.need, n.value, n.updated_at from app.pets p "
        "join app.pet_needs n on n.pet_id = p.id where p.id = $1 order by n.need"
    )
    before = await rows(couples, state, couple.pet_of_alice.id)

    result = await turn(
        db,
        couple.actor(couple.bruno),
        couple.pet_of_alice.id,
        asking(ASK_TORTILLA, ASK_SLEEP),
    )

    assert result.turn.proposed_actions == (ASK_TORTILLA, ASK_SLEEP)
    assert await rows(couples, state, couple.pet_of_alice.id) == before
    events = await rows(
        couples,
        "select count(*) as n from app.pet_events where pet_id = $1",
        couple.pet_of_alice.id,
    )
    assert events[0]["n"] == 0


async def test_tapping_a_button_twice_applies_the_care_once(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    bruno = couple.actor(couple.bruno)
    result = await turn(
        db, bruno, couple.pet_of_alice.id, asking(ASK_TORTILLA), key="m-1"
    )
    (button,) = result.turn.proposed_actions

    # The front sends the button as the care route takes it, with one key per tap.
    tap = ApplyCareAction(
        actor=bruno,
        pet_id=couple.pet_of_alice.id,
        action=CareAction.FEED,
        idempotency_key="tap-1",
        item_key=button.item,
    )
    first = await apply_care_action(tap, db=db, clock=FixedClock(T0))
    second = await apply_care_action(tap, db=db, clock=FixedClock(T0))

    assert first.applied
    assert second.applied
    assert first.reaction is not None
    assert first.reaction == second.reaction
    hunger = await rows(
        couples,
        "select value from app.pet_needs where pet_id = $1 and need = 'hunger'",
        couple.pet_of_alice.id,
    )
    assert hunger[0]["value"] == 70
    events = await rows(
        couples,
        "select count(*) as n from app.pet_events where pet_id = $1",
        couple.pet_of_alice.id,
    )
    assert events[0]["n"] == 1


async def test_the_voice_hears_the_open_conversation_and_a_new_one_starts_later(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    voice = FakePetVoice(HELLO)

    await turn(db, bruno, pet, voice, text="Primero")
    await turn(db, bruno, pet, voice, text="Segundo", at=T0 + CONVERSATION_IDLE)
    later = T0 + 2 * CONVERSATION_IDLE + timedelta(seconds=1)
    await turn(db, bruno, pet, voice, text="Tercero", at=later)

    heard = [[(line.role, line.text) for line in r.history] for r in voice.requests]
    assert heard[0] == []
    assert heard[1] == [(MessageRole.USER, "Primero"), (MessageRole.PET, HELLO.text)]
    assert heard[2] == []
    conversations = await rows(
        couples,
        "select count(*) as n from app.conversations where couple_id = $1",
        couple.id,
    )
    assert conversations[0]["n"] == 2


async def test_a_turn_never_changes_the_pet(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(updated_at=T0)
    before = await rows(
        couples,
        "select need, value, updated_at from app.pet_needs where pet_id = $1 "
        "order by need",
        couple.pet_of_alice.id,
    )

    await turn(
        db, couple.actor(couple.bruno), couple.pet_of_alice.id, FakePetVoice(HELLO)
    )

    after = await rows(
        couples,
        "select need, value, updated_at from app.pet_needs where pet_id = $1 "
        "order by need",
        couple.pet_of_alice.id,
    )
    events = await rows(
        couples,
        "select count(*) as n from app.pet_events where pet_id = $1",
        couple.pet_of_alice.id,
    )
    assert after == before
    assert events[0]["n"] == 0


async def test_repeating_what_the_caretaker_said_is_no_leak_and_no_oracle(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_trait(couples, couple, "Su despido", category="sensitive")
    echo = Turn(Emotion.CALM, Animation.IDLE, "Me dices: ¿y su despido?")

    result = await turn(
        db,
        couple.actor(couple.bruno),
        couple.pet_of_alice.id,
        FakePetVoice(echo),
        text="¿Y su despido?",
    )

    assert result.fallback is None
    assert result.turn.text == echo.text


async def test_an_unexpected_failure_of_the_voice_is_a_fixed_phrase_not_a_stuck_409(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)

    result = await turn(db, bruno, couple.pet_of_alice.id, BrokenPetVoice(), key="m-1")
    again = await turn(
        db, bruno, couple.pet_of_alice.id, FakePetVoice(HELLO), key="m-1"
    )

    assert result.fallback is FallbackReason.VOICE_FAILED
    assert again.fallback is FallbackReason.VOICE_FAILED


class BrokenPetVoice:
    """A voice whose adapter has a bug: it raises what nobody expected."""

    async def reply(self, request: VoiceRequest, *, deadline: datetime) -> VoiceReply:
        del request, deadline
        raise RuntimeError("a bug in the adapter")

    def stream(
        self, request: VoiceRequest, *, deadline: datetime
    ) -> AsyncGenerator[VoicePart]:
        del request, deadline
        raise RuntimeError("a bug in the adapter")


async def stale_claim(couples: Couples, couple: TestCouple, *, answered: bool) -> None:
    """Bruno's message `m-1`, pending since T0, and the pet's answer if `answered`: a
    claim whose request died, or whose answer landed as it was given up."""
    await couples.admin.execute(
        "with conversation as ("
        "  insert into app.conversations (couple_id, pet_id, user_id, mode, "
        "    started_at, last_message_at) "
        "  values ($1, $2, $3, 'normal', $4, $4) returning id"
        "), asked as ("
        "  insert into app.messages (couple_id, conversation_id, user_id, role, "
        "    content, status, client_message_id, created_at) "
        "  select $1, id, $3, 'user', 'Hola, ¿qué tal?', 'pending', 'm-1', $4 "
        "  from conversation returning id, conversation_id"
        ") insert into app.messages (couple_id, conversation_id, user_id, role, "
        "  content, emotion, animation, reply_to, created_at) "
        "select $1, conversation_id, $3, 'pet', $5, 'happy', 'happy', id, $4 "
        "from asked where $6",
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
        T0,
        HELLO.text,
        answered,
    )


async def test_a_lost_claim_that_got_its_answer_returns_that_answer(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await stale_claim(couples, couple, answered=True)
    voice = FakePetVoice(HELLO)

    late = T0 + CLAIM_TIMEOUT + timedelta(seconds=1)
    result = await turn(
        db,
        couple.actor(couple.bruno),
        couple.pet_of_alice.id,
        voice,
        key="m-1",
        at=late,
    )

    assert result.turn == HELLO
    assert voice.requests == []


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "x" * 4001,
        "x" * 501,
        "Hola\x00 ¿qué tal?",
        "I am so hungry, can you make me an omelette?",
        "Como IA, no tengo hambre.",
    ],
)
async def test_a_turn_the_contract_cannot_keep_is_a_fixed_phrase(
    couples: Couples, db: PostgresDatabase, text: str
) -> None:
    couple = await couples.create()
    broken = Turn(Emotion.HAPPY, Animation.HAPPY, text)

    result = await turn(
        db, couple.actor(couple.bruno), couple.pet_of_alice.id, FakePetVoice(broken)
    )

    assert result.fallback is FallbackReason.VOICE_FAILED
    kept = await messages_of(couples, couple)
    assert [(m["role"], m["status"]) for m in kept] == [
        ("user", "failed"),
        ("pet", None),
    ]
    # The pet's message is the fixed phrase, never what the voice returned.
    assert kept[1]["content"] == fallback_turn(FallbackReason.VOICE_FAILED).text


async def test_the_voice_gets_what_is_left_of_the_turns_budget(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    voice = FakePetVoice(HELLO)

    await turn(db, couple.actor(couple.bruno), couple.pet_of_alice.id, voice)

    assert voice.deadlines == [T0 + TURN_BUDGET]


class LateClock:
    """T0 for the first transaction; every later reading is almost at the end of the
    turn's budget, as if the lock and the first transaction had taken nearly all of
    it."""

    def __init__(self) -> None:
        self.readings = 0

    def now(self) -> datetime:
        self.readings += 1
        if self.readings == 1:
            return T0
        return T0 + TURN_BUDGET - timedelta(milliseconds=100)


async def test_a_voice_that_outlasts_what_is_left_of_the_budget_times_out(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    # A voice that never answers: only the use case's own timeout ends the call.
    silent = FakePetVoice(HELLO, gate=asyncio.Event())
    command = TakeTurn(
        actor=couple.actor(couple.bruno),
        pet_id=couple.pet_of_alice.id,
        client_message_id=str(uuid4()),
        text="Hola, ¿qué tal?",
    )

    # With a fresh TURN_BUDGET of timeout it would wait 25 s; what is left is 0.1 s.
    result = await asyncio.wait_for(
        take_turn(
            command, db=db, voice=silent, queue=FakeJobQueue(), clock=LateClock()
        ),
        timeout=5,
    )

    assert result.fallback is FallbackReason.TIMED_OUT


async def test_the_pets_message_keeps_what_produced_it_and_what_it_cost(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    usage = VoiceUsage(
        input_tokens=120,
        output_tokens=80,
        cache_read_tokens=900,
        cache_write_tokens=1100,
        cost_usd=Decimal("0.005330"),
    )
    voice = FakePetVoice(
        HELLO,
        usage=usage,
        model="claude-sonnet-5-5",
        prompt_version="0123456789abcdef",
        latency_ms=2300,
        stop_reason="end_turn",
    )

    await turn(db, couple.actor(couple.bruno), couple.pet_of_alice.id, voice)

    columns = (
        "model",
        "prompt_version",
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "cost_usd",
        "latency_ms",
        "stop_reason",
    )
    kept = await rows(
        couples,
        f"select {', '.join(columns)} from app.messages "  # noqa: S608 - fixed names
        "where couple_id = $1 and role = 'pet'",
        couple.id,
    )
    assert [{column: row[column] for column in columns} for row in kept] == [
        {
            "model": "claude-sonnet-5-5",
            "prompt_version": "0123456789abcdef",
            "input_tokens": 120,
            "output_tokens": 80,
            "cache_read_tokens": 900,
            "cache_write_tokens": 1100,
            "cost_usd": Decimal("0.005330"),
            "latency_ms": 2300,
            "stop_reason": "end_turn",
        }
    ]


async def test_the_voice_hears_the_couples_local_zone_and_who_talks(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    voice = FakePetVoice(HELLO)

    await turn(db, couple.actor(couple.bruno), couple.pet_of_alice.id, voice)

    assert voice.requests[0].setting == ChatSetting(
        timezone="Europe/Madrid", person_name="Alice", speaker_name="Bruno"
    )


async def test_a_turn_over_its_latency_budget_is_kept_and_logged(
    couples: Couples, db: PostgresDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    couple = await couples.create()
    slow = FakePetVoice(HELLO, latency_ms=13_000)

    with caplog.at_level(logging.WARNING, logger="twochi_application.chat"):
        result = await turn(
            db, couple.actor(couple.bruno), couple.pet_of_alice.id, slow
        )

    assert result.fallback is None
    assert result.turn.text == HELLO.text
    assert [r.getMessage().split(":")[0] for r in caplog.records] == [
        "pet turn over budget"
    ]
    # The log tells the numbers, never what was said.
    assert HELLO.text not in caplog.text


def test_a_refusal_sounds_like_any_failure_of_the_voice() -> None:
    # Its own phrase would tell that the Ficha holds something delicate.
    assert fallback_turn(FallbackReason.REFUSED) == fallback_turn(
        FallbackReason.VOICE_FAILED
    )


async def test_what_the_pet_said_before_is_not_what_the_caretaker_said(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    mentions = Turn(Emotion.CALM, Animation.IDLE, "Bien, aunque lo de su despido…")
    await turn(db, bruno, pet, FakePetVoice(mentions), text="¿Qué tal?")
    await add_trait(couples, couple, "Su despido", category="sensitive")

    repeats = Turn(Emotion.SAD, Animation.SAD, "Pues su despido, ya sabes")
    result = await turn(
        db,
        bruno,
        pet,
        FakePetVoice(repeats),
        text="¿Y eso?",
        at=T0 + timedelta(minutes=1),
    )

    assert result.fallback is FallbackReason.AVOIDED_TOPIC


async def add_sample(
    couples: Couples, couple: TestCouple, content: str, *, deleted: bool = False
) -> None:
    """A style sample Alice pasted on her own pet, the one Bruno cares for."""
    await couples.admin.execute(
        "insert into app.style_samples (couple_id, pet_id, author_user_id, content, "
        "idempotency_key, deleted_at) "
        "values ($1, $2, $3, $4, $5, case when $6::boolean then now() end)",
        couple.id,
        couple.pet_of_alice.id,
        couple.alice,
        content,
        str(uuid4()),
        deleted,
    )


async def test_the_voice_hears_the_style_samples_of_the_person_it_represents(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_sample(couples, couple, "jajaja vale, pero tú pagas")
    await add_sample(couples, couple, "esto ya no lo digo", deleted=True)
    voice = FakePetVoice(HELLO)

    await turn(db, couple.actor(couple.bruno), couple.pet_of_alice.id, voice)

    persona = voice.requests[0].persona
    assert "- jajaja vale, pero tú pagas\n" in persona.text
    assert "esto ya no lo digo" not in persona.text
    assert persona.avoided == ()


async def test_a_turn_that_recites_a_stored_style_sample_is_the_fixed_phrase(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_sample(
        couples, couple, "madre mía qué día llevo hoy, no puedo más con todo"
    )
    recites = Turn(
        Emotion.HAPPY,
        Animation.HAPPY,
        "Como diría ella: «madre mía, qué día llevo hoy, no puedo más con todo»",
    )

    result = await turn(
        db, couple.actor(couple.bruno), couple.pet_of_alice.id, FakePetVoice(recites)
    )

    # Like any fault: the caretaker cannot tell a sample from a failure.
    assert result.fallback is FallbackReason.VOICE_FAILED
    assert "no puedo más" not in result.turn.text
