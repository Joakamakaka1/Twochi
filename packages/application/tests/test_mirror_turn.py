"""The mirror (TWO-70) against local Supabase with real RLS; the clock and the voice are
doubles.

The person a pet represents talks to it to hear how it sounds with their Ficha as it is
now. The server decides the mode from the person's place on the pet, never the client:
the caretaker's is `normal` and the represented person's is `mirror`. The mirror keeps
its own history and writes nothing of the game: no buttons, no events, no needs, no
memories and no job for the worker. Every answer can be marked «eso no lo diría».
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from conftest import API_URL, Couples, TestCouple

from twochi_application.actors import UserActor
from twochi_application.care import PetNotFoundError
from twochi_application.chat import (
    TakeTurn,
    TurnEnd,
    TurnEvent,
    TurnResult,
    stream_turn,
    take_turn,
)
from twochi_application.fallbacks import FallbackReason
from twochi_application.history import (
    GiveFeedback,
    MessageNotFoundError,
    get_message,
    give_feedback,
    list_messages,
)
from twochi_application.persona import (
    ChangePersonaTrait,
    DeletePersonaTrait,
    change_persona_trait,
    delete_persona_trait,
)
from twochi_application.ports import MessageRole, PetVoice, VoiceFailure
from twochi_application.testing import (
    FakeEmbedder,
    FakeJobQueue,
    FakePetVoice,
    FixedClock,
    embedding_of,
)
from twochi_data.database import PostgresDatabase
from twochi_data.sql import Row, vector_literal
from twochi_domain.catalog import FoodKey
from twochi_domain.chat import CONVERSATION_IDLE, ChatMode
from twochi_domain.feedback import FeedbackVerdict
from twochi_domain.ids import PetId, TraitId
from twochi_domain.needs import Need
from twochi_domain.turn import ActionKind, Animation, Emotion, ProposedAction, Turn

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
LATER = T0 + timedelta(minutes=1)
HELLO = Turn(Emotion.HAPPY, Animation.HAPPY, "¡Hola! Tú pagas la cena, que lo sé.")
ASKS = Turn(
    Emotion.HAPPY,
    Animation.HAPPY,
    "¿Me haces tortilla?",
    (
        ProposedAction(ActionKind.ASK_FOOD, FoodKey.TORTILLA),
        ProposedAction(ActionKind.ASK_BATH),
    ),
)


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def talk(
    db: PostgresDatabase,
    actor: UserActor,
    pet_id: PetId,
    voice: PetVoice,
    *,
    queue: FakeJobQueue | None = None,
    text: str = "Hola, ¿qué tal?",
    key: str | None = None,
    at: datetime = T0,
) -> TurnResult:
    command = TakeTurn(
        actor=actor, pet_id=pet_id, client_message_id=key or str(uuid4()), text=text
    )
    return await take_turn(
        command,
        db=db,
        voice=voice,
        queue=queue if queue is not None else FakeJobQueue(),
        clock=FixedClock(at),
    )


async def trait(
    couples: Couples,
    couple: TestCouple,
    content: str,
    *,
    author: str = "alice",
    category: str = "likes",
) -> str:
    """A trait on the pet that represents Alice: hers about herself, or Bruno's."""
    mine = author == "alice"
    rows = await couples.admin.fetch(
        "insert into app.persona_traits (couple_id, pet_id, author_user_id, "
        "perspective, category, content, idempotency_key, created_at) "
        "values ($1, $2, $3, $4, $5, $6, $7, $8) returning id",
        couple.id,
        couple.pet_of_alice.id,
        couple.alice if mine else couple.bruno,
        "self" if mine else "partner",
        category,
        content,
        str(uuid4()),
        T0 - timedelta(days=1),
    )
    return str(rows[0]["id"])


async def rows(couples: Couples, query: str, *args: object) -> list[Row]:
    return await couples.admin.fetch(query, *args)


async def conversations_of(couples: Couples, couple: TestCouple) -> list[Row]:
    return await rows(
        couples,
        "select c.mode, c.pet_id, c.user_id from app.conversations c "
        "where c.couple_id = $1 order by c.created_at, c.id",
        couple.id,
    )


async def test_the_person_a_pet_represents_talks_to_it_in_mirror_mode(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    voice = FakePetVoice(HELLO)

    result = await talk(db, couple.actor(couple.alice), couple.pet_of_alice.id, voice)

    assert result == TurnResult(turn=HELLO, mode=ChatMode.MIRROR, fallback=None)
    kept = await rows(
        couples,
        "select m.role, m.content, m.status, c.mode, c.user_id, c.pet_id "
        "from app.messages m join app.conversations c on c.id = m.conversation_id "
        "where m.couple_id = $1 order by m.id",
        couple.id,
    )
    assert [(m["role"], m["status"], m["mode"]) for m in kept] == [
        ("user", "done", "mirror"),
        ("pet", None, "mirror"),
    ]
    assert {(m["user_id"], m["pet_id"]) for m in kept} == {
        (couple.alice, couple.pet_of_alice.id)
    }


async def test_a_person_is_the_caretaker_of_one_pet_and_the_mirror_of_the_other(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)

    own = await talk(db, alice, couple.pet_of_alice.id, FakePetVoice(HELLO))
    cared = await talk(db, alice, couple.pet_of_bruno.id, FakePetVoice(HELLO))

    assert (own.mode, cared.mode) == (ChatMode.MIRROR, ChatMode.NORMAL)
    # Both conversations start at the same instant: they come back in no set order.
    assert {
        (c["mode"], c["pet_id"]) for c in await conversations_of(couples, couple)
    } == {
        ("mirror", couple.pet_of_alice.id),
        ("normal", couple.pet_of_bruno.id),
    }


async def test_the_mirror_answers_with_the_ficha_as_it_is_now(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    edited = await trait(couples, couple, "Le encanta el mar")
    await trait(
        couples, couple, "Siempre llega tarde", author="bruno", category="quirks"
    )
    await trait(couples, couple, "Su despido", category="sensitive")
    voice = FakePetVoice(HELLO)

    await talk(db, alice, pet, voice)
    # A trait is only ever changed with its author's token, never as an admin.
    await change_persona_trait(
        ChangePersonaTrait(
            alice, TraitId(UUID(edited)), content="Le encanta la montaña"
        ),
        db=db,
    )
    await talk(db, alice, pet, voice, at=LATER)

    first, second = (request.persona for request in voice.requests)
    assert "Le encanta el mar" in first.text
    assert "Siempre llega tarde" in first.text
    assert first.avoided == ("Su despido",)
    assert "Le encanta la montaña" in second.text
    assert "Le encanta el mar" not in second.text
    assert first.content_hash != second.content_hash


async def versions_of_answers(couples: Couples, couple: TestCouple) -> list[object]:
    """The version of the Ficha each pet answer points to, oldest first, null or not."""
    found = await rows(
        couples,
        "select m.persona_version_id as version from app.messages m "
        "where m.couple_id = $1 and m.role = 'pet' order by m.id",
        couple.id,
    )
    return [r["version"] for r in found]


async def test_the_mirror_links_the_version_the_caretaker_stored_or_none(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    edited = await trait(couples, couple, "Le encanta el mar")
    versions = "select count(*) as n from app.persona_versions where couple_id = $1"

    # The mirror comes first: nobody stored this Ficha yet, and it stores nothing.
    await talk(db, alice, pet, FakePetVoice(HELLO))
    assert await versions_of_answers(couples, couple) == [None]
    assert (await rows(couples, versions, couple.id))[0]["n"] == 0

    # The caretaker's turn stores it; the mirror with the same Ficha points to it.
    await talk(db, couple.actor(couple.bruno), pet, FakePetVoice(HELLO), at=LATER)
    await talk(db, alice, pet, FakePetVoice(HELLO), at=LATER)
    linked = await versions_of_answers(couples, couple)
    assert linked[0] is None
    assert linked[1] is not None
    assert linked[2] == linked[1]

    # A Ficha edited since is nobody's version yet: still none, and still no new row.
    await change_persona_trait(
        ChangePersonaTrait(
            alice, TraitId(UUID(edited)), content="Le encanta la montaña"
        ),
        db=db,
    )
    await talk(db, alice, pet, FakePetVoice(HELLO), at=LATER)
    assert (await versions_of_answers(couples, couple))[3] is None
    assert (await rows(couples, versions, couple.id))[0]["n"] == 1


async def test_the_mirror_hears_what_the_person_pasted_to_sound_like_them(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await couples.admin.execute(
        "insert into app.style_samples (couple_id, pet_id, author_user_id, content, "
        "idempotency_key) values ($1, $2, $3, 'jajaja vale, pero tú pagas', 'k-1')",
        couple.id,
        couple.pet_of_alice.id,
        couple.alice,
    )
    voice = FakePetVoice(HELLO)

    await talk(db, couple.actor(couple.alice), couple.pet_of_alice.id, voice)

    assert "- jajaja vale, pero tú pagas\n" in voice.requests[0].persona.text


async def test_a_switched_off_or_deleted_trait_stays_out_of_the_mirror_too(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    off = await trait(couples, couple, "Odia el cilantro", author="bruno")
    gone = await trait(couples, couple, "Toca la guitarra")
    # Alice switches off what Bruno wrote of her and deletes what she wrote.
    await change_persona_trait(
        ChangePersonaTrait(alice, TraitId(UUID(off)), is_active=False), db=db
    )
    await delete_persona_trait(
        DeletePersonaTrait(alice, TraitId(UUID(gone))), db=db, clock=FixedClock(T0)
    )
    voice = FakePetVoice(HELLO)

    await talk(db, alice, couple.pet_of_alice.id, voice)

    text = voice.requests[0].persona.text
    assert "cilantro" not in text
    assert "guitarra" not in text


async def test_the_mirror_changes_nothing_of_the_game(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    pet = couple.pet_of_alice.id
    needs = "select need, value, updated_at from app.pet_needs where pet_id = $1"
    before = await rows(couples, needs + " order by need", pet)
    queue = FakeJobQueue()

    result = await talk(
        db, couple.actor(couple.alice), pet, FakePetVoice(ASKS), queue=queue
    )

    # Whatever the voice asks for, nobody cares for their own pet: no buttons.
    assert result.mode is ChatMode.MIRROR
    assert result.turn.text == ASKS.text
    assert result.turn.proposed_actions == ()
    stored = await rows(
        couples,
        "select proposed_actions::text as shown, dropped_actions::text as dropped "
        "from app.messages where couple_id = $1 and role = 'pet'",
        couple.id,
    )
    assert [(r["shown"], r["dropped"]) for r in stored] == [("[]", "[]")]
    events = "select 1 from app.pet_events where couple_id = $1"
    assert await rows(couples, events, couple.id) == []
    assert await rows(couples, needs + " order by need", pet) == before
    sick = await rows(
        couples, "select asleep, sick_since from app.pets where id = $1", pet
    )
    assert [(r["asleep"], r["sick_since"]) for r in sick] == [(False, None)]
    # Nothing for the worker: no summary rolls and no memory is extracted.
    assert queue.jobs == []


async def test_the_caretakers_turn_still_enqueues_its_job(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    queue = FakeJobQueue()

    await talk(
        db,
        couple.actor(couple.bruno),
        couple.pet_of_alice.id,
        FakePetVoice(HELLO),
        queue=queue,
    )

    assert len(queue.jobs) == 1


async def test_the_mirror_remembers_its_own_conversation(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    voice = FakePetVoice(HELLO)

    await talk(db, alice, pet, voice, text="Primero")
    await talk(db, alice, pet, voice, text="Segundo", at=LATER)
    await talk(
        db,
        alice,
        pet,
        voice,
        text="Tercero",
        at=T0 + CONVERSATION_IDLE + timedelta(minutes=5),
    )

    assert [line.text for line in voice.requests[1].history] == ["Primero", HELLO.text]
    assert voice.requests[2].history == ()
    assert [c["mode"] for c in await conversations_of(couples, couple)] == [
        "mirror",
        "mirror",
    ]


async def test_the_mirror_never_hears_the_caretakers_conversation(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    await talk(
        db,
        couple.actor(couple.bruno),
        pet,
        FakePetVoice(HELLO),
        text="Secreto de Bruno",
    )
    voice = FakePetVoice(HELLO)

    await talk(db, couple.actor(couple.alice), pet, voice, at=LATER)

    assert voice.requests[0].history == ()
    assert voice.requests[0].summary is None
    assert "Secreto de Bruno" not in repr(voice.requests[0])


async def test_the_mirror_and_the_caretaker_have_their_own_histories(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    clock = FixedClock(LATER)
    await talk(db, bruno, pet, FakePetVoice(HELLO), text="De Bruno")
    await talk(db, alice, pet, FakePetVoice(HELLO), text="De Alice al espejo")
    # Alice also cares for Bruno's pet: that is another chat, a normal one.
    await talk(db, alice, couple.pet_of_bruno.id, FakePetVoice(HELLO), text="Cuidando")

    mirror = await list_messages(alice, pet, before=None, db=db, clock=clock)
    caretaker = await list_messages(bruno, pet, before=None, db=db, clock=clock)
    cared = await list_messages(
        alice, couple.pet_of_bruno.id, before=None, db=db, clock=clock
    )

    assert [m.text for m in mirror.messages if m.role is MessageRole.USER] == [
        "De Alice al espejo"
    ]
    assert [m.text for m in caretaker.messages if m.role is MessageRole.USER] == [
        "De Bruno"
    ]
    assert [m.text for m in cared.messages if m.role is MessageRole.USER] == [
        "Cuidando"
    ]
    assert len(mirror.messages) == len(caretaker.messages) == len(cared.messages) == 2


async def test_the_mirror_history_brings_no_buttons(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    await talk(db, alice, pet, FakePetVoice(ASKS))
    # Even a button stored with the answer (it cannot be, but the history must not
    # trust that) is never offered to the person the pet represents.
    await couples.admin.execute(
        "update app.messages set proposed_actions = "
        '\'[{"kind": "ask_food", "item": "tortilla"}]\'::jsonb '
        "where couple_id = $1 and role = 'pet'",
        couple.id,
    )

    page = await list_messages(alice, pet, before=None, db=db, clock=FixedClock(LATER))

    assert [m.offered for m in page.messages] == [(), ()]


async def test_a_message_is_found_by_its_key_in_the_mirror(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    await talk(db, alice, pet, FakePetVoice(HELLO), key="m-1", text="Hola espejo")
    await talk(db, couple.actor(couple.bruno), pet, FakePetVoice(HELLO), key="m-2")
    clock = FixedClock(LATER)

    found = await get_message(alice, pet, "m-1", db=db, clock=clock)

    assert found.message.text == "Hola espejo"
    assert found.reply is not None
    assert found.reply.text == HELLO.text
    # Bruno's key is Bruno's: the mirror does not find it.
    with pytest.raises(MessageNotFoundError):
        await get_message(alice, pet, "m-2", db=db, clock=clock)
    with pytest.raises(MessageNotFoundError):
        await get_message(couple.actor(couple.bruno), pet, "m-1", db=db, clock=clock)


async def test_repeating_a_mirror_message_returns_its_turn_in_the_mirror(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    voice = FakePetVoice(HELLO)

    first = await talk(db, alice, pet, voice, key="m-1")
    again = await talk(db, alice, pet, voice, key="m-1")

    assert again == first
    assert again.mode is ChatMode.MIRROR
    assert len(voice.requests) == 1


async def test_a_failing_voice_gives_the_fixed_phrase_in_the_mirror(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    queue = FakeJobQueue()

    result = await talk(
        db,
        couple.actor(couple.alice),
        couple.pet_of_alice.id,
        FakePetVoice(HELLO, error=VoiceFailure.FAILED),
        queue=queue,
    )

    assert result.mode is ChatMode.MIRROR
    assert result.fallback is FallbackReason.VOICE_FAILED
    assert queue.jobs == []


async def test_the_mirror_streams_its_turn_and_leaves_nothing_for_the_worker(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=T0)
    queue = FakeJobQueue()
    command = TakeTurn(
        actor=couple.actor(couple.alice),
        pet_id=couple.pet_of_alice.id,
        client_message_id="m-1",
        text="Hola",
    )

    events: list[TurnEvent] = [
        event
        async for event in await stream_turn(
            command,
            db=db,
            voice=FakePetVoice(ASKS),
            queue=queue,
            clock=FixedClock(T0),
        )
    ]

    end = events[-1]
    assert isinstance(end, TurnEnd)
    assert end.result.mode is ChatMode.MIRROR
    assert end.result.turn.proposed_actions == ()
    assert queue.jobs == []
    game_events = "select 1 from app.pet_events where couple_id = $1"
    assert await rows(couples, game_events, couple.id) == []


async def test_every_answer_of_the_mirror_can_be_marked_as_not_me(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    await talk(db, alice, pet, FakePetVoice(HELLO))
    clock = FixedClock(LATER)
    answer = next(
        m.id
        for m in (
            await list_messages(alice, pet, before=None, db=db, clock=clock)
        ).messages
        if m.role is MessageRole.PET
    )

    marked = await give_feedback(
        GiveFeedback(alice, answer, FeedbackVerdict.NOT_ME, "Yo no diría «cena»"),
        db=db,
        clock=clock,
    )

    assert marked.verdict is FeedbackVerdict.NOT_ME
    stored = await rows(
        couples,
        "select verdict, source, note, user_id from app.feedback where couple_id = $1",
        couple.id,
    )
    assert [(r["verdict"], r["source"], r["user_id"]) for r in stored] == [
        ("not_me", "mirror", couple.alice)
    ]
    page = await list_messages(alice, pet, before=None, db=db, clock=clock)
    assert page.messages[-1].feedback == marked


async def test_the_partner_never_reads_or_marks_the_persons_mirror(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    await talk(db, alice, pet, FakePetVoice(HELLO), key="m-1", text="Algo privado")
    clock = FixedClock(LATER)
    answer = next(
        m.id
        for m in (
            await list_messages(alice, pet, before=None, db=db, clock=clock)
        ).messages
        if m.role is MessageRole.PET
    )
    await give_feedback(
        GiveFeedback(alice, answer, FeedbackVerdict.NOT_ME, "Esto no soy yo"),
        db=db,
        clock=clock,
    )

    seen = await list_messages(bruno, pet, before=None, db=db, clock=clock)
    assert seen.messages == ()
    with pytest.raises(MessageNotFoundError):
        await get_message(bruno, pet, "m-1", db=db, clock=clock)
    with pytest.raises(MessageNotFoundError):
        await give_feedback(
            GiveFeedback(bruno, answer, FeedbackVerdict.LOVE_IT, None),
            db=db,
            clock=clock,
        )
    stored = await rows(
        couples, "select user_id from app.feedback where couple_id = $1", couple.id
    )
    assert [r["user_id"] for r in stored] == [couple.alice]


async def test_a_token_that_mixes_two_couples_gets_no_mirror(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    pet = theirs.pet_of_alice.id
    # Alice of one couple with the couple of another in her token: the pet is hidden
    # from her, and she is nobody's mirror.
    mixed = UserActor(
        user_id=ours.alice,
        claims={**ours.actor(ours.alice).claims, "couple_id": str(theirs.id)},
    )
    mixed_as_hers = UserActor(
        user_id=theirs.alice,
        claims={**theirs.actor(theirs.alice).claims, "couple_id": str(ours.id)},
    )
    voice = FakePetVoice(HELLO)

    for actor, target in (
        (mixed, pet),
        (mixed_as_hers, pet),
        (mixed_as_hers, ours.pet_of_alice.id),
    ):
        with pytest.raises(PetNotFoundError):
            await talk(db, actor, target, voice)
        with pytest.raises(PetNotFoundError):
            await list_messages(actor, target, before=None, db=db, clock=FixedClock(T0))

    assert voice.requests == []
    assert await conversations_of(couples, theirs) == []
    assert await conversations_of(couples, ours) == []


async def test_a_stranger_has_neither_the_chat_nor_the_mirror(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    voice = FakePetVoice(HELLO)

    for user in (theirs.alice, theirs.bruno):
        with pytest.raises(PetNotFoundError):
            await talk(db, theirs.actor(user), ours.pet_of_alice.id, voice)
    with pytest.raises(PetNotFoundError):
        await talk(db, ours.actor(ours.alice), PetId(uuid4()), voice)

    assert voice.requests == []
    assert await conversations_of(couples, ours) == []


async def test_the_mirror_recalls_nothing_and_never_asks_the_embedder(
    couples: Couples, db: PostgresDatabase
) -> None:
    # A memory as near as can be, on the very pet the mirror talks to and shared with
    # the couple: even then the person it represents hears none of it, nothing is
    # embedded, read or recorded, and the memory is left as it was (TWO-75, ADR 0032).
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    said = "Hola, ¿te acuerdas de mi perro?"
    stored = await couples.admin.fetch(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, visibility, "
        "kind, content, content_hash, importance, embedding, embedding_model, "
        "extraction_version) "
        "values ($1, $2, $3, 'couple', 'fact', $4, md5($4), 5, "
        "$5::text::extensions.vector, 'fake-embed', 'test') returning id",
        couple.id,
        pet,
        couple.bruno,
        said,
        vector_literal(embedding_of(said)),
    )
    memory = stored[0]["id"]
    embedder = FakeEmbedder()
    voice = FakePetVoice(HELLO)

    for stream in (False, True):
        command = TakeTurn(
            actor=couple.actor(couple.alice),
            pet_id=pet,
            client_message_id=str(uuid4()),
            text=said,
        )
        if stream:
            events = [
                event
                async for event in await stream_turn(
                    command,
                    db=db,
                    voice=voice,
                    queue=FakeJobQueue(),
                    clock=FixedClock(T0),
                    embedder=embedder,
                )
            ]
            assert isinstance(events[-1], TurnEnd)
        else:
            await take_turn(
                command,
                db=db,
                voice=voice,
                queue=FakeJobQueue(),
                clock=FixedClock(T0),
                embedder=embedder,
            )

    assert [request.memories for request in voice.requests] == [(), ()]
    assert embedder.queries == []
    assert (
        await rows(
            couples,
            "select 1 from app.memory_retrievals where couple_id = $1",
            couple.id,
        )
        == []
    )
    (state,) = await rows(
        couples,
        "select access_count, last_accessed_at from app.memories where id = $1",
        memory,
    )
    assert (state["access_count"], state["last_accessed_at"]) == (0, None)
