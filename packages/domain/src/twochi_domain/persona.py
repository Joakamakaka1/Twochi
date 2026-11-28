"""The Ficha (GLOSSARY.md, «Ficha»): the traits each person writes about a pet, and who
sees, edits and switches off each one."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from twochi_domain.ids import PetId, TraitId, UserId


class TraitCategory(StrEnum):
    """The fixed categories of a trait, in the order the Ficha shows them."""

    LIKES = "likes"
    DISLIKES = "dislikes"
    QUIRKS = "quirks"
    SAYINGS = "sayings"
    ROUTINES = "routines"
    INSIDE_JOKES = "inside_jokes"
    REACTIONS = "reactions"
    SENSITIVE = "sensitive"


class Perspective(StrEnum):
    """Who says a trait of the person a pet represents: that person or their partner."""

    SELF = "self"
    PARTNER = "partner"


class TraitAction(StrEnum):
    """What a person may do with a trait they see: edit it (and delete it), switch it
    off or on, or only read it."""

    EDIT = "edit"
    SWITCH = "switch"
    READ = "read"


# One sentence: room for «cuando tiene hambre dice que se muere», not for a paragraph.
TRAIT_MAX_LENGTH = 200


@dataclass(frozen=True, slots=True)
class PetPeople:
    """Who a pet represents and who cares for it."""

    represents_user_id: UserId
    caretaker_user_id: UserId


@dataclass(frozen=True, slots=True)
class PersonaTrait:
    """A one-sentence trait of the person a pet represents (`represents_user_id`)."""

    id: TraitId
    pet_id: PetId
    represents_user_id: UserId
    author_user_id: UserId
    perspective: Perspective
    category: TraitCategory
    content: str
    is_active: bool
    created_at: datetime
    deleted_at: datetime | None = None


def perspective_of(people: PetPeople, author: UserId) -> Perspective | None:
    """The perspective of what `author` writes about the pet; None if not theirs."""
    if author == people.represents_user_id:
        return Perspective.SELF
    if author == people.caretaker_user_id:
        return Perspective.PARTNER
    return None


def category_allowed(category: TraitCategory, perspective: Perspective) -> bool:
    """Whether a trait of this perspective may have this category.

    A sensitive topic is only ever the person's own: one their partner wrote would be
    hidden from them, and they could neither read nor switch it off.
    """
    return category is not TraitCategory.SENSITIVE or perspective is Perspective.SELF


def categories_for(perspective: Perspective) -> tuple[TraitCategory, ...]:
    """The categories a trait of this perspective may have, in the Ficha's order."""
    return tuple(c for c in TraitCategory if category_allowed(c, perspective))


def may_edit(trait: PersonaTrait, user: UserId) -> bool:
    """Whether `user` may change the content of the trait or delete it."""
    return trait.deleted_at is None and trait.author_user_id == user


def may_switch(trait: PersonaTrait, user: UserId) -> bool:
    """Whether `user` may switch the trait off or back on: only the person it is
    about, and only what their partner wrote of them."""
    return (
        trait.deleted_at is None
        and trait.perspective is Perspective.PARTNER
        and trait.represents_user_id == user
    )


def visible_to(trait: PersonaTrait, viewer: UserId) -> bool:
    """Whether `viewer` sees the trait in the Ficha: a switched-off trait still shows,
    a sensitive topic only to its author, a deleted trait to nobody."""
    if trait.deleted_at is not None:
        return False
    return (
        trait.category is not TraitCategory.SENSITIVE or trait.author_user_id == viewer
    )


def trait_action(trait: PersonaTrait, viewer: UserId) -> TraitAction:
    """What `viewer` may do with a trait they see."""
    if may_edit(trait, viewer):
        return TraitAction.EDIT
    if may_switch(trait, viewer):
        return TraitAction.SWITCH
    return TraitAction.READ
