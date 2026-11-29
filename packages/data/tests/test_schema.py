"""Invariants the schema itself guards, whoever writes."""

from uuid import uuid4

import pytest
from conftest import Couples, TestCouple

pytestmark = pytest.mark.anyio


async def add_event(couples: Couples, couple: TestCouple, key: str) -> None:
    await couples.admin.execute(
        "insert into app.pet_events "
        "(couple_id, pet_id, source, action, rules_version, idempotency_key) "
        "values ($1, $2, 'system', 'test', 'test', $3)",
        couple.id,
        couple.pet_of_alice.id,
        key,
    )


async def test_a_person_cares_for_one_pet_only(couples: Couples) -> None:
    couple = await couples.create()
    third = uuid4()
    await couples.admin.execute(
        "insert into auth.users (id, email, aud, role) "
        "values ($1, $2, 'authenticated', 'authenticated')",
        third,
        f"{third}@twochi.test",
    )
    await couples.admin.execute(
        "insert into app.profiles (user_id, couple_id, display_name) "
        "values ($1, $2, 'Carla')",
        third,
        couple.id,
    )

    # Bruno already cares for Alice's pet: a second pet in his care is refused.
    with pytest.raises(Exception, match="duplicate key"):
        await couples.admin.execute(
            "insert into app.pets "
            "(couple_id, represents_user_id, caretaker_user_id, name, model_key) "
            "values ($1, $2, $3, 'Car', 'placeholder')",
            couple.id,
            third,
            couple.bruno,
        )


async def test_two_couples_may_use_the_same_idempotency_key(couples: Couples) -> None:
    ours = await couples.create()
    theirs = await couples.create()

    await add_event(couples, ours, "same-key")
    await add_event(couples, theirs, "same-key")


async def test_one_pet_never_repeats_an_idempotency_key(couples: Couples) -> None:
    couple = await couples.create()
    await add_event(couples, couple, "once")

    with pytest.raises(Exception, match="duplicate key"):
        await add_event(couples, couple, "once")


@pytest.mark.parametrize("affinity", [-3, 3])
async def test_an_affinity_stays_between_minus_two_and_two(
    couples: Couples, affinity: int
) -> None:
    couple = await couples.create()

    with pytest.raises(Exception, match="check constraint"):
        await couples.admin.execute(
            "insert into app.item_affinities (couple_id, pet_id, item_key, affinity) "
            "values ($1, $2, 'pizza', $3)",
            couple.id,
            couple.pet_of_alice.id,
            affinity,
        )


async def test_a_pet_has_one_affinity_per_item(couples: Couples) -> None:
    couple = await couples.create()
    insert = (
        "insert into app.item_affinities (couple_id, pet_id, item_key, affinity) "
        "values ($1, $2, 'pizza', 1)"
    )
    await couples.admin.execute(insert, couple.id, couple.pet_of_alice.id)

    with pytest.raises(Exception, match="duplicate key"):
        await couples.admin.execute(insert, couple.id, couple.pet_of_alice.id)


async def test_a_taste_belongs_to_a_pet_of_its_own_couple(couples: Couples) -> None:
    ours = await couples.create()
    theirs = await couples.create()

    with pytest.raises(Exception, match="foreign key"):
        await couples.admin.execute(
            "insert into app.item_affinities (couple_id, pet_id, item_key, affinity) "
            "values ($1, $2, 'pizza', 1)",
            ours.id,
            theirs.pet_of_alice.id,
        )


INSERT_TRAIT = (
    "insert into app.persona_traits (couple_id, pet_id, author_user_id, "
    "perspective, category, content, idempotency_key) "
    "values ($1, $2, $3, $4, $5, $6, $7)"
)


async def add_trait(
    couples: Couples,
    couple: TestCouple,
    *,
    perspective: str = "self",
    category: str = "likes",
    content: str = "Odia el cilantro",
    key: str = "k-1",
    pet: object = None,
) -> None:
    """A trait on Alice's pet, by Alice (self) or by Bruno (partner)."""
    author = couple.alice if perspective == "self" else couple.bruno
    await couples.admin.execute(
        INSERT_TRAIT,
        couple.id,
        pet or couple.pet_of_alice.id,
        author,
        perspective,
        category,
        content,
        key,
    )


@pytest.mark.parametrize(
    "content", ["", "   ", "x" * 201], ids=["empty", "blank", "long"]
)
async def test_a_trait_is_one_short_sentence(couples: Couples, content: str) -> None:
    couple = await couples.create()

    with pytest.raises(Exception, match="check constraint"):
        await add_trait(couples, couple, content=content)


async def test_a_trait_has_one_of_the_fixed_categories(couples: Couples) -> None:
    couple = await couples.create()

    with pytest.raises(Exception, match="check constraint"):
        await add_trait(couples, couple, category="secrets")


async def test_a_sensitive_topic_is_only_the_persons_own(couples: Couples) -> None:
    couple = await couples.create()
    await add_trait(couples, couple, category="sensitive", key="own")

    with pytest.raises(Exception, match="check constraint"):
        await add_trait(
            couples, couple, perspective="partner", category="sensitive", key="theirs"
        )


async def test_an_author_never_repeats_a_key(couples: Couples) -> None:
    couple = await couples.create()
    await add_trait(couples, couple, key="once")
    # The other person may use the same key: keys are per author.
    await add_trait(couples, couple, perspective="partner", key="once")

    with pytest.raises(Exception, match="duplicate key"):
        await add_trait(couples, couple, key="once")


async def test_a_trait_belongs_to_a_pet_of_its_own_couple(couples: Couples) -> None:
    ours = await couples.create()
    theirs = await couples.create()

    with pytest.raises(Exception, match="foreign key"):
        await add_trait(couples, ours, pet=theirs.pet_of_alice.id)


INSERT_SAMPLE = (
    "insert into app.style_samples (couple_id, pet_id, author_user_id, content, "
    "idempotency_key) values ($1, $2, $3, $4, $5)"
)


async def add_sample(
    couples: Couples,
    couple: TestCouple,
    *,
    content: str = "jajaja vale",
    key: str = "k-1",
    pet: object = None,
) -> None:
    """A style sample of Alice's, on her pet."""
    await couples.admin.execute(
        INSERT_SAMPLE,
        couple.id,
        pet or couple.pet_of_alice.id,
        couple.alice,
        content,
        key,
    )


@pytest.mark.parametrize(
    "content",
    ["", "   ", "\u200d", " \u200d\u200d ", "x" * 301],
    ids=["empty", "blank", "joiner", "joiners", "long"],
)
async def test_a_style_sample_is_a_short_message_with_something_to_read(
    couples: Couples, content: str
) -> None:
    couple = await couples.create()

    with pytest.raises(Exception, match="check constraint"):
        await add_sample(couples, couple, content=content)


async def test_a_style_sample_keeps_the_joiners_of_its_emoji(couples: Couples) -> None:
    couple = await couples.create()

    # Four code points (U+1F937, U+200D, U+2640, U+FE0F) and 296 more: 300 in all.
    await add_sample(
        couples, couple, content="\U0001f937\u200d\u2640\ufe0f" + "x" * 296
    )


async def test_an_author_never_repeats_a_style_sample_key(couples: Couples) -> None:
    couple = await couples.create()
    await add_sample(couples, couple, key="once")

    with pytest.raises(Exception, match="duplicate key"):
        await add_sample(couples, couple, key="once")


async def test_a_style_sample_belongs_to_a_pet_of_its_own_couple(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()

    with pytest.raises(Exception, match="foreign key"):
        await add_sample(couples, ours, pet=theirs.pet_of_alice.id)
