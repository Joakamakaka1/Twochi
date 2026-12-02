"""The buttons of the pet's last answer when the history is read again (TWO-125, ADR
0029), against local Supabase with real RLS: only the newest message brings them, as
the engine would judge them now, and a care the caretaker already gave marks its button
as done. The voice and the clock are doubles."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import API_URL, Couples, TestCouple

from twochi_application.actors import UserActor
from twochi_application.care import ApplyCareAction, apply_care_action
from twochi_application.chat import TakeTurn, take_turn
from twochi_application.history import MessagesPage, get_message, list_messages
from twochi_application.testing import FakeJobQueue, FakePetVoice, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_domain.care import CareAction
from twochi_domain.catalog import ActivityKey, FoodKey
from twochi_domain.ids import PetId
from twochi_domain.needs import Need
from twochi_domain.proposals import OfferedAction
from twochi_domain.turn import ActionKind, Animation, Emotion, ProposedAction, Turn

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
LATER = T0 + timedelta(minutes=10)
ASK_TORTILLA = ProposedAction(ActionKind.ASK_FOOD, FoodKey.TORTILLA)
ASK_BALL = ProposedAction(ActionKind.ASK_PLAY, ActivityKey.BALL)
ASK_SLEEP = ProposedAction(ActionKind.ASK_SLEEP)


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def ask(
    db: PostgresDatabase,
    actor: UserActor,
    pet_id: PetId,
    *proposals: ProposedAction,
    key: str | None = None,
    at: datetime = T0,
) -> str:
    key = key or str(uuid4())
    voice = FakePetVoice(
        Turn(Emotion.HAPPY, Animation.HAPPY, "¿Me haces tortilla?", proposals)
    )
    command = TakeTurn(actor=actor, pet_id=pet_id, client_message_id=key, text="Hola")
    await take_turn(
        command, db=db, voice=voice, queue=FakeJobQueue(), clock=FixedClock(at)
    )
    return key


async def read(
    db: PostgresDatabase, couple: TestCouple, *, at: datetime = LATER
) -> MessagesPage:
    return await list_messages(
        couple.actor(couple.bruno),
        couple.pet_of_alice.id,
        before=None,
        db=db,
        clock=FixedClock(at),
    )


async def give(
    db: PostgresDatabase,
    couple: TestCouple,
    action: CareAction,
    item: FoodKey | ActivityKey | None = None,
    *,
    at: datetime = T0 + timedelta(minutes=1),
) -> None:
    await apply_care_action(
        ApplyCareAction(
            actor=couple.actor(couple.bruno),
            pet_id=couple.pet_of_alice.id,
            action=action,
            idempotency_key=str(uuid4()),
            item_key=item,
        ),
        db=db,
        clock=FixedClock(at),
    )


async def test_the_last_answer_keeps_the_buttons_nobody_tapped(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(
        needs_of_alices_pet={Need.HUNGER: 40, Need.FUN: 40}, updated_at=T0
    )
    await ask(
        db, couple.actor(couple.bruno), couple.pet_of_alice.id, ASK_TORTILLA, ASK_BALL
    )

    page = await read(db, couple)

    assert page.messages[-1].offered == (
        OfferedAction(ASK_TORTILLA),
        OfferedAction(ASK_BALL),
    )


async def test_the_earlier_answers_bring_no_buttons(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    bruno = couple.actor(couple.bruno)
    await ask(db, bruno, couple.pet_of_alice.id, ASK_TORTILLA)
    await ask(db, bruno, couple.pet_of_alice.id, ASK_TORTILLA)

    page = await read(db, couple)

    assert [m.offered for m in page.messages[:-1]] == [(), (), ()]
    assert page.messages[-1].offered == (OfferedAction(ASK_TORTILLA),)


async def test_a_button_the_engine_would_now_refuse_is_not_brought(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    bruno = couple.actor(couple.bruno)
    await ask(db, bruno, couple.pet_of_alice.id, ASK_TORTILLA, ASK_SLEEP)

    await give(db, couple, CareAction.SLEEP)
    page = await read(db, couple)

    # Asleep, the engine refuses to feed it, and the sleep it asked for is done.
    assert page.messages[-1].offered == (OfferedAction(ASK_SLEEP, done=True),)


async def test_a_button_the_caretaker_tapped_comes_back_as_done(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(
        needs_of_alices_pet={Need.HUNGER: 40, Need.FUN: 40}, updated_at=T0
    )
    await ask(
        db, couple.actor(couple.bruno), couple.pet_of_alice.id, ASK_TORTILLA, ASK_BALL
    )

    await give(db, couple, CareAction.FEED, FoodKey.TORTILLA)
    page = await read(db, couple)

    assert page.messages[-1].offered == (
        OfferedAction(ASK_TORTILLA, done=True),
        OfferedAction(ASK_BALL),
    )


async def test_a_care_given_before_the_answer_does_not_do_its_button(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    bruno = couple.actor(couple.bruno)
    await ask(db, bruno, couple.pet_of_alice.id, ASK_TORTILLA)
    await give(db, couple, CareAction.FEED, FoodKey.TORTILLA)

    # The pet asks for the same tortilla again, after the first one was eaten.
    await ask(
        db, bruno, couple.pet_of_alice.id, ASK_TORTILLA, at=T0 + timedelta(minutes=5)
    )
    page = await read(db, couple, at=T0 + timedelta(minutes=6))

    assert page.messages[-1].offered == (OfferedAction(ASK_TORTILLA),)


async def test_only_the_newest_page_brings_buttons(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    bruno = couple.actor(couple.bruno)
    await ask(db, bruno, couple.pet_of_alice.id, ASK_TORTILLA)
    newest = await read(db, couple)

    older = await list_messages(
        bruno,
        couple.pet_of_alice.id,
        before=newest.messages[-1].id,
        db=db,
        clock=FixedClock(LATER),
    )

    assert all(m.offered == () for m in older.messages)


async def test_the_message_found_by_its_key_brings_no_buttons(
    couples: Couples, db: PostgresDatabase
) -> None:
    # The sheet reads the history again once a recovered turn arrives, and that is where
    # its buttons come from.
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    bruno = couple.actor(couple.bruno)
    key = await ask(db, bruno, couple.pet_of_alice.id, ASK_TORTILLA)

    found = await get_message(
        bruno, couple.pet_of_alice.id, key, db=db, clock=FixedClock(LATER)
    )

    assert found.reply is not None
    assert found.reply.offered == ()
