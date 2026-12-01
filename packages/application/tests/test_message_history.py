"""The caretaker's whole history with a pet, against local Supabase with real RLS: every
conversation of theirs, paged backwards, and a message found by its key to recover an
answer. Only who talked reads it; the voice and the clock are doubles."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import API_URL, Couples

from twochi_application.actors import UserActor
from twochi_application.care import PetNotFoundError
from twochi_application.chat import TakeTurn, take_turn
from twochi_application.history import (
    MessageNotFoundError,
    get_message,
    list_messages,
)
from twochi_application.ports import MessageRole, MessageStatus
from twochi_application.testing import FakePetVoice, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_domain.chat import CLAIM_TIMEOUT, CONVERSATION_IDLE, HISTORY_PAGE_SIZE
from twochi_domain.ids import PetId
from twochi_domain.turn import Animation, Emotion, Turn

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
HELLO = Turn(Emotion.HAPPY, Animation.HAPPY, "¡Hola! ¿Me has traído tortilla?")


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def say(
    db: PostgresDatabase,
    actor: UserActor,
    pet_id: PetId,
    text: str,
    *,
    key: str | None = None,
    at: datetime = T0,
) -> None:
    command = TakeTurn(
        actor=actor, pet_id=pet_id, client_message_id=key or str(uuid4()), text=text
    )
    await take_turn(command, db=db, voice=FakePetVoice(HELLO), clock=FixedClock(at))


def apart(n: int) -> datetime:
    """The moment of the n-th conversation: each one starts after the last closed."""
    return T0 + n * (CONVERSATION_IDLE + timedelta(minutes=1))


async def test_the_history_pages_back_through_every_conversation_in_order(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    # Each message opens a conversation of its own, and a turn is two messages.
    turns = HISTORY_PAGE_SIZE // 2 + 2
    for n in range(turns):
        await say(db, bruno, pet, f"mensaje {n}", at=apart(n))
    now = FixedClock(apart(turns))

    newest = await list_messages(bruno, pet, before=None, db=db, clock=now)
    assert newest.next_before is not None
    older = await list_messages(bruno, pet, before=newest.next_before, db=db, clock=now)

    pages = [*older.messages, *newest.messages]
    assert len(newest.messages) == HISTORY_PAGE_SIZE
    assert older.next_before is None
    assert [m.text for m in pages if m.role is MessageRole.USER] == [
        f"mensaje {n}" for n in range(turns)
    ]
    # Oldest first within each page and across them, with nothing twice.
    ids = [m.id for m in pages]
    assert ids == sorted(set(ids))
    assert len(pages) == 2 * turns


async def test_a_short_history_is_one_page_with_nothing_before_it(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    await say(db, bruno, pet, "Hola")

    page = await list_messages(bruno, pet, before=None, db=db, clock=FixedClock(T0))
    nothing = await list_messages(
        bruno, pet, before=page.messages[0].id, db=db, clock=FixedClock(T0)
    )

    assert [(m.role, m.text) for m in page.messages] == [
        (MessageRole.USER, "Hola"),
        (MessageRole.PET, HELLO.text),
    ]
    assert page.messages[1].animation is Animation.HAPPY
    assert page.next_before is None
    assert nothing.messages == ()
    assert nothing.next_before is None


async def test_a_forgotten_message_stays_in_the_history(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    await say(db, bruno, pet, "Me llamo Bruno")
    await couples.admin.execute(
        "update app.messages set forgotten_at = now() where couple_id = $1",
        couple.id,
    )

    page = await list_messages(bruno, pet, before=None, db=db, clock=FixedClock(T0))

    assert [m.text for m in page.messages] == ["Me llamo Bruno", HELLO.text]


async def test_the_history_is_only_the_callers(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    pet = ours.pet_of_alice.id
    await say(db, ours.actor(ours.bruno), pet, "Hola")
    alice = ours.actor(ours.alice)

    # Alice is the person the pet represents: she has no chat with it yet (TWO-70).
    with pytest.raises(PetNotFoundError):
        await list_messages(alice, pet, before=None, db=db, clock=FixedClock(T0))
    with pytest.raises(PetNotFoundError):
        await list_messages(
            theirs.actor(theirs.bruno), pet, before=None, db=db, clock=FixedClock(T0)
        )


async def test_a_message_is_found_by_its_key_with_the_pets_answer(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    await say(db, bruno, pet, "Hola", key="m-1")

    found = await get_message(bruno, pet, "m-1", db=db, clock=FixedClock(T0))

    assert (found.message.role, found.message.text, found.message.status) == (
        MessageRole.USER,
        "Hola",
        MessageStatus.DONE,
    )
    assert found.reply is not None
    assert (found.reply.role, found.reply.text) == (MessageRole.PET, HELLO.text)
    assert found.reply.emotion is Emotion.HAPPY


async def test_a_message_the_pet_has_not_answered_comes_without_a_reply(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    await couples.admin.execute(
        "with conversation as ("
        "  insert into app.conversations (couple_id, pet_id, user_id, mode, "
        "    started_at, last_message_at) "
        "  values ($1, $2, $3, 'normal', $4, $4) returning id"
        ") insert into app.messages (couple_id, conversation_id, user_id, role, "
        "  content, status, client_message_id, created_at) "
        "select $1, id, $3, 'user', 'Hola', 'pending', 'm-1', $4 from conversation",
        couple.id,
        pet,
        couple.bruno,
        T0,
    )

    waiting = await get_message(bruno, pet, "m-1", db=db, clock=FixedClock(T0))
    lost = await get_message(
        bruno,
        pet,
        "m-1",
        db=db,
        clock=FixedClock(T0 + CLAIM_TIMEOUT + timedelta(seconds=1)),
    )

    assert (waiting.message.status, waiting.reply) == (MessageStatus.PENDING, None)
    assert (lost.message.status, lost.reply) == (MessageStatus.FAILED, None)


async def test_nobody_finds_another_persons_message_by_its_key(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    pet = ours.pet_of_alice.id
    await say(db, ours.actor(ours.bruno), pet, "Hola", key="m-1")
    clock = FixedClock(T0)

    # The key is Bruno's: nobody else gets it, nor Bruno on a pet it was not said to.
    with pytest.raises(MessageNotFoundError):
        await get_message(ours.actor(ours.bruno), pet, "unknown", db=db, clock=clock)
    with pytest.raises(PetNotFoundError):
        await get_message(ours.actor(ours.alice), pet, "m-1", db=db, clock=clock)
    with pytest.raises(PetNotFoundError):
        await get_message(theirs.actor(theirs.bruno), pet, "m-1", db=db, clock=clock)
    with pytest.raises(MessageNotFoundError):
        await get_message(
            ours.actor(ours.bruno), ours.pet_of_bruno.id, "m-1", db=db, clock=clock
        )


async def test_a_key_another_couple_used_finds_nothing(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    other = await couples.create()
    await say(db, other.actor(other.bruno), other.pet_of_alice.id, "Hola", key="m-1")

    with pytest.raises(MessageNotFoundError):
        await get_message(
            couple.actor(couple.bruno),
            couple.pet_of_alice.id,
            "m-1",
            db=db,
            clock=FixedClock(T0),
        )
