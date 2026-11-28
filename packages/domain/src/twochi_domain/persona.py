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


# One sentence: room for «cuando tiene hambre dice que se muere», not for a paragraph.
TRAIT_MAX_LENGTH = 200


@dataclass(frozen=True, slots=True)
class PetPeople:
    """Who a pet represents and who cares for it."""

    represents_user_id: UserId
    caretaker_user_id: UserId


@dataclass(frozen=True, slots=True)
class PersonaTrait:
    """A one-sentence trait of the person a pet represents (`subject_user_id`)."""

    id: TraitId
    pet_id: PetId
    subject_user_id: UserId
    author_user_id: UserId
    perspective: Perspective
    category: TraitCategory
    content: str
    is_active: bool
    created_at: datetime
    deleted_at: datetime | None = None


def perspective_of(people: PetPeople, author: UserId) -> Perspective | None:
    """The perspective of what `author` writes about the pet; None if not theirs."""
    raise NotImplementedError


def category_allowed(category: TraitCategory, perspective: Perspective) -> bool:
    """Whether a trait of this perspective may have this category."""
    raise NotImplementedError


def may_edit(trait: PersonaTrait, user: UserId) -> bool:
    """Whether `user` may change the content of the trait or delete it."""
    raise NotImplementedError


def may_switch(trait: PersonaTrait, user: UserId) -> bool:
    """Whether `user` may switch the trait off or back on."""
    raise NotImplementedError


def visible_to(trait: PersonaTrait, viewer: UserId) -> bool:
    """Whether `viewer` sees the trait in the Ficha."""
    raise NotImplementedError
