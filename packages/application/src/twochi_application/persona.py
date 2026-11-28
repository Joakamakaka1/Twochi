"""The Ficha: what each person writes about the pet that represents them and about the
one they care for (GLOSSARY.md, «Ficha», «Rasgo» and «Perspectiva»)."""

from collections.abc import Sequence
from dataclasses import dataclass

from twochi_application.actors import UserActor
from twochi_application.ports import Clock, Database
from twochi_domain.errors import TwochiError
from twochi_domain.ids import PetId, TraitId
from twochi_domain.persona import PersonaTrait, TraitCategory


@dataclass(frozen=True, slots=True)
class PersonaSide:
    """The traits about one person, as the actor sees them, in the order written.

    `pet_id` is the pet that represents that person: None until it is born.
    """

    pet_id: PetId | None
    traits: Sequence[PersonaTrait]


@dataclass(frozen=True, slots=True)
class PersonaView:
    """The Ficha's two tabs: «Cómo soy yo», about the actor, on the pet that represents
    them; «Cómo te veo», about their partner, on the pet the actor cares for."""

    about_me: PersonaSide
    about_partner: PersonaSide


@dataclass(frozen=True, slots=True)
class AddPersonaTrait:
    """A person writes a trait on a pet of the couple; the key makes a retry add it
    once. The perspective is not chosen: it is the one the actor has on that pet."""

    actor: UserActor
    pet_id: PetId
    category: TraitCategory
    content: str
    idempotency_key: str


@dataclass(frozen=True, slots=True)
class ChangePersonaTrait:
    """Edit a trait's content (its author) or switch it (the person it is about)."""

    actor: UserActor
    trait_id: TraitId
    content: str | None = None
    is_active: bool | None = None


@dataclass(frozen=True, slots=True)
class DeletePersonaTrait:
    """The author deletes a trait."""

    actor: UserActor
    trait_id: TraitId


class TraitNotFoundError(TwochiError):
    """The trait does not exist for the actor: unknown, deleted, another couple's or a
    sensitive topic of their partner's."""


class TraitChangeRefusedError(TwochiError):
    """The actor sees the trait but may not make this change to it."""


class CategoryNotAllowedError(TwochiError):
    """The category does not go with the actor's perspective: a sensitive topic is
    only ever the person's own."""


async def get_persona(actor: UserActor, *, db: Database) -> PersonaView:
    """Read the Ficha as the actor sees it."""
    raise NotImplementedError


async def add_persona_trait(
    cmd: AddPersonaTrait, *, db: Database, clock: Clock
) -> PersonaTrait:
    """Add a trait once per key, with the perspective the actor has on the pet."""
    raise NotImplementedError


async def change_persona_trait(
    cmd: ChangePersonaTrait, *, db: Database
) -> PersonaTrait:
    """Edit or switch a trait, if the actor may."""
    raise NotImplementedError


async def delete_persona_trait(
    cmd: DeletePersonaTrait, *, db: Database, clock: Clock
) -> None:
    """Delete a trait, if the actor wrote it; deleting it again changes nothing."""
    raise NotImplementedError
