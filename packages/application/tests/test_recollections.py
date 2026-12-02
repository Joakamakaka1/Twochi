"""`list_recollections` and `change_memory_visibility` against local Supabase with real
RLS (GLOSSARY.md, «Recuerdos»): each person sees what they told the pet they care for,
and apart from it what their partner shared with their own pet; never the partner's
private memories. Only who told a memory shares it or stops sharing it."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from conftest import API_URL, Couples, TestCouple

from twochi_application.actors import UserActor
from twochi_application.recollections import (
    ChangeMemoryVisibility,
    MemoryNotFoundError,
    change_memory_visibility,
    list_recollections,
)
from twochi_data.database import PostgresDatabase
from twochi_domain.ids import MemoryId, UserId
from twochi_domain.memory import Visibility

pytestmark = pytest.mark.anyio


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
    *,
    speaker: UserId,
    content: str,
    visibility: str = "speaker",
) -> MemoryId:
    """A memory the speaker told the pet they care for (Alice's pet is Bruno's to care
    for, and the other way round), with a vector of equal parts."""
    pet = couple.pet_of_alice.id if speaker == couple.bruno else couple.pet_of_bruno.id
    rows = await couples.admin.fetch(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, visibility, "
        "kind, content, content_hash, importance, embedding, embedding_model, "
        "extraction_version) "
        "values ($1, $2, $3, $4, 'fact', $5, md5($5), 5, "
        "array_fill(0.1::real, array[1024])::extensions.vector, 'test-model', 'test') "
        "returning id",
        couple.id,
        pet,
        speaker,
        visibility,
        content,
    )
    return MemoryId(UUID(str(rows[0]["id"])))


async def retire(couples: Couples, memory: MemoryId, column: str) -> None:
    """Retire the memory as the worker would: deleted, or replaced by another memory of
    the same pet."""
    if column == "deleted_at":
        await couples.admin.execute(
            "update app.memories set deleted_at = now() where id = $1", memory
        )
    else:
        await couples.admin.execute(
            "update app.memories set superseded_by = ("
            "  select id from app.memories where id <> $1 and pet_id = ("
            "    select pet_id from app.memories where id = $1) limit 1) "
            "where id = $1",
            memory,
        )


async def visibility_of(couples: Couples, memory: MemoryId) -> str:
    rows = await couples.admin.fetch(
        "select visibility from app.memories where id = $1", memory
    )
    return str(rows[0]["visibility"])


async def set_visibility(
    db: PostgresDatabase, who: UserActor, memory: MemoryId, to: Visibility
) -> None:
    await change_memory_visibility(
        ChangeMemoryVisibility(actor=who, memory_id=memory, visibility=to), db=db
    )


async def test_a_person_sees_what_they_told_and_what_their_partner_shared(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    told = await remember(
        couples, couple, speaker=couple.bruno, content="Bruno tiene un perro."
    )
    shared_by_alice = await remember(
        couples,
        couple,
        speaker=couple.alice,
        content="Alice odia el cilantro.",
        visibility="couple",
    )

    seen = await list_recollections(couple.actor(couple.bruno), db=db)

    assert [m.id for m in seen.mine] == [told]
    assert [m.id for m in seen.shared_with_my_pet] == [shared_by_alice]
    assert seen.mine[0].content == "Bruno tiene un perro."
    assert seen.mine[0].visibility is Visibility.SPEAKER
    assert seen.shared_with_my_pet[0].visibility is Visibility.COUPLE


async def test_a_person_never_sees_the_private_memories_of_their_partner(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await remember(couples, couple, speaker=couple.bruno, content="Secreto de Bruno.")
    await remember(couples, couple, speaker=couple.alice, content="Secreto de Alice.")

    alice = await list_recollections(couple.actor(couple.alice), db=db)
    bruno = await list_recollections(couple.actor(couple.bruno), db=db)

    assert [m.content for m in alice.mine] == ["Secreto de Alice."]
    assert alice.shared_with_my_pet == ()
    assert [m.content for m in bruno.mine] == ["Secreto de Bruno."]
    assert bruno.shared_with_my_pet == ()


async def test_what_a_person_shared_stays_theirs_and_their_partner_reads_it(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    shared = await remember(
        couples,
        couple,
        speaker=couple.bruno,
        content="Bruno es alérgico.",
        visibility="couple",
    )

    bruno = await list_recollections(couple.actor(couple.bruno), db=db)
    alice = await list_recollections(couple.actor(couple.alice), db=db)

    assert [m.id for m in bruno.mine] == [shared]
    assert bruno.shared_with_my_pet == ()
    # Alice reads it as what Bruno shared with her own pet, and never as her own.
    assert alice.mine == ()
    assert [m.id for m in alice.shared_with_my_pet] == [shared]


@pytest.mark.parametrize("column", ["deleted_at", "superseded_by"])
async def test_retired_memories_are_not_listed(
    couples: Couples, db: PostgresDatabase, column: str
) -> None:
    couple = await couples.create()
    kept = await remember(couples, couple, speaker=couple.bruno, content="Sigue.")
    retired = await remember(couples, couple, speaker=couple.bruno, content="Se fue.")
    # `superseded_by` points to any other memory of the pet, which here is `kept`.
    await retire(couples, retired, column)

    seen = await list_recollections(couple.actor(couple.bruno), db=db)

    assert [m.id for m in seen.mine] == [kept]


async def test_the_newest_memory_comes_first(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    first = await remember(couples, couple, speaker=couple.bruno, content="Primera.")
    second = await remember(couples, couple, speaker=couple.bruno, content="Segunda.")
    await couples.admin.execute(
        "update app.memories set created_at = now() - interval '1 day' where id = $1",
        first,
    )

    seen = await list_recollections(couple.actor(couple.bruno), db=db)

    assert [m.id for m in seen.mine] == [second, first]


async def test_a_second_couple_sees_nothing_of_the_first(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    await remember(couples, theirs, speaker=theirs.bruno, content="Privada.")
    await remember(
        couples,
        theirs,
        speaker=theirs.alice,
        content="Compartida.",
        visibility="couple",
    )

    for person in (ours.alice, ours.bruno):
        seen = await list_recollections(ours.actor(person), db=db)

        assert seen.mine == ()
        assert seen.shared_with_my_pet == ()


async def test_a_couple_without_pets_has_no_memories_to_list(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(with_pets=False)

    seen = await list_recollections(couple.actor(couple.bruno), db=db)

    assert seen.mine == ()
    assert seen.shared_with_my_pet == ()


async def test_sharing_and_unsharing_changes_what_the_partner_reads(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    memory = await remember(couples, couple, speaker=couple.bruno, content="Plan.")
    bruno, alice = couple.actor(couple.bruno), couple.actor(couple.alice)

    await set_visibility(db, bruno, memory, Visibility.COUPLE)

    assert await visibility_of(couples, memory) == "couple"
    shared = (await list_recollections(alice, db=db)).shared_with_my_pet
    assert [m.id for m in shared] == [memory]
    mine = (await list_recollections(bruno, db=db)).mine
    assert [m.visibility for m in mine] == [Visibility.COUPLE]

    await set_visibility(db, bruno, memory, Visibility.SPEAKER)

    assert await visibility_of(couples, memory) == "speaker"
    assert (await list_recollections(alice, db=db)).shared_with_my_pet == ()


async def test_sharing_what_is_already_shared_changes_nothing_and_does_not_fail(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    memory = await remember(
        couples, couple, speaker=couple.bruno, content="Ya.", visibility="couple"
    )

    await set_visibility(db, couple.actor(couple.bruno), memory, Visibility.COUPLE)

    assert await visibility_of(couples, memory) == "couple"


async def test_the_returned_memory_is_as_stored(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    memory = await remember(couples, couple, speaker=couple.bruno, content="Plan.")

    changed = await change_memory_visibility(
        ChangeMemoryVisibility(
            actor=couple.actor(couple.bruno),
            memory_id=memory,
            visibility=Visibility.COUPLE,
        ),
        db=db,
    )

    assert changed.id == memory
    assert changed.content == "Plan."
    assert changed.visibility is Visibility.COUPLE


@pytest.mark.parametrize("visibility", ["speaker", "couple"])
@pytest.mark.parametrize("to", [Visibility.SPEAKER, Visibility.COUPLE])
async def test_the_other_person_changes_nothing_of_what_they_did_not_tell(
    couples: Couples, db: PostgresDatabase, visibility: str, to: Visibility
) -> None:
    couple = await couples.create()
    memory = await remember(
        couples,
        couple,
        speaker=couple.bruno,
        content="De Bruno.",
        visibility=visibility,
    )

    with pytest.raises(MemoryNotFoundError):
        await set_visibility(db, couple.actor(couple.alice), memory, to)

    assert await visibility_of(couples, memory) == visibility


@pytest.mark.parametrize("to", [Visibility.SPEAKER, Visibility.COUPLE])
async def test_a_second_couple_changes_nothing_of_the_first(
    couples: Couples, db: PostgresDatabase, to: Visibility
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    memory = await remember(couples, theirs, speaker=theirs.bruno, content="Suya.")

    for person in (ours.alice, ours.bruno):
        with pytest.raises(MemoryNotFoundError):
            await set_visibility(db, ours.actor(person), memory, to)

    assert await visibility_of(couples, memory) == "speaker"


async def test_an_unknown_memory_is_not_found(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()

    with pytest.raises(MemoryNotFoundError):
        await set_visibility(
            db,
            couple.actor(couple.bruno),
            MemoryId(UUID(int=7)),
            Visibility.COUPLE,
        )


@pytest.mark.parametrize("column", ["deleted_at", "superseded_by"])
async def test_a_retired_memory_is_not_shared(
    couples: Couples, db: PostgresDatabase, column: str
) -> None:
    couple = await couples.create()
    await remember(couples, couple, speaker=couple.bruno, content="Otra.")
    retired = await remember(couples, couple, speaker=couple.bruno, content="Fuera.")
    await retire(couples, retired, column)

    with pytest.raises(MemoryNotFoundError):
        await set_visibility(db, couple.actor(couple.bruno), retired, Visibility.COUPLE)

    assert await visibility_of(couples, retired) == "speaker"
