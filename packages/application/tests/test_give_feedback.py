"""«Eso no lo diría» and «me encanta» against local Supabase with real RLS: a verdict
and an optional note on a pet's answer, one per message and person, that only who gave
it reads."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from conftest import API_URL, Couples, TestCouple

from twochi_application.actors import UserActor
from twochi_application.chat import TakeTurn, take_turn
from twochi_application.history import (
    GiveFeedback,
    MessageNotFoundError,
    give_feedback,
    list_messages,
)
from twochi_application.ports import MessageRole
from twochi_application.testing import FakeJobQueue, FakePetVoice, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_data.sql import int_at
from twochi_domain.feedback import Feedback, FeedbackVerdict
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


async def answer_to(
    db: PostgresDatabase, couple: TestCouple, text: str = "Hola"
) -> int:
    """Bruno says something to Alice's pet; the id of the pet's answer."""
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    command = TakeTurn(
        actor=bruno, pet_id=pet, client_message_id=str(uuid4()), text=text
    )
    await take_turn(
        command,
        db=db,
        voice=FakePetVoice(HELLO),
        queue=FakeJobQueue(),
        clock=FixedClock(T0),
    )
    page = await list_messages(bruno, pet, before=None, db=db, clock=FixedClock(T0))
    return next(m.id for m in reversed(page.messages) if m.role is MessageRole.PET)


def mark(
    actor: UserActor,
    message_id: int,
    verdict: FeedbackVerdict = FeedbackVerdict.NOT_ME,
    note: str | None = None,
) -> GiveFeedback:
    return GiveFeedback(actor=actor, message_id=message_id, verdict=verdict, note=note)


async def test_the_caretaker_marks_an_answer_with_a_verdict_and_a_note(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    answer = await answer_to(db, couple)

    given = await give_feedback(
        mark(bruno, answer, FeedbackVerdict.NOT_ME, "Ella nunca diría eso"),
        db=db,
        clock=FixedClock(T0),
    )

    assert given == Feedback(FeedbackVerdict.NOT_ME, "Ella nunca diría eso")
    page = await list_messages(
        bruno, couple.pet_of_alice.id, before=None, db=db, clock=FixedClock(T0)
    )
    marked = {m.id: m.feedback for m in page.messages}
    assert marked[answer] == given
    assert [f for f in marked.values() if f is not None] == [given]
    stored = await couples.admin.fetch(
        "select user_id, source from app.feedback where couple_id = $1", couple.id
    )
    assert [(r["user_id"], r["source"]) for r in stored] == [(couple.bruno, "chat")]


async def test_marking_again_replaces_the_verdict_and_the_note_without_a_second_row(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    answer = await answer_to(db, couple)
    clock = FixedClock(T0)
    await give_feedback(
        mark(bruno, answer, FeedbackVerdict.NOT_ME, "No suena a ella"),
        db=db,
        clock=clock,
    )

    again = await give_feedback(
        mark(bruno, answer, FeedbackVerdict.LOVE_IT), db=db, clock=clock
    )

    assert again == Feedback(FeedbackVerdict.LOVE_IT, None)
    stored = await couples.admin.fetch(
        "select verdict, note from app.feedback where couple_id = $1", couple.id
    )
    assert [(r["verdict"], r["note"]) for r in stored] == [("love_it", None)]


async def test_the_same_mark_twice_changes_nothing(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    answer = await answer_to(db, couple)

    first = await give_feedback(
        mark(bruno, answer, note="Muy ella"), db=db, clock=FixedClock(T0)
    )
    second = await give_feedback(
        mark(bruno, answer, note="Muy ella"), db=db, clock=FixedClock(T0)
    )

    assert first == second
    count = await couples.admin.fetch(
        "select count(*) as n from app.feedback where couple_id = $1", couple.id
    )
    assert count[0]["n"] == 1


async def test_only_a_pets_answer_of_ones_own_conversation_is_marked(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    answer = await answer_to(db, ours)
    asked = await couples.admin.fetch(
        "select id from app.messages where couple_id = $1 and role = 'user'", ours.id
    )
    clock = FixedClock(T0)

    # Alice and a stranger, who see no such message at all; and Bruno's own message,
    # which is not an answer.
    for actor, message in (
        (ours.actor(ours.alice), answer),
        (theirs.actor(theirs.bruno), answer),
        (ours.actor(ours.bruno), int_at(asked[0], "id")),
        (ours.actor(ours.bruno), answer + 1000),
    ):
        with pytest.raises(MessageNotFoundError):
            await give_feedback(mark(actor, message), db=db, clock=clock)
    stored = await couples.admin.fetch(
        "select count(*) as n from app.feedback where couple_id = $1", ours.id
    )
    assert stored[0]["n"] == 0


async def test_an_answer_of_a_mirror_conversation_is_marked_as_the_mirrors(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    # The mirror opens with TWO-70: its conversation exists here only as stored data.
    rows = await couples.admin.fetch(
        "with conversation as ("
        "  insert into app.conversations (couple_id, pet_id, user_id, mode) "
        "  values ($1, $2, $3, 'mirror') returning id"
        "), asked as ("
        "  insert into app.messages (couple_id, conversation_id, user_id, role, "
        "    content, status, client_message_id) "
        "  select $1, id, $3, 'user', '¿Suena a mí?', 'done', 'm-1' from conversation "
        "  returning id, conversation_id"
        ") insert into app.messages (couple_id, conversation_id, user_id, role, "
        "  content, emotion, animation, reply_to) "
        "select $1, conversation_id, $3, 'pet', 'Tú pagas', 'happy', 'happy', id "
        "from asked returning id",
        couple.id,
        couple.pet_of_alice.id,
        couple.alice,
    )

    await give_feedback(
        mark(couple.actor(couple.alice), int_at(rows[0], "id")),
        db=db,
        clock=FixedClock(T0),
    )

    stored = await couples.admin.fetch(
        "select source from app.feedback where couple_id = $1", couple.id
    )
    assert [r["source"] for r in stored] == ["mirror"]
