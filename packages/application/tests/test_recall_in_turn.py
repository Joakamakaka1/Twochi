"""What the pet remembers in a turn (TWO-75) against local Supabase with real RLS; the
clock, the voice and the embedder are doubles.

The caretaker writes, the message and the pet's last words are embedded as a query with
two seconds, the nearest memories they may read are scored and the best few reach the
voice. What the pet was given is recorded with its answer. Voyage failing or taking too
long is a turn without memories, never a failed turn; and nothing forgotten, replaced or
private to the other person ever reaches the voice, however near it is.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from conftest import API_URL, Couples, TestCouple

from twochi_application.chat import TakeTurn, TurnEnd, stream_turn, take_turn
from twochi_application.ports import VoiceFailure
from twochi_application.testing import (
    FakeEmbedder,
    FakeJobQueue,
    FakePetVoice,
    FixedClock,
    embedding_of,
)
from twochi_data.database import PostgresDatabase
from twochi_data.sql import bool_at, int_at, moment_at, uuid_at, vector_literal
from twochi_domain.ids import PetId, UserId
from twochi_domain.memory import RECALL_LIMIT, RECALL_QUERY_TIMEOUT
from twochi_domain.turn import Animation, Emotion, Turn

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 12, 3, 20, 0, tzinfo=UTC)
ANSWER = Turn(Emotion.HAPPY, Animation.HAPPY, "¡Claro que me acuerdo de Lúa!")
ASK = "Mi perro se llama Lúa, ¿te acuerdas?"
DOG = "Bruno tiene un perro que se llama Lúa."
FAR = "Le encanta la tortilla de patatas con cebolla."


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def remember(
    couples: Couples,
    couple: TestCouple,
    content: str,
    *,
    pet: PetId | None = None,
    speaker: UserId | None = None,
    visibility: str = "speaker",
    importance: int = 5,
    told: datetime = T0 - timedelta(days=2),
    deleted: bool = False,
) -> UUID:
    """A memory with the vector the fake embedder gives its words, by default Bruno's,
    on the pet he cares for."""
    rows = await couples.admin.fetch(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, visibility, "
        "kind, content, content_hash, importance, embedding, embedding_model, "
        "extraction_version, created_at, deleted_at) "
        "values ($1, $2, $3, $4, 'fact', $5, md5($5), $6, $7::text::extensions.vector, "
        "'fake-embed', 'test', $8::timestamptz, "
        "case when $9::boolean then $8::timestamptz end) returning id",
        couple.id,
        pet or couple.pet_of_alice.id,
        speaker or couple.bruno,
        visibility,
        content,
        importance,
        vector_literal(embedding_of(content)),
        told,
        deleted,
    )
    return uuid_at(rows[0], "id")


def command(couple: TestCouple, *, text: str = ASK, key: str | None = None) -> TakeTurn:
    return TakeTurn(
        actor=couple.actor(couple.bruno),
        pet_id=couple.pet_of_alice.id,
        client_message_id=key or str(uuid4()),
        text=text,
    )


async def turn(
    db: PostgresDatabase,
    cmd: TakeTurn,
    voice: FakePetVoice,
    embedder: FakeEmbedder | None,
    *,
    at: datetime = T0,
) -> None:
    await take_turn(
        cmd,
        db=db,
        voice=voice,
        queue=FakeJobQueue(),
        clock=FixedClock(at),
        embedder=embedder,
    )


async def recorded(couples: Couples, couple: TestCouple) -> list[UUID]:
    rows = await couples.admin.fetch(
        "select memory_id from app.memory_retrievals where couple_id = $1 "
        "order by rank",
        couple.id,
    )
    return [uuid_at(row, "memory_id") for row in rows]


async def test_the_memories_near_the_message_reach_the_voice_and_the_far_ones_do_not(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await remember(couples, couple, DOG)
    await remember(couples, couple, FAR)
    voice = FakePetVoice(ANSWER)

    await turn(db, command(couple), voice, FakeEmbedder())

    assert voice.requests[0].memories == (DOG,)


async def test_the_query_is_the_message_and_then_the_pets_last_words(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    voice = FakePetVoice(ANSWER)
    embedder = FakeEmbedder()

    await turn(db, command(couple, text="Hola"), voice, embedder)
    await turn(
        db, command(couple, text=ASK), voice, embedder, at=T0 + timedelta(minutes=1)
    )

    # The first turn has no pet's turn before it; the second has its answer.
    assert embedder.queries == ["Hola", f"{ANSWER.text}\n{ASK}"]


async def test_a_message_that_was_answered_is_not_embedded_again(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    voice = FakePetVoice(ANSWER)
    embedder = FakeEmbedder()
    cmd = command(couple)

    await turn(db, cmd, voice, embedder)
    await turn(db, cmd, voice, embedder)

    assert len(embedder.queries) == 1
    assert len(voice.requests) == 1


async def test_what_the_other_person_kept_private_never_reaches_the_voice(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    # Alice's private memory on the very pet Bruno talks to, word for word what he says:
    # the nearest of all, and not his to read.
    await remember(couples, couple, ASK, speaker=couple.alice, pet=pet)
    shared = await remember(
        couples, couple, DOG, speaker=couple.alice, pet=pet, visibility="couple"
    )
    voice = FakePetVoice(ANSWER)

    await turn(db, command(couple), voice, FakeEmbedder())

    assert voice.requests[0].memories == (DOG,)
    assert await recorded(couples, couple) == [shared]


async def test_a_forgotten_or_replaced_memory_never_reaches_the_voice_however_near(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    # Word for word what Bruno says, so the nearest of all.
    await remember(couples, couple, ASK, deleted=True)
    replaced = await remember(couples, couple, f"{ASK} Es un perro.")
    kept = await remember(couples, couple, DOG)
    await couples.admin.execute(
        "update app.memories set superseded_by = $2 where id = $1", replaced, kept
    )
    voice = FakePetVoice(ANSWER)

    await turn(db, command(couple), voice, FakeEmbedder())

    assert voice.requests[0].memories == (DOG,)
    assert await recorded(couples, couple) == [kept]


async def test_a_memory_of_another_pet_never_reaches_the_voice(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await remember(
        couples, couple, ASK, pet=couple.pet_of_bruno.id, visibility="couple"
    )
    voice = FakePetVoice(ANSWER)

    await turn(db, command(couple), voice, FakeEmbedder())

    assert voice.requests[0].memories == ()


async def test_at_most_eight_memories_reach_the_voice_the_best_first(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    for number in range(12):
        await remember(couples, couple, f"Mi perro se llama Lúa, dato {number}.")
    voice = FakePetVoice(ANSWER)

    await turn(db, command(couple), voice, FakeEmbedder())

    assert len(voice.requests[0].memories) == RECALL_LIMIT
    assert len(await recorded(couples, couple)) == RECALL_LIMIT


async def test_the_answer_records_what_the_pet_was_given_and_marks_it_accessed(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    near = await remember(couples, couple, DOG)
    far = await remember(couples, couple, FAR)
    voice = FakePetVoice(ANSWER)

    await turn(db, command(couple), voice, FakeEmbedder())

    rows = await couples.admin.fetch(
        "select r.memory_id, r.rank, r.score, r.similarity, r.user_id, r.created_at, "
        "a.role, a.reply_to is not null as answers "
        "from app.memory_retrievals r join app.messages a on a.id = r.message_id "
        "where r.couple_id = $1",
        couple.id,
    )
    (row,) = rows
    assert uuid_at(row, "memory_id") == near
    assert (int_at(row, "rank"), row["role"]) == (1, "pet")
    assert bool_at(row, "answers")
    assert uuid_at(row, "user_id") == couple.bruno
    assert 0.3 <= float(row["similarity"]) <= 1  # type: ignore[arg-type]
    assert float(row["score"]) > float(row["similarity"]) * 0.6  # type: ignore[arg-type]
    assert moment_at(row, "created_at") == T0
    state = await couples.admin.fetch(
        "select id, access_count, last_accessed_at from app.memories "
        "where id = any($1::uuid[])",
        [near, far],
    )
    accessed = {
        uuid_at(r, "id"): (int_at(r, "access_count"), r["last_accessed_at"])
        for r in state
    }
    assert accessed[near] == (1, T0)
    assert accessed[far] == (0, None)


async def test_a_turn_with_no_memory_near_records_nothing(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await remember(couples, couple, FAR)
    voice = FakePetVoice(ANSWER)

    await turn(db, command(couple), voice, FakeEmbedder())

    assert voice.requests[0].memories == ()
    assert await recorded(couples, couple) == []


async def test_a_fixed_phrase_records_no_memories(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await remember(couples, couple, DOG)
    voice = FakePetVoice(ANSWER, error=VoiceFailure.FAILED)

    await turn(db, command(couple), voice, FakeEmbedder())

    assert await recorded(couples, couple) == []
    count = await couples.admin.fetch(
        "select access_count from app.memories where couple_id = $1", couple.id
    )
    assert int_at(count[0], "access_count") == 0


async def test_with_voyage_down_the_turn_answers_without_memories(
    couples: Couples, db: PostgresDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    couple = await couples.create()
    await remember(couples, couple, DOG)
    voice = FakePetVoice(ANSWER)

    with caplog.at_level(logging.INFO, logger="twochi_application.chat"):
        await turn(db, command(couple), voice, FakeEmbedder(fail_queries=True))

    assert voice.requests[0].memories == ()
    assert await recorded(couples, couple) == []
    # The turn is the voice's, not a fixed phrase; what failed is only noted, and
    # never with what was said.
    messages = [record.getMessage() for record in caplog.records]
    assert any("recall" in message for message in messages)
    assert ASK not in caplog.text
    assert DOG not in caplog.text


async def test_with_voyage_too_slow_the_turn_answers_without_memories_after_two_seconds(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await remember(couples, couple, DOG)
    voice = FakePetVoice(ANSWER)
    embedder = FakeEmbedder(query_gate=asyncio.Event())

    started = asyncio.get_running_loop().time()
    await turn(db, command(couple), voice, embedder)
    waited = asyncio.get_running_loop().time() - started

    assert voice.requests[0].memories == ()
    assert RECALL_QUERY_TIMEOUT.total_seconds() <= waited < 5


async def test_while_voyage_answers_no_transaction_holds_the_pet(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    gate = asyncio.Event()
    embedder = FakeEmbedder(query_gate=gate)
    voice = FakePetVoice(ANSWER)
    task = asyncio.create_task(turn(db, command(couple), voice, embedder))
    await asyncio.wait_for(embedder.query_entered.wait(), 5)

    # The pet is free: its lock was the first transaction's, and that one is over.
    locked = await couples.admin.fetch(
        "select id from app.pets where id = $1 for update nowait",
        couple.pet_of_alice.id,
    )
    gate.set()
    await task

    assert len(locked) == 1


async def test_without_an_embedder_the_turn_has_no_memories(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await remember(couples, couple, DOG)
    voice = FakePetVoice(ANSWER)

    await turn(db, command(couple), voice, None)

    assert voice.requests[0].memories == ()


async def test_a_memory_forgotten_while_the_pet_answers_is_not_recorded(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    gone = await remember(couples, couple, DOG)
    stays = await remember(couples, couple, f"{DOG} Es muy juguetón.")
    voice = FakePetVoice(ANSWER, gate=asyncio.Event())
    task = asyncio.create_task(turn(db, command(couple), voice, FakeEmbedder()))
    await asyncio.wait_for(voice.entered.wait(), 5)

    await couples.admin.execute(
        "update app.memories set deleted_at = now() where id = $1", gone
    )
    voice.release()
    await task

    # The voice heard both, since the turn read them before; only the one still there
    # is recorded, and the turn ended.
    assert len(voice.requests[0].memories) == 2
    assert await recorded(couples, couple) == [stays]


async def test_the_turn_by_parts_recalls_as_well(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    near = await remember(couples, couple, DOG)
    voice = FakePetVoice(ANSWER)

    events = [
        event
        async for event in await stream_turn(
            command(couple),
            db=db,
            voice=voice,
            queue=FakeJobQueue(),
            clock=FixedClock(T0),
            embedder=FakeEmbedder(),
        )
    ]

    assert isinstance(events[-1], TurnEnd)
    assert voice.requests[0].memories == (DOG,)
    assert await recorded(couples, couple) == [near]


async def test_the_memories_come_from_the_actor_of_the_turn_only(
    couples: Couples, db: PostgresDatabase
) -> None:
    # Two couples: each turn finds only its own pet's memories.
    ours, theirs = await couples.create(), await couples.create()
    await remember(couples, ours, DOG)
    await remember(couples, theirs, f"{DOG} De otra pareja.", visibility="couple")
    voice = FakePetVoice(ANSWER)

    await turn(db, command(ours), voice, FakeEmbedder())

    assert voice.requests[0].memories == (DOG,)
