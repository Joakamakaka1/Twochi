"""What the Recuerdos screen shows each person (GLOSSARY.md, «Recuerdos») and who may
share a memory: what the pet they care for keeps of what they told it, and what their
partner shared with their own pet. Never the partner's private memories, whatever the
query that fetched them returned."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from twochi_domain.ids import MemoryId, PetId, UserId
from twochi_domain.memory import (
    FORGET_GRACE,
    KeptMemory,
    MemoryKind,
    Recollections,
    Visibility,
    may_change_visibility,
    may_forget,
    purge_cutoff,
    recollections_of,
)

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
ALICE = UserId(uuid4())
BRUNO = UserId(uuid4())
# Alice's pet represents Alice, and Bruno cares for it; the other way round for Bruno's.
PET_OF_ALICE = PetId(uuid4())
PET_OF_BRUNO = PetId(uuid4())


def memory(
    content: str,
    *,
    speaker: UserId,
    pet: PetId,
    visibility: Visibility = Visibility.SPEAKER,
    age: timedelta = timedelta(0),
    retired: bool = False,
) -> KeptMemory:
    return KeptMemory(
        id=MemoryId(uuid4()),
        pet_id=pet,
        speaker=speaker,
        visibility=visibility,
        kind=MemoryKind.FACT,
        content=content,
        occurred_at=None,
        created_at=NOW - age,
        retired=retired,
    )


def bruno_sees(*memories: KeptMemory) -> Recollections:
    return recollections_of(
        BRUNO, cares_for=PET_OF_ALICE, represented_by=PET_OF_BRUNO, memories=memories
    )


def test_a_person_sees_what_they_told_the_pet_they_care_for() -> None:
    told = memory("Bruno tiene un perro.", speaker=BRUNO, pet=PET_OF_ALICE)

    assert bruno_sees(told) == Recollections(mine=(told,), shared_with_my_pet=())


def test_what_the_partner_shared_with_my_pet_is_listed_apart() -> None:
    shared = memory(
        "Alice odia el cilantro.",
        speaker=ALICE,
        pet=PET_OF_BRUNO,
        visibility=Visibility.COUPLE,
    )

    assert bruno_sees(shared) == Recollections(mine=(), shared_with_my_pet=(shared,))


def test_the_partners_private_memories_are_never_listed() -> None:
    private_on_my_pet = memory("Secreto.", speaker=ALICE, pet=PET_OF_BRUNO)
    private_on_hers = memory("Otro secreto.", speaker=ALICE, pet=PET_OF_ALICE)

    seen = bruno_sees(private_on_my_pet, private_on_hers)

    assert seen == Recollections(mine=(), shared_with_my_pet=())


def test_what_i_shared_stays_in_mine_and_is_not_shown_back_as_shared_with_my_pet() -> (
    None
):
    shared_by_me = memory(
        "Bruno es alérgico.",
        speaker=BRUNO,
        pet=PET_OF_ALICE,
        visibility=Visibility.COUPLE,
    )

    assert bruno_sees(shared_by_me) == Recollections(
        mine=(shared_by_me,), shared_with_my_pet=()
    )


def test_what_a_pet_keeps_of_someone_elses_couple_is_not_listed() -> None:
    elsewhere = memory(
        "De otra pareja.",
        speaker=UserId(uuid4()),
        pet=PetId(uuid4()),
        visibility=Visibility.COUPLE,
    )

    assert bruno_sees(elsewhere) == Recollections(mine=(), shared_with_my_pet=())


def test_retired_memories_are_not_listed() -> None:
    forgotten = memory("Olvidada.", speaker=BRUNO, pet=PET_OF_ALICE, retired=True)
    gone_shared = memory(
        "Compartida y retirada.",
        speaker=ALICE,
        pet=PET_OF_BRUNO,
        visibility=Visibility.COUPLE,
        retired=True,
    )

    assert bruno_sees(forgotten, gone_shared) == Recollections(
        mine=(), shared_with_my_pet=()
    )


def test_each_list_has_the_newest_first() -> None:
    old = memory("Vieja.", speaker=BRUNO, pet=PET_OF_ALICE, age=timedelta(days=3))
    new = memory("Nueva.", speaker=BRUNO, pet=PET_OF_ALICE, age=timedelta(hours=1))
    middle = memory("Media.", speaker=BRUNO, pet=PET_OF_ALICE, age=timedelta(days=1))

    assert bruno_sees(old, new, middle).mine == (new, middle, old)


def test_without_pets_there_is_nothing_to_list() -> None:
    told = memory("Algo.", speaker=BRUNO, pet=PET_OF_ALICE)

    seen = recollections_of(BRUNO, cares_for=None, represented_by=None, memories=[told])

    assert seen == Recollections(mine=(), shared_with_my_pet=())


def test_only_who_told_a_memory_may_change_who_reads_it() -> None:
    private = memory("Privada.", speaker=BRUNO, pet=PET_OF_ALICE)
    shared = memory(
        "Compartida.", speaker=BRUNO, pet=PET_OF_ALICE, visibility=Visibility.COUPLE
    )

    assert may_change_visibility(private, BRUNO)
    assert may_change_visibility(shared, BRUNO)
    assert not may_change_visibility(private, ALICE)
    assert not may_change_visibility(shared, ALICE)


def test_a_retired_memory_is_not_shared_or_unshared() -> None:
    retired = memory("Retirada.", speaker=BRUNO, pet=PET_OF_ALICE, retired=True)

    assert not may_change_visibility(retired, BRUNO)


def test_a_memory_with_no_speaker_is_nobodys_to_change() -> None:
    orphan = KeptMemory(
        id=MemoryId(uuid4()),
        pet_id=PET_OF_ALICE,
        speaker=None,
        visibility=Visibility.SPEAKER,
        kind=MemoryKind.FACT,
        content="Sin dueño.",
        occurred_at=None,
        created_at=NOW,
        retired=False,
    )

    assert not may_change_visibility(orphan, BRUNO)


def test_only_who_told_a_memory_may_forget_it() -> None:
    private = memory("Privada.", speaker=BRUNO, pet=PET_OF_ALICE)
    shared = memory(
        "Compartida.", speaker=BRUNO, pet=PET_OF_ALICE, visibility=Visibility.COUPLE
    )

    assert may_forget(private, BRUNO)
    assert may_forget(shared, BRUNO)
    # Not the partner, who reads the shared one but did not tell it.
    assert not may_forget(private, ALICE)
    assert not may_forget(shared, ALICE)


def test_a_retired_memory_is_not_forgotten_again() -> None:
    retired = memory("Retirada.", speaker=BRUNO, pet=PET_OF_ALICE, retired=True)

    assert not may_forget(retired, BRUNO)


def test_a_memory_the_extraction_dropped_may_still_be_forgotten_by_who_told_it() -> (
    None
):
    dropped = replace(
        memory("Descartada.", speaker=BRUNO, pet=PET_OF_ALICE, retired=True),
        dropped=True,
    )

    assert may_forget(dropped, BRUNO)
    assert not may_forget(dropped, ALICE)
    # Once what it came from is forgotten it is not dropped any more: it is forgotten.
    assert not may_forget(replace(dropped, dropped=False, forgotten=True), BRUNO)


def test_a_memory_with_no_speaker_is_nobodys_to_forget() -> None:
    orphan = KeptMemory(
        id=MemoryId(uuid4()),
        pet_id=PET_OF_ALICE,
        speaker=None,
        visibility=Visibility.SPEAKER,
        kind=MemoryKind.FACT,
        content="Sin dueño.",
        occurred_at=None,
        created_at=NOW,
        retired=False,
    )

    assert not may_forget(orphan, BRUNO)


def test_what_was_forgotten_is_purged_after_thirty_days() -> None:
    assert timedelta(days=30) == FORGET_GRACE
    assert purge_cutoff(NOW) == NOW - timedelta(days=30)
