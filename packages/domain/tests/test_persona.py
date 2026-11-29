"""The Ficha's rules: whose perspective a trait has, which categories each one takes,
and who sees, edits and switches off a trait."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from twochi_domain.ids import PetId, TraitId, UserId
from twochi_domain.persona import (
    TRAIT_MAX_COUNT,
    PersonaTrait,
    Perspective,
    PetPeople,
    TraitAction,
    TraitCategory,
    categories_for,
    category_allowed,
    has_room_for_trait,
    may_edit,
    may_switch,
    perspective_of,
    trait_action,
    visible_to,
)

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
ALICE = UserId(UUID("00000000-0000-4000-8000-00000000000a"))
BRUNO = UserId(UUID("00000000-0000-4000-8000-00000000000b"))
STRANGER = UserId(UUID("00000000-0000-4000-8000-00000000000c"))
# The pet that represents Alice, cared for by Bruno.
ALIS_PEOPLE = PetPeople(represents_user_id=ALICE, caretaker_user_id=BRUNO)


def trait(
    *,
    author: UserId = ALICE,
    perspective: Perspective = Perspective.SELF,
    category: TraitCategory = TraitCategory.LIKES,
) -> PersonaTrait:
    """A trait about Alice, on the pet that represents her."""
    return PersonaTrait(
        id=TraitId(UUID("00000000-0000-4000-8000-0000000000d1")),
        pet_id=PetId(UUID("00000000-0000-4000-8000-0000000000f1")),
        represents_user_id=ALICE,
        author_user_id=author,
        perspective=perspective,
        category=category,
        content="Odia el cilantro",
        is_active=True,
        created_at=T0,
    )


ALICE_ABOUT_HERSELF = trait()
BRUNO_ABOUT_ALICE = trait(author=BRUNO, perspective=Perspective.PARTNER)


def test_the_categories_are_the_fixed_eight() -> None:
    assert [category.value for category in TraitCategory] == [
        "likes",
        "dislikes",
        "quirks",
        "sayings",
        "routines",
        "inside_jokes",
        "reactions",
        "sensitive",
    ]


def test_the_person_a_pet_represents_writes_how_they_are() -> None:
    assert perspective_of(ALIS_PEOPLE, ALICE) is Perspective.SELF


def test_the_caretaker_writes_how_they_see_their_partner() -> None:
    assert perspective_of(ALIS_PEOPLE, BRUNO) is Perspective.PARTNER


def test_someone_outside_the_pet_has_no_perspective_on_it() -> None:
    assert perspective_of(ALIS_PEOPLE, STRANGER) is None


@pytest.mark.parametrize("category", list(TraitCategory))
def test_a_person_writes_any_category_about_themselves(
    category: TraitCategory,
) -> None:
    assert category_allowed(category, Perspective.SELF)


@pytest.mark.parametrize(
    "category", [c for c in TraitCategory if c is not TraitCategory.SENSITIVE]
)
def test_the_partner_writes_every_category_but_the_sensitive_one(
    category: TraitCategory,
) -> None:
    assert category_allowed(category, Perspective.PARTNER)


def test_a_sensitive_topic_is_only_ever_the_persons_own() -> None:
    assert not category_allowed(TraitCategory.SENSITIVE, Perspective.PARTNER)


def test_only_the_author_edits_a_trait() -> None:
    assert may_edit(ALICE_ABOUT_HERSELF, ALICE)
    assert may_edit(BRUNO_ABOUT_ALICE, BRUNO)
    assert not may_edit(BRUNO_ABOUT_ALICE, ALICE)
    assert not may_edit(ALICE_ABOUT_HERSELF, BRUNO)


def test_a_deleted_trait_is_edited_by_nobody() -> None:
    deleted = replace(ALICE_ABOUT_HERSELF, deleted_at=T0)

    assert not may_edit(deleted, ALICE)


def test_the_represented_person_switches_what_their_partner_wrote_of_them() -> None:
    assert may_switch(BRUNO_ABOUT_ALICE, ALICE)


def test_the_author_never_switches_their_own_trait() -> None:
    assert not may_switch(BRUNO_ABOUT_ALICE, BRUNO)
    assert not may_switch(ALICE_ABOUT_HERSELF, ALICE)


def test_a_deleted_trait_is_switched_by_nobody() -> None:
    deleted = replace(BRUNO_ABOUT_ALICE, deleted_at=T0)

    assert not may_switch(deleted, ALICE)


def test_both_people_see_a_trait_of_the_couple() -> None:
    assert visible_to(ALICE_ABOUT_HERSELF, BRUNO)
    assert visible_to(BRUNO_ABOUT_ALICE, ALICE)


def test_a_switched_off_trait_is_still_seen() -> None:
    switched_off = replace(BRUNO_ABOUT_ALICE, is_active=False)

    assert visible_to(switched_off, BRUNO)
    assert visible_to(switched_off, ALICE)


def test_only_its_author_sees_a_sensitive_topic() -> None:
    sensitive = trait(category=TraitCategory.SENSITIVE)

    assert visible_to(sensitive, ALICE)
    assert not visible_to(sensitive, BRUNO)


def test_nobody_sees_a_deleted_trait() -> None:
    deleted = replace(ALICE_ABOUT_HERSELF, deleted_at=T0)

    assert not visible_to(deleted, ALICE)


def test_a_person_may_write_every_category_about_themselves() -> None:
    assert categories_for(Perspective.SELF) == tuple(TraitCategory)


def test_a_partner_may_write_every_category_but_the_sensitive_one() -> None:
    assert categories_for(Perspective.PARTNER) == tuple(
        c for c in TraitCategory if c is not TraitCategory.SENSITIVE
    )


def test_the_author_edits_what_they_wrote() -> None:
    assert trait_action(ALICE_ABOUT_HERSELF, ALICE) is TraitAction.EDIT
    assert trait_action(BRUNO_ABOUT_ALICE, BRUNO) is TraitAction.EDIT


def test_the_person_a_trait_is_about_switches_what_their_partner_wrote() -> None:
    assert trait_action(BRUNO_ABOUT_ALICE, ALICE) is TraitAction.SWITCH


def test_the_partner_only_reads_what_the_person_wrote_of_themselves() -> None:
    assert trait_action(ALICE_ABOUT_HERSELF, BRUNO) is TraitAction.READ


def test_a_deleted_trait_is_only_read() -> None:
    deleted = replace(BRUNO_ABOUT_ALICE, deleted_at=T0)

    assert trait_action(deleted, BRUNO) is TraitAction.READ
    assert trait_action(deleted, ALICE) is TraitAction.READ


def written_by(author: UserId, count: int) -> list[PersonaTrait]:
    return [replace(trait(author=author), id=TraitId(uuid4())) for _ in range(count)]


def test_an_author_has_room_up_to_the_cap_and_not_for_the_next_one() -> None:
    assert TRAIT_MAX_COUNT == 50
    assert has_room_for_trait([], ALICE)
    assert has_room_for_trait(written_by(ALICE, TRAIT_MAX_COUNT - 1), ALICE)
    assert not has_room_for_trait(written_by(ALICE, TRAIT_MAX_COUNT), ALICE)
    assert not has_room_for_trait(written_by(ALICE, TRAIT_MAX_COUNT + 5), ALICE)


def test_a_deleted_trait_does_not_count_for_the_cap() -> None:
    full = written_by(ALICE, TRAIT_MAX_COUNT)
    one_deleted = [replace(full[0], deleted_at=T0), *full[1:]]

    assert has_room_for_trait(one_deleted, ALICE)


def test_what_the_partner_wrote_does_not_count_for_the_authors_cap() -> None:
    theirs = written_by(BRUNO, TRAIT_MAX_COUNT)

    assert has_room_for_trait([*theirs, *written_by(ALICE, 3)], ALICE)
    assert not has_room_for_trait(theirs, BRUNO)


def test_a_trait_switched_off_still_counts_for_the_cap() -> None:
    # Else the person it is about could switch them back on and leave the Ficha with
    # more than the cap of one author's.
    switched_off = [
        replace(t, is_active=False) for t in written_by(BRUNO, TRAIT_MAX_COUNT)
    ]

    assert not has_room_for_trait(switched_off, BRUNO)
