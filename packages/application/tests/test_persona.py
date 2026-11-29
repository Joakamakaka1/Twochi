"""The Ficha's use cases against local Supabase with real RLS; only the clock is fake.

Each person writes how they are (`self`, on the pet that represents them) and how they
see their partner (`partner`, on the pet they care for). Only the author edits and
deletes; the person a trait is about switches off what their partner wrote of them; a
sensitive topic is read by its author alone.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import ADMIN_URL, API_URL, Couples, TestCouple

from twochi_application.actors import UserActor
from twochi_application.care import IdempotencyKeyReusedError, PetNotFoundError
from twochi_application.persona import (
    AddPersonaTrait,
    AddStyleSample,
    CategoryNotAllowedError,
    ChangePersonaTrait,
    DeletePersonaTrait,
    DeleteStyleSample,
    PersonaSide,
    PersonaView,
    StyleSampleNotFoundError,
    StyleSamplesFullError,
    TraitChangeRefusedError,
    TraitNotFoundError,
    TraitsFullError,
    add_persona_trait,
    add_style_sample,
    change_persona_trait,
    delete_persona_trait,
    delete_style_sample,
    get_persona,
)
from twochi_application.testing import FixedClock
from twochi_data.database import PostgresDatabase
from twochi_data.sql import Connection, connect, int_at
from twochi_domain.ids import PetId, StyleSampleId, TraitId
from twochi_domain.persona import (
    STYLE_SAMPLE_MAX_COUNT,
    TRAIT_MAX_COUNT,
    PersonaTrait,
    Perspective,
    StyleSample,
    TraitAction,
    TraitCategory,
)

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
NOT_SENSITIVE = [c for c in TraitCategory if c is not TraitCategory.SENSITIVE]


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def add(
    db: PostgresDatabase,
    actor: UserActor,
    pet_id: PetId,
    *,
    category: TraitCategory = TraitCategory.LIKES,
    content: str = "Odia el cilantro",
    key: str | None = None,
    at: datetime = T0,
) -> PersonaTrait:
    command = AddPersonaTrait(
        actor=actor,
        pet_id=pet_id,
        category=category,
        content=content,
        idempotency_key=key or str(uuid4()),
    )
    return (await add_persona_trait(command, db=db, clock=FixedClock(at))).trait


async def edit(
    db: PostgresDatabase, actor: UserActor, trait_id: TraitId, content: str
) -> PersonaTrait:
    command = ChangePersonaTrait(actor=actor, trait_id=trait_id, content=content)
    return (await change_persona_trait(command, db=db)).trait


async def switch(
    db: PostgresDatabase, actor: UserActor, trait_id: TraitId, *, active: bool
) -> PersonaTrait:
    command = ChangePersonaTrait(actor=actor, trait_id=trait_id, is_active=active)
    return (await change_persona_trait(command, db=db)).trait


async def delete(db: PostgresDatabase, actor: UserActor, trait_id: TraitId) -> None:
    command = DeletePersonaTrait(actor=actor, trait_id=trait_id)
    await delete_persona_trait(command, db=db, clock=FixedClock(T0))


async def persona(db: PostgresDatabase, actor: UserActor) -> PersonaView:
    return await get_persona(actor, db=db)


def traits_of(side: PersonaSide) -> tuple[PersonaTrait, ...]:
    return tuple(seen.trait for seen in side.traits)


def actions_of(side: PersonaSide) -> list[tuple[str, TraitAction]]:
    return [(seen.trait.content, seen.action) for seen in side.traits]


def contents(traits: Sequence[PersonaTrait]) -> list[str]:
    return [trait.content for trait in traits]


@pytest.mark.parametrize("category", list(TraitCategory))
async def test_a_person_writes_how_they_are_in_every_category(
    couples: Couples, db: PostgresDatabase, category: TraitCategory
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)

    added = await add(db, alice, couple.pet_of_alice.id, category=category)

    assert added.perspective is Perspective.SELF
    assert added.category is category
    assert added.author_user_id == couple.alice
    assert added.represents_user_id == couple.alice
    assert added.is_active
    assert added.created_at == T0
    view = await persona(db, alice)
    assert view.about_me.pet_id == couple.pet_of_alice.id
    assert traits_of(view.about_me) == (added,)


@pytest.mark.parametrize("category", NOT_SENSITIVE)
async def test_a_person_writes_how_they_see_their_partner(
    couples: Couples, db: PostgresDatabase, category: TraitCategory
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)

    # Alice cares for Bruno's pet: what she writes there is how she sees him.
    added = await add(db, alice, couple.pet_of_bruno.id, category=category)

    assert added.perspective is Perspective.PARTNER
    assert added.represents_user_id == couple.bruno
    view = await persona(db, alice)
    assert view.about_partner.pet_id == couple.pet_of_bruno.id
    assert traits_of(view.about_partner) == (added,)
    assert traits_of(view.about_me) == ()


async def test_nobody_writes_a_sensitive_topic_about_their_partner(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)

    with pytest.raises(CategoryNotAllowedError):
        await add(db, alice, couple.pet_of_bruno.id, category=TraitCategory.SENSITIVE)
    assert traits_of((await persona(db, alice)).about_partner) == ()


async def test_both_people_see_both_perspectives_in_the_order_written(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice, bruno = couple.actor(couple.alice), couple.actor(couple.bruno)
    alis = couple.pet_of_alice.id
    first = await add(db, alice, alis, content="Canta en la ducha")
    second = await add(
        db, bruno, alis, content="Dice «ahora voy»", at=T0 + timedelta(minutes=1)
    )

    alices_view, brunos_view = await persona(db, alice), await persona(db, bruno)

    # Alice reads it as how she is; Bruno, as how he sees her.
    assert traits_of(alices_view.about_me) == (first, second)
    assert traits_of(brunos_view.about_partner) == (first, second)


@pytest.mark.parametrize("on", ["alice", "bruno"], ids=["self", "partner"])
async def test_the_author_edits_their_trait(
    couples: Couples, db: PostgresDatabase, on: str
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id if on == "alice" else couple.pet_of_bruno.id
    added = await add(db, alice, pet)

    edited = await edit(db, alice, added.id, "Le encanta el cilantro")

    assert edited.content == "Le encanta el cilantro"
    view = await persona(db, alice)
    side = view.about_me if on == "alice" else view.about_partner
    assert contents(traits_of(side)) == ["Le encanta el cilantro"]


@pytest.mark.parametrize("on", ["alice", "bruno"], ids=["self", "partner"])
async def test_the_author_deletes_their_trait_once_and_for_all(
    couples: Couples, db: PostgresDatabase, on: str
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id if on == "alice" else couple.pet_of_bruno.id
    added = await add(db, alice, pet)

    await delete(db, alice, added.id)
    # Deleting again, as a retry would, changes nothing.
    await delete(db, alice, added.id)

    view = await persona(db, alice)
    assert traits_of(view.about_me) == ()
    assert traits_of(view.about_partner) == ()
    with pytest.raises(TraitNotFoundError):
        await edit(db, alice, added.id, "Otra cosa")


async def test_the_represented_person_switches_off_what_their_partner_wrote(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice, bruno = couple.actor(couple.alice), couple.actor(couple.bruno)
    by_bruno = await add(db, bruno, couple.pet_of_alice.id)

    switched_off = await switch(db, alice, by_bruno.id, active=False)

    assert not switched_off.is_active
    # Bruno, the author, sees it switched off; Alice still sees it, to switch it on.
    assert [
        t.is_active for t in traits_of((await persona(db, bruno)).about_partner)
    ] == [False]
    assert [t.is_active for t in traits_of((await persona(db, alice)).about_me)] == [
        False
    ]

    switched_on = await switch(db, alice, by_bruno.id, active=True)

    assert switched_on.is_active


async def test_the_represented_person_never_edits_nor_deletes_what_their_partner_wrote(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    by_bruno = await add(db, couple.actor(couple.bruno), couple.pet_of_alice.id)

    with pytest.raises(TraitChangeRefusedError):
        await edit(db, alice, by_bruno.id, "No es verdad")
    with pytest.raises(TraitChangeRefusedError):
        await delete(db, alice, by_bruno.id)
    assert contents(traits_of((await persona(db, alice)).about_me)) == [
        "Odia el cilantro"
    ]


async def test_the_author_never_switches_their_own_trait(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    about_alice = await add(db, bruno, couple.pet_of_alice.id)
    about_himself = await add(db, bruno, couple.pet_of_bruno.id)

    for trait in (about_alice, about_himself):
        with pytest.raises(TraitChangeRefusedError):
            await switch(db, bruno, trait.id, active=False)


async def test_the_caretaker_never_touches_what_their_partner_wrote_of_themselves(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    bruno = couple.actor(couple.bruno)
    by_alice = await add(db, couple.actor(couple.alice), couple.pet_of_alice.id)

    with pytest.raises(TraitChangeRefusedError):
        await edit(db, bruno, by_alice.id, "Otra cosa")
    with pytest.raises(TraitChangeRefusedError):
        await switch(db, bruno, by_alice.id, active=False)
    with pytest.raises(TraitChangeRefusedError):
        await delete(db, bruno, by_alice.id)


async def test_a_sensitive_topic_is_read_by_its_author_alone(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice, bruno = couple.actor(couple.alice), couple.actor(couple.bruno)
    sensitive = await add(
        db,
        alice,
        couple.pet_of_alice.id,
        category=TraitCategory.SENSITIVE,
        content="Su abuela",
    )
    likes = await add(
        db,
        alice,
        couple.pet_of_alice.id,
        content="Le gusta el mar",
        at=T0 + timedelta(minutes=1),
    )

    assert traits_of((await persona(db, alice)).about_me) == (sensitive, likes)
    assert traits_of((await persona(db, bruno)).about_partner) == (likes,)
    # Hidden from Bruno: as if it did not exist.
    with pytest.raises(TraitNotFoundError):
        await edit(db, bruno, sensitive.id, "Otra cosa")
    with pytest.raises(TraitNotFoundError):
        await delete(db, bruno, sensitive.id)


async def test_the_same_key_adds_one_trait(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)

    first = await add(db, alice, couple.pet_of_alice.id, key="tap-1")
    retried = await add(db, alice, couple.pet_of_alice.id, key="tap-1")

    assert retried == first
    assert traits_of((await persona(db, alice)).about_me) == (first,)


async def test_two_adds_with_the_same_key_at_once_add_one_trait(
    couples: Couples,
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    first_db = PostgresDatabase(API_URL, require_tls=False)
    second_db = PostgresDatabase(API_URL, require_tls=False)
    try:
        first, second = await asyncio.gather(
            add(first_db, alice, couple.pet_of_alice.id, key="tap-1"),
            add(second_db, alice, couple.pet_of_alice.id, key="tap-1"),
        )
        view = await persona(first_db, alice)
    finally:
        await first_db.close()
        await second_db.close()

    assert first == second
    assert traits_of(view.about_me) == (first,)


async def test_a_key_reused_for_another_trait_is_refused(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    await add(db, alice, couple.pet_of_alice.id, key="tap-1")

    with pytest.raises(IdempotencyKeyReusedError):
        await add(
            db,
            alice,
            couple.pet_of_alice.id,
            key="tap-1",
            category=TraitCategory.QUIRKS,
        )
    with pytest.raises(IdempotencyKeyReusedError):
        await add(db, alice, couple.pet_of_bruno.id, key="tap-1")


async def test_before_the_pets_are_born_the_ficha_is_empty(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(with_pets=False)
    alice = couple.actor(couple.alice)

    view = await persona(db, alice)

    assert (view.about_me.pet_id, traits_of(view.about_me)) == (None, ())
    assert (view.about_partner.pet_id, traits_of(view.about_partner)) == (None, ())
    with pytest.raises(PetNotFoundError):
        await add(db, alice, couple.pet_of_alice.id)


async def two_couples_with_traits(
    couples: Couples, db: PostgresDatabase
) -> tuple[TestCouple, TestCouple, PersonaTrait]:
    ours = await couples.create()
    theirs = await couples.create()
    trait = await add(db, ours.actor(ours.bruno), ours.pet_of_alice.id)
    return ours, theirs, trait


async def test_another_couple_neither_reads_nor_writes_our_ficha(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours, theirs, trait = await two_couples_with_traits(couples, db)
    # A forged mix: our Alice's id with the other couple's claim.
    intruder = theirs.actor(ours.alice)

    view = await persona(db, intruder)
    assert (traits_of(view.about_me), traits_of(view.about_partner)) == ((), ())
    with pytest.raises(PetNotFoundError):
        await add(db, intruder, ours.pet_of_alice.id)
    with pytest.raises(TraitNotFoundError):
        await switch(db, intruder, trait.id, active=False)
    with pytest.raises(TraitNotFoundError):
        await delete(db, intruder, trait.id)
    assert traits_of((await persona(db, ours.actor(ours.alice))).about_me) == (trait,)


async def test_a_token_without_the_second_factor_neither_reads_nor_writes(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours, _theirs, trait = await two_couples_with_traits(couples, db)
    without_second_factor = ours.actor(ours.alice, aal="aal1")

    view = await persona(db, without_second_factor)
    assert (view.about_me.pet_id, traits_of(view.about_me)) == (None, ())
    with pytest.raises(PetNotFoundError):
        await add(db, without_second_factor, ours.pet_of_alice.id)
    with pytest.raises(TraitNotFoundError):
        await switch(db, without_second_factor, trait.id, active=False)
    assert traits_of((await persona(db, ours.actor(ours.alice))).about_me) == (trait,)


async def test_each_person_is_told_what_they_may_do_with_each_trait(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice, bruno = couple.actor(couple.alice), couple.actor(couple.bruno)
    alis = couple.pet_of_alice.id
    await add(db, alice, alis, content="Canta en la ducha")
    await add(db, bruno, alis, content="Gruñe con hambre", at=T0 + timedelta(minutes=1))

    alices_view, brunos_view = await persona(db, alice), await persona(db, bruno)

    assert actions_of(alices_view.about_me) == [
        ("Canta en la ducha", TraitAction.EDIT),
        ("Gruñe con hambre", TraitAction.SWITCH),
    ]
    assert actions_of(brunos_view.about_partner) == [
        ("Canta en la ducha", TraitAction.READ),
        ("Gruñe con hambre", TraitAction.EDIT),
    ]


async def test_adding_and_changing_say_what_the_person_may_do_next(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice, bruno = couple.actor(couple.alice), couple.actor(couple.bruno)
    by_bruno = await add_persona_trait(
        AddPersonaTrait(
            actor=bruno,
            pet_id=couple.pet_of_alice.id,
            category=TraitCategory.QUIRKS,
            content="Canta en la ducha",
            idempotency_key="k-1",
        ),
        db=db,
        clock=FixedClock(T0),
    )
    switched = await change_persona_trait(
        ChangePersonaTrait(actor=alice, trait_id=by_bruno.trait.id, is_active=False),
        db=db,
    )

    assert by_bruno.action is TraitAction.EDIT
    assert switched.action is TraitAction.SWITCH


async def test_each_side_says_which_categories_the_person_may_add(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()

    view = await persona(db, couple.actor(couple.alice))

    assert view.about_me.add_categories == tuple(TraitCategory)
    assert view.about_partner.add_categories == tuple(
        c for c in TraitCategory if c is not TraitCategory.SENSITIVE
    )


async def test_nothing_may_be_added_before_the_pets_are_born(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(with_pets=False)

    view = await persona(db, couple.actor(couple.alice))

    assert view.about_me.add_categories is None
    assert view.about_partner.add_categories is None


async def test_a_key_reused_with_other_words_is_refused(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    await add(
        db, alice, couple.pet_of_alice.id, key="tap-1", content="Odia el cilantro"
    )

    with pytest.raises(IdempotencyKeyReusedError):
        await add(db, alice, couple.pet_of_alice.id, key="tap-1", content="Otra cosa")


async def test_the_key_of_a_deleted_trait_adds_nothing_again(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    added = await add(db, alice, couple.pet_of_alice.id, key="tap-1")
    await delete(db, alice, added.id)

    with pytest.raises(IdempotencyKeyReusedError):
        await add(db, alice, couple.pet_of_alice.id, key="tap-1")
    assert traits_of((await persona(db, alice)).about_me) == ()


# The cap of traits (TWO-82): one author's on one pet, counted by the engine.


async def fill_traits(
    db: PostgresDatabase, actor: UserActor, pet_id: PetId, count: int = TRAIT_MAX_COUNT
) -> list[PersonaTrait]:
    return [
        await add(db, actor, pet_id, content=f"rasgo {n}", key=f"tap-{n}")
        for n in range(count)
    ]


async def test_a_person_adds_traits_up_to_the_cap_and_the_next_is_refused(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    added = await fill_traits(db, alice, pet)

    with pytest.raises(TraitsFullError):
        await add(db, alice, pet, content="uno más")

    view = await persona(db, alice)
    assert len(view.about_me.traits) == TRAIT_MAX_COUNT
    # A retry of one already stored still answers, and deleting one makes room.
    last = TRAIT_MAX_COUNT - 1
    retried = await add(db, alice, pet, content=f"rasgo {last}", key=f"tap-{last}")
    assert retried == added[-1]
    await delete(db, alice, added[0].id)
    assert (await add(db, alice, pet, content="uno más")).content == "uno más"
    with pytest.raises(TraitsFullError):
        await add(db, alice, pet, content="y otro más")


async def test_a_key_reused_at_the_cap_is_refused_as_a_key_not_as_a_cap(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    await fill_traits(db, alice, pet)

    with pytest.raises(IdempotencyKeyReusedError):
        await add(db, alice, pet, content="otra cosa", key="tap-0")


async def test_the_cap_is_per_author_and_per_pet(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    bruno = couple.actor(couple.bruno)
    await fill_traits(db, alice, couple.pet_of_alice.id)

    # What Alice wrote about herself neither stops Bruno on her pet nor Alice on his.
    assert (await add(db, bruno, couple.pet_of_alice.id)).perspective is (
        Perspective.PARTNER
    )
    assert (await add(db, alice, couple.pet_of_bruno.id)).perspective is (
        Perspective.PARTNER
    )
    with pytest.raises(TraitsFullError):
        await add(db, alice, couple.pet_of_alice.id)


async def test_a_deleted_trait_does_not_count_and_a_switched_off_one_does(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    bruno = couple.actor(couple.bruno)
    pet = couple.pet_of_alice.id
    written = await fill_traits(db, bruno, pet)
    await switch(db, alice, written[0].id, active=False)

    # Switched off, it still counts: Alice could switch it on again.
    with pytest.raises(TraitsFullError):
        await add(db, bruno, pet)
    await delete(db, bruno, written[0].id)
    assert (await add(db, bruno, pet, content="uno más")).content == "uno más"


async def test_two_traits_at_once_never_pass_the_cap(couples: Couples) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    first_db = PostgresDatabase(API_URL, require_tls=False)
    second_db = PostgresDatabase(API_URL, require_tls=False)
    holder = await connect(ADMIN_URL)
    try:
        await fill_traits(first_db, alice, pet, TRAIT_MAX_COUNT - 1)
        # Both adds wait on the pet, then go one after the other: the last place is
        # taken once, whichever comes first.
        async with holder.transaction():
            await holder.execute("select 1 from app.pets where id = $1 for update", pet)
            adds = asyncio.gather(
                add(first_db, alice, pet, content="uno"),
                add(second_db, alice, pet, content="otro"),
                return_exceptions=True,
            )
            await blocked_by(holder, 2)
        results = await adds
        view = await persona(first_db, alice)
    finally:
        await holder.close()
        await first_db.close()
        await second_db.close()

    assert sorted(type(result).__name__ for result in results) == [
        "PersonaTrait",
        "TraitsFullError",
    ]
    assert len(view.about_me.traits) == TRAIT_MAX_COUNT


# Style samples (TWO-63): each person pastes real messages of their own on the pet that
# represents them, and only they ever see them.


async def add_sample(
    db: PostgresDatabase,
    actor: UserActor,
    pet_id: PetId,
    *,
    content: str = "jajaja vale, pero tú pagas el café",
    key: str | None = None,
    at: datetime = T0,
) -> StyleSample:
    command = AddStyleSample(
        actor=actor, pet_id=pet_id, content=content, idempotency_key=key or str(uuid4())
    )
    return await add_style_sample(command, db=db, clock=FixedClock(at))


async def delete_sample(
    db: PostgresDatabase, actor: UserActor, sample_id: StyleSampleId
) -> None:
    command = DeleteStyleSample(actor=actor, sample_id=sample_id)
    await delete_style_sample(command, db=db, clock=FixedClock(T0))


async def test_a_person_pastes_style_samples_of_their_own_in_the_order_pasted(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)

    first = await add_sample(db, alice, couple.pet_of_alice.id, content="buah")
    later = T0 + timedelta(minutes=1)
    second = await add_sample(db, alice, couple.pet_of_alice.id, at=later)

    assert (first.author_user_id, first.pet_id) == (
        couple.alice,
        couple.pet_of_alice.id,
    )
    assert (first.content, first.created_at) == ("buah", T0)
    assert (await persona(db, alice)).style_samples == (first, second)


async def test_only_their_author_ever_sees_style_samples(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_sample(db, couple.actor(couple.alice), couple.pet_of_alice.id)

    # Bruno cares for Alice's pet, and his own Ficha has no samples of hers.
    assert (await persona(db, couple.actor(couple.bruno))).style_samples == ()


async def test_nobody_pastes_samples_on_the_pet_they_care_for(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)

    with pytest.raises(PetNotFoundError):
        await add_sample(db, alice, couple.pet_of_bruno.id)
    assert (await persona(db, couple.actor(couple.bruno))).style_samples == ()


async def test_the_same_key_adds_one_style_sample(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)

    first = await add_sample(db, alice, couple.pet_of_alice.id, key="tap-1")
    retried = await add_sample(db, alice, couple.pet_of_alice.id, key="tap-1")

    assert retried == first
    assert (await persona(db, alice)).style_samples == (first,)


async def test_two_samples_with_the_same_key_at_once_add_one(couples: Couples) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    first_db = PostgresDatabase(API_URL, require_tls=False)
    second_db = PostgresDatabase(API_URL, require_tls=False)
    try:
        first, second = await asyncio.gather(
            add_sample(first_db, alice, couple.pet_of_alice.id, key="tap-1"),
            add_sample(second_db, alice, couple.pet_of_alice.id, key="tap-1"),
        )
        view = await persona(first_db, alice)
    finally:
        await first_db.close()
        await second_db.close()

    assert first == second
    assert view.style_samples == (first,)


async def test_a_sample_key_reused_with_other_words_or_once_deleted_is_refused(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    added = await add_sample(db, alice, couple.pet_of_alice.id, key="tap-1")

    with pytest.raises(IdempotencyKeyReusedError):
        await add_sample(db, alice, couple.pet_of_alice.id, key="tap-1", content="otra")
    await delete_sample(db, alice, added.id)
    with pytest.raises(IdempotencyKeyReusedError):
        await add_sample(db, alice, couple.pet_of_alice.id, key="tap-1")


async def test_a_person_pastes_at_most_the_cap_of_style_samples(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    added = [
        await add_sample(db, alice, pet, content=f"mensaje {n}", key=f"tap-{n}")
        for n in range(STYLE_SAMPLE_MAX_COUNT)
    ]

    with pytest.raises(StyleSamplesFullError):
        await add_sample(db, alice, pet, content="uno más")
    # A retry of one already stored still answers, and deleting one makes room.
    last = STYLE_SAMPLE_MAX_COUNT - 1
    retried = await add_sample(
        db, alice, pet, content=f"mensaje {last}", key=f"tap-{last}"
    )
    assert retried == added[-1]
    await delete_sample(db, alice, added[0].id)
    assert (await add_sample(db, alice, pet, content="uno más")).content == "uno más"


async def test_the_author_deletes_a_style_sample_once_and_for_all(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    added = await add_sample(db, alice, couple.pet_of_alice.id)

    await delete_sample(db, alice, added.id)
    await delete_sample(db, alice, added.id)

    assert (await persona(db, alice)).style_samples == ()


async def test_nobody_else_deletes_a_style_sample(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    alice = ours.actor(ours.alice)
    added = await add_sample(db, alice, ours.pet_of_alice.id)

    for intruder in (
        ours.actor(ours.bruno),
        theirs.actor(ours.alice),
        ours.actor(ours.alice, aal="aal1"),
    ):
        with pytest.raises(StyleSampleNotFoundError):
            await delete_sample(db, intruder, added.id)
    with pytest.raises(StyleSampleNotFoundError):
        await delete_sample(db, alice, StyleSampleId(uuid4()))
    assert (await persona(db, alice)).style_samples == (added,)


async def test_another_couple_or_a_first_factor_token_pastes_no_sample(
    couples: Couples, db: PostgresDatabase
) -> None:
    ours = await couples.create()
    theirs = await couples.create()

    with pytest.raises(PetNotFoundError):
        await add_sample(db, theirs.actor(ours.alice), ours.pet_of_alice.id)
    with pytest.raises(PetNotFoundError):
        await add_sample(db, ours.actor(ours.alice, aal="aal1"), ours.pet_of_alice.id)
    assert (await persona(db, ours.actor(ours.alice))).style_samples == ()


async def test_before_the_pets_are_born_there_are_no_samples(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(with_pets=False)
    alice = couple.actor(couple.alice)

    assert (await persona(db, alice)).style_samples == ()
    with pytest.raises(PetNotFoundError):
        await add_sample(db, alice, couple.pet_of_alice.id)


async def blocked_by(holder: Connection, count: int) -> None:
    """Wait until `count` sessions wait, directly or behind another waiter, on a lock
    `holder` holds: the race is set. It asks from another session, since a transaction
    sees the activity it first read."""
    holder_pid = int_at(
        (await holder.fetch("select pg_backend_pid() as pid"))[0], "pid"
    )
    watcher = await connect(ADMIN_URL)
    try:
        async with asyncio.timeout(10):
            while True:
                rows = await watcher.fetch(_WAITING_ON, holder_pid)
                if int_at(rows[0], "value") >= count:
                    return
                await asyncio.sleep(0.01)
    finally:
        await watcher.close()


# A second waiter on the same row waits behind the first, not on the holder: follow the
# chain of who waits on whom.
_WAITING_ON = """
with recursive waiting (pid) as (
  select pid from pg_stat_activity where $1 = any(pg_blocking_pids(pid))
  union
  select a.pid from pg_stat_activity a
  join waiting w on w.pid = any(pg_blocking_pids(a.pid))
)
select count(*) as value from waiting
"""


async def test_two_samples_at_once_never_pass_the_cap(couples: Couples) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    pet = couple.pet_of_alice.id
    first_db = PostgresDatabase(API_URL, require_tls=False)
    second_db = PostgresDatabase(API_URL, require_tls=False)
    holder = await connect(ADMIN_URL)
    try:
        for n in range(STYLE_SAMPLE_MAX_COUNT - 1):
            await add_sample(first_db, alice, pet, content=f"mensaje {n}")
        # Both adds wait on the pet, then go one after the other: the last place is
        # taken once, whichever comes first.
        async with holder.transaction():
            await holder.execute("select 1 from app.pets where id = $1 for update", pet)
            adds = asyncio.gather(
                add_sample(first_db, alice, pet, content="uno"),
                add_sample(second_db, alice, pet, content="otro"),
                return_exceptions=True,
            )
            await blocked_by(holder, 2)
        results = await adds
        view = await persona(first_db, alice)
    finally:
        await holder.close()
        await first_db.close()
        await second_db.close()

    assert sorted(type(result).__name__ for result in results) == [
        "StyleSample",
        "StyleSamplesFullError",
    ]
    assert len(view.style_samples) == STYLE_SAMPLE_MAX_COUNT


async def test_a_sample_deleted_meanwhile_is_still_deleted_without_a_404(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice = couple.actor(couple.alice)
    added = await add_sample(db, alice, couple.pet_of_alice.id)
    # The first delete holds the row: the second has read it as not deleted, and its
    # update waits, then finds it deleted, as on a double tap or a retry in flight.
    holder = await connect(ADMIN_URL)
    try:
        async with holder.transaction():
            await holder.execute(
                "select 1 from app.style_samples where id = $1 for update", added.id
            )
            pending = asyncio.ensure_future(delete_sample(db, alice, added.id))
            await blocked_by(holder, 1)
            await holder.execute(
                "update app.style_samples set deleted_at = now() where id = $1",
                added.id,
            )
        await pending
    finally:
        await holder.close()

    assert (await persona(db, alice)).style_samples == ()
