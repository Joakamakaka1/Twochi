"""The memories a turn recalls (TWO-75): the nearest ones a person may read, from the
database as the person's token reaches it, and the record of which ones the pet was
given (`memory_retrievals`) with the mark that they were accessed."""

import math
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from conftest import API_URL, Couples, TestCouple

from twochi_data.database import PostgresDatabase
from twochi_data.sql import int_at, moment_at, optional_moment_at, uuid_at
from twochi_domain.ids import MemoryId, PetId, UserId
from twochi_domain.memory import (
    EMBEDDING_DIMENSIONS,
    RECALL_CANDIDATES,
    Recalled,
    Visibility,
)

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 3, 20, 0, tzinfo=UTC)
QUERY = (1.0,) + (0.0,) * (EMBEDDING_DIMENSIONS - 1)


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


def vector_with(similarity: float) -> str:
    """The text form of a unit vector whose cosine to `QUERY` is `similarity`."""
    head = [similarity, math.sqrt(max(1 - similarity**2, 0.0))]
    rest = [0.0] * (EMBEDDING_DIMENSIONS - 2)
    return "[" + ",".join(repr(x) for x in [*head, *rest]) + "]"


async def add_memory(
    couples: Couples,
    couple: TestCouple,
    *,
    pet: PetId,
    speaker: UserId,
    content: str,
    similarity: float,
    visibility: str = "speaker",
    importance: int = 5,
    occurred_at: datetime | None = None,
    deleted: bool = False,
    created_at: datetime = NOW - timedelta(days=2),
) -> MemoryId:
    rows = await couples.admin.fetch(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, visibility, "
        "kind, content, content_hash, importance, occurred_at, embedding, "
        "embedding_model, extraction_version, deleted_at, created_at) "
        "values ($1, $2, $3, $4, 'fact', $5, md5($5), $6, $7, "
        "$8::text::extensions.vector, 'test-model', 'test', "
        "case when $9::boolean then $10::timestamptz end, $10::timestamptz) "
        "returning id",
        couple.id,
        pet,
        speaker,
        visibility,
        content,
        importance,
        occurred_at,
        vector_with(similarity),
        deleted,
        created_at,
    )
    return MemoryId(uuid_at(rows[0], "id"))


async def replace(couples: Couples, old: MemoryId, new: MemoryId) -> None:
    await couples.admin.execute(
        "update app.memories set superseded_by = $2 where id = $1", old, new
    )


async def asked_and_answered(
    couples: Couples, couple: TestCouple, *, pet: PetId, user: UserId
) -> tuple[int, int]:
    """A conversation of `user` with the pet with one message each way: the ids of the
    person's message and of the pet's answer."""
    rows = await couples.admin.fetch(
        "with conversation as ("
        "  insert into app.conversations (couple_id, pet_id, user_id, mode) "
        "  values ($1, $2, $3, 'normal') returning id"
        "), asked as ("
        "  insert into app.messages (couple_id, conversation_id, user_id, role, "
        "    content, status, client_message_id) "
        "  select $1, id, $3, 'user', 'Hola', 'done', 'm-1' from conversation "
        "  returning id, conversation_id"
        "), answered as ("
        "  insert into app.messages (couple_id, conversation_id, user_id, role, "
        "    content, emotion, animation, reply_to) "
        "  select $1, conversation_id, $3, 'pet', '¡Hola!', 'happy', 'happy', id "
        "  from asked returning id"
        ") select asked.id as asked, answered.id as answer from asked, answered",
        couple.id,
        pet,
        user,
    )
    return int_at(rows[0], "asked"), int_at(rows[0], "answer")


async def recorded(couples: Couples, couple: TestCouple) -> list[UUID]:
    """The memories recorded as given to the pet in this couple, in rank order."""
    rows = await couples.admin.fetch(
        "select memory_id from app.memory_retrievals where couple_id = $1 "
        "order by rank",
        couple.id,
    )
    return [uuid_at(row, "memory_id") for row in rows]


async def test_the_nearest_memories_come_nearest_first_with_their_cosine(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    far = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="lejos", similarity=0.2
    )
    near = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="cerca", similarity=0.9
    )
    middle = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="medio", similarity=0.6
    )

    async with db.transaction(couple.actor(bruno)) as tx:
        found = await tx.recall.nearest(pet, bruno, QUERY, limit=RECALL_CANDIDATES)

    assert [m.id for m in found] == [near, middle, far]
    assert [round(m.similarity, 4) for m in found] == [0.9, 0.6, 0.2]
    assert [m.content for m in found] == ["cerca", "medio", "lejos"]


async def test_a_memory_carries_who_told_it_who_may_read_it_and_when_it_happened(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    told = NOW - timedelta(days=5)
    happened = NOW - timedelta(days=40)
    await add_memory(
        couples,
        couple,
        pet=pet,
        speaker=bruno,
        content="con fecha",
        similarity=0.9,
        importance=8,
        occurred_at=happened,
        created_at=told,
        visibility="couple",
    )
    await add_memory(
        couples,
        couple,
        pet=pet,
        speaker=bruno,
        content="sin fecha",
        similarity=0.5,
        created_at=told,
    )

    async with db.transaction(couple.actor(bruno)) as tx:
        dated, undated = await tx.recall.nearest(pet, bruno, QUERY, limit=30)

    assert (dated.speaker, dated.visibility, dated.importance) == (
        bruno,
        Visibility.COUPLE,
        8,
    )
    assert dated.pet_id == pet
    assert not dated.retired
    assert dated.remembered_at == happened
    assert undated.visibility is Visibility.SPEAKER
    assert undated.remembered_at == told


async def test_only_the_limit_of_the_nearest_come(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    ids = [
        await add_memory(
            couples,
            couple,
            pet=pet,
            speaker=bruno,
            content=f"recuerdo {n}",
            similarity=0.4 + n / 100,
        )
        for n in range(5)
    ]

    async with db.transaction(couple.actor(bruno)) as tx:
        found = await tx.recall.nearest(pet, bruno, QUERY, limit=3)

    assert [m.id for m in found] == list(reversed(ids))[:3]


async def test_the_other_persons_private_memories_are_never_found_however_near(
    couples: Couples, db: PostgresDatabase
) -> None:
    # Alice told her pet's carer nothing in private that Bruno may read: his own pet
    # holds what Alice told it, and Bruno's turn with the pet of Alice, what he told.
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    private = await add_memory(
        couples,
        couple,
        pet=pet,
        speaker=couple.alice,
        content="privada de Alice",
        similarity=1.0,
    )
    shared = await add_memory(
        couples,
        couple,
        pet=pet,
        speaker=couple.alice,
        content="compartida por Alice",
        similarity=0.5,
        visibility="couple",
    )
    own = await add_memory(
        couples,
        couple,
        pet=pet,
        speaker=couple.bruno,
        content="mía",
        similarity=0.4,
    )

    async with db.transaction(couple.actor(couple.bruno)) as tx:
        found = await tx.recall.nearest(pet, couple.bruno, QUERY, limit=30)

    assert [m.id for m in found] == [shared, own]
    assert private not in [m.id for m in found]


async def test_a_forgotten_memory_is_never_found_however_near(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    forgotten = await add_memory(
        couples,
        couple,
        pet=pet,
        speaker=bruno,
        content="olvidada",
        similarity=1.0,
        deleted=True,
    )
    kept = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="viva", similarity=0.5
    )

    async with db.transaction(couple.actor(bruno)) as tx:
        found = await tx.recall.nearest(pet, bruno, QUERY, limit=30)

    assert [m.id for m in found] == [kept]
    assert forgotten not in [m.id for m in found]


async def test_a_replaced_memory_is_never_found_however_near(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    old = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="antigua", similarity=1.0
    )
    new = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="nueva", similarity=0.5
    )
    await replace(couples, old, new)

    async with db.transaction(couple.actor(bruno)) as tx:
        found = await tx.recall.nearest(pet, bruno, QUERY, limit=30)

    assert [m.id for m in found] == [new]


async def test_the_memories_of_another_pet_are_never_found(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    other = await add_memory(
        couples,
        couple,
        pet=couple.pet_of_bruno.id,
        speaker=couple.alice,
        content="de la otra mascota",
        similarity=1.0,
        visibility="couple",
    )

    async with db.transaction(couple.actor(couple.alice)) as tx:
        found = await tx.recall.nearest(
            couple.pet_of_alice.id, couple.alice, QUERY, limit=30
        )

    assert other not in [m.id for m in found]
    assert list(found) == []


async def test_another_couples_memories_are_never_found(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    await add_memory(
        couples,
        theirs,
        pet=theirs.pet_of_alice.id,
        speaker=theirs.bruno,
        content="de otra pareja",
        similarity=1.0,
        visibility="couple",
    )

    async with db.transaction(ours.actor(ours.bruno)) as tx:
        found = await tx.recall.nearest(
            theirs.pet_of_alice.id, ours.bruno, QUERY, limit=30
        )

    assert list(found) == []


async def test_a_token_without_the_second_factor_finds_nothing(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="mía", similarity=0.9
    )

    async with db.transaction(couple.actor(bruno, aal="aal1")) as tx:
        found = await tx.recall.nearest(pet, bruno, QUERY, limit=30)

    assert list(found) == []


# What the pet was given ---------------------------------------------------------------


async def test_the_recalled_memories_are_recorded_with_their_rank_and_score(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    first = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="a", similarity=0.9
    )
    second = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="b", similarity=0.6
    )
    asked, answer = await asked_and_answered(couples, couple, pet=pet, user=bruno)

    async with db.transaction(couple.actor(bruno)) as tx:
        await tx.recall.record(
            asked,
            bruno,
            [
                Recalled(first, "a", 1, 0.91, 0.9),
                Recalled(second, "b", 2, 0.55, 0.6),
            ],
            at=NOW,
        )

    rows = await couples.admin.fetch(
        "select memory_id, message_id, rank, score, similarity, user_id, couple_id, "
        "created_at from app.memory_retrievals where couple_id = $1 order by rank",
        couple.id,
    )
    assert [uuid_at(r, "memory_id") for r in rows] == [first, second]
    assert {int_at(r, "message_id") for r in rows} == {answer}
    assert [int_at(r, "rank") for r in rows] == [1, 2]
    assert [round(float(r["score"]), 2) for r in rows] == [0.91, 0.55]  # type: ignore[arg-type]
    assert [round(float(r["similarity"]), 2) for r in rows] == [0.9, 0.6]  # type: ignore[arg-type]
    assert {uuid_at(r, "user_id") for r in rows} == {bruno}
    assert {uuid_at(r, "couple_id") for r in rows} == {couple.id}
    assert {moment_at(r, "created_at") for r in rows} == {NOW}


async def test_recording_marks_when_each_memory_was_last_accessed_and_how_often(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    seen = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="vista", similarity=0.9
    )
    unseen = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="no vista", similarity=0.6
    )
    asked, _ = await asked_and_answered(couples, couple, pet=pet, user=bruno)

    async with db.transaction(couple.actor(bruno)) as tx:
        await tx.recall.record(
            asked, bruno, [Recalled(seen, "vista", 1, 0.9, 0.9)], at=NOW
        )

    rows = await couples.admin.fetch(
        "select id, last_accessed_at, access_count from app.memories "
        "where id = any($1::uuid[])",
        [seen, unseen],
    )
    state = {
        uuid_at(r, "id"): (
            optional_moment_at(r, "last_accessed_at"),
            int_at(r, "access_count"),
        )
        for r in rows
    }
    assert state[seen] == (NOW, 1)
    assert state[unseen] == (None, 0)


async def test_a_memory_the_other_person_shared_is_marked_accessed_too(
    couples: Couples, db: PostgresDatabase
) -> None:
    # Bruno's token cannot write Alice's memory, but being given it is a fact about it.
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    shared = await add_memory(
        couples,
        couple,
        pet=pet,
        speaker=couple.alice,
        content="compartida",
        similarity=0.9,
        visibility="couple",
    )
    asked, _ = await asked_and_answered(couples, couple, pet=pet, user=couple.bruno)

    async with db.transaction(couple.actor(couple.bruno)) as tx:
        await tx.recall.record(
            asked, couple.bruno, [Recalled(shared, "compartida", 1, 0.9, 0.9)], at=NOW
        )

    rows = await couples.admin.fetch(
        "select last_accessed_at, access_count from app.memories where id = $1", shared
    )
    assert (
        optional_moment_at(rows[0], "last_accessed_at"),
        int_at(rows[0], "access_count"),
    ) == (NOW, 1)


async def test_recording_the_same_answer_twice_records_it_once(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    memory = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="a", similarity=0.9
    )
    asked, _ = await asked_and_answered(couples, couple, pet=pet, user=bruno)

    for _attempt in range(2):
        async with db.transaction(couple.actor(bruno)) as tx:
            await tx.recall.record(
                asked, bruno, [Recalled(memory, "a", 1, 0.9, 0.9)], at=NOW
            )

    rows = await couples.admin.fetch(
        "select count(*) as n from app.memory_retrievals where memory_id = $1", memory
    )
    access = await couples.admin.fetch(
        "select access_count from app.memories where id = $1", memory
    )
    assert int_at(rows[0], "n") == 1
    assert int_at(access[0], "access_count") == 1


async def test_recording_nothing_writes_nothing(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    asked, _ = await asked_and_answered(couples, couple, pet=pet, user=bruno)

    async with db.transaction(couple.actor(bruno)) as tx:
        await tx.recall.record(asked, bruno, [], at=NOW)

    rows = await couples.admin.fetch(
        "select count(*) as n from app.memory_retrievals where couple_id = $1",
        couple.id,
    )
    assert int_at(rows[0], "n") == 0


async def test_a_memory_the_person_may_not_read_is_never_recorded(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    private = await add_memory(
        couples,
        couple,
        pet=pet,
        speaker=couple.alice,
        content="privada de Alice",
        similarity=0.9,
    )
    asked, _ = await asked_and_answered(couples, couple, pet=pet, user=bruno)

    async with db.transaction(couple.actor(bruno)) as tx:
        await tx.recall.record(
            asked, bruno, [Recalled(private, "x", 1, 0.9, 0.9)], at=NOW
        )

    assert await recorded(couples, couple) == []


async def test_a_memory_forgotten_while_the_pet_answered_is_not_recorded(
    couples: Couples, db: PostgresDatabase
) -> None:
    # The turn read its candidates, then the person forgot one before the answer was
    # stored: the record leaves it out and the turn still ends.
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    gone = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="se olvida", similarity=0.9
    )
    stays = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="se queda", similarity=0.8
    )
    asked, _ = await asked_and_answered(couples, couple, pet=pet, user=bruno)
    await couples.admin.execute(
        "update app.memories set deleted_at = now() where id = $1", gone
    )

    async with db.transaction(couple.actor(bruno)) as tx:
        await tx.recall.record(
            asked,
            bruno,
            [
                Recalled(gone, "se olvida", 1, 0.9, 0.9),
                Recalled(stays, "se queda", 2, 0.8, 0.8),
            ],
            at=NOW,
        )

    assert await recorded(couples, couple) == [stays]


async def test_nothing_is_recorded_for_a_message_that_has_no_answer(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    memory = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="a", similarity=0.9
    )
    asked, _ = await asked_and_answered(couples, couple, pet=pet, user=bruno)
    await couples.admin.execute("delete from app.messages where reply_to = $1", asked)

    async with db.transaction(couple.actor(bruno)) as tx:
        await tx.recall.record(
            asked, bruno, [Recalled(memory, "a", 1, 0.9, 0.9)], at=NOW
        )

    assert await recorded(couples, couple) == []


async def test_the_memories_of_a_purge_take_their_records_with_them(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    memory = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="a", similarity=0.9
    )
    asked, _ = await asked_and_answered(couples, couple, pet=pet, user=bruno)
    async with db.transaction(couple.actor(bruno)) as tx:
        await tx.recall.record(
            asked, bruno, [Recalled(memory, "a", 1, 0.9, 0.9)], at=NOW
        )

    await couples.admin.execute("delete from app.memories where id = $1", memory)

    rows = await couples.admin.fetch(
        "select count(*) as n from app.memory_retrievals where couple_id = $1",
        couple.id,
    )
    assert int_at(rows[0], "n") == 0


async def test_a_record_dated_ahead_never_pins_the_access_of_a_memory_in_the_future(
    couples: Couples, db: PostgresDatabase
) -> None:
    # The insert may carry a `created_at`; the access it stamps on the memory never goes
    # more than a day past the database's now, since `greatest` would keep it for good.
    couple = await couples.create()
    pet, bruno = couple.pet_of_alice.id, couple.bruno
    memory = await add_memory(
        couples, couple, pet=pet, speaker=bruno, content="a", similarity=0.9
    )
    asked, _ = await asked_and_answered(couples, couple, pet=pet, user=bruno)
    ahead = datetime.now(UTC) + timedelta(days=3650)

    async with db.transaction(couple.actor(bruno)) as tx:
        await tx.recall.record(
            asked, bruno, [Recalled(memory, "a", 1, 0.9, 0.9)], at=ahead
        )

    rows = await couples.admin.fetch(
        "select last_accessed_at <= now() + interval '1 day' as not_ahead, "
        "access_count "
        "from app.memories where id = $1",
        memory,
    )
    assert (rows[0]["not_ahead"], int_at(rows[0], "access_count")) == (True, 1)
