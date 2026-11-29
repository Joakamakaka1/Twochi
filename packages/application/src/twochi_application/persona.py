"""The Ficha: what each person writes about the pet that represents them and about the
one they care for, and the style samples they paste of their own (GLOSSARY.md, «Ficha»,
«Rasgo», «Perspectiva» and «Muestra de estilo»)."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from twochi_application.actors import UserActor
from twochi_application.care import IdempotencyKeyReusedError, PetNotFoundError
from twochi_application.ports import (
    Clock,
    Database,
    NewPersonaTrait,
    NewStyleSample,
)
from twochi_domain.errors import TwochiError
from twochi_domain.ids import PetId, StyleSampleId, TraitId
from twochi_domain.persona import (
    STYLE_SAMPLE_MAX_COUNT,
    PersonaTrait,
    Perspective,
    PetPeople,
    StyleSample,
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


@dataclass(frozen=True, slots=True)
class SeenTrait:
    """A trait and what the actor may do with it, as the engine decides."""

    trait: PersonaTrait
    action: TraitAction


@dataclass(frozen=True, slots=True)
class PersonaSide:
    """The traits about one person, as the actor sees them, in the order written.

    `pet_id` is the pet that represents that person: None until it is born.
    `add_categories` are the categories the actor may write on it, or None while there
    is no pet to write on.
    """

    pet_id: PetId | None
    traits: Sequence[SeenTrait]
    add_categories: tuple[TraitCategory, ...] | None


@dataclass(frozen=True, slots=True)
class PersonaView:
    """The Ficha's two tabs: «Cómo soy yo», about the actor, on the pet that represents
    them; «Cómo te veo», about their partner, on the pet the actor cares for.
    `style_samples` are the actor's own, on the pet that represents them, in the order
    pasted: nobody else ever sees them."""

    about_me: PersonaSide
    about_partner: PersonaSide
    style_samples: Sequence[StyleSample]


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


class TraitsFullError(TwochiError):
    """The author already has as many traits on the pet as fit (TRAIT_MAX_COUNT)."""


class CategoryNotAllowedError(TwochiError):
    """The category does not go with the actor's perspective: a sensitive topic is
    only ever the person's own."""


async def get_persona(actor: UserActor, *, db: Database) -> PersonaView:
    """Read the Ficha as the actor sees it: both perspectives on each pet, switched-off
    traits included, never a partner's sensitive topic."""
    async with db.transaction(actor) as tx:
        mine = await tx.pets.representing(actor.user_id)
        cared = await tx.pets.cared_by(actor.user_id)
        partners = None if cared is None else cared.id
        about_me = await tx.traits.about(mine) if mine is not None else ()
        about_partner = await tx.traits.about(partners) if partners is not None else ()
        samples = await tx.style_samples.of(mine) if mine is not None else ()
    return PersonaView(
        about_me=_side(mine, about_me, Perspective.SELF, actor),
        about_partner=_side(partners, about_partner, Perspective.PARTNER, actor),
        # RLS already hides anyone else's; the author check says it again.
        style_samples=tuple(s for s in samples if s.author_user_id == actor.user_id),
    )


def _side(
    pet_id: PetId | None,
    traits: Sequence[PersonaTrait],
    perspective: Perspective,
    actor: UserActor,
) -> PersonaSide:
    # RLS already hides a partner's sensitive topics; the domain's rule says it again.
    seen = tuple(
        _seen_by(trait, actor) for trait in traits if visible_to(trait, actor.user_id)
    )
    categories = None if pet_id is None else categories_for(perspective)
    return PersonaSide(pet_id=pet_id, traits=seen, add_categories=categories)


def _seen_by(trait: PersonaTrait, actor: UserActor) -> SeenTrait:
    return SeenTrait(trait=trait, action=trait_action(trait, actor.user_id))


async def add_persona_trait(
    cmd: AddPersonaTrait, *, db: Database, clock: Clock
) -> SeenTrait:
    """Add a trait once per key, with the perspective the actor has on the pet, and
    only while its author has room for another on it.

    The pet is locked first, so two adds never both take the last place and a retry
    waits for the add it repeats. A retry with the key returns the trait it added, even
    with no room left. The key is refused, as for care actions, when it already named
    another trait: another pet, category or content, or one since deleted.
    """
    author = cmd.actor.user_id
    async with db.transaction(cmd.actor) as tx:
        pet = await tx.pets.lock(cmd.pet_id)
        people = (
            None
            if pet is None
            else PetPeople(pet.represents_user_id, pet.caretaker_user_id)
        )
        perspective = None if people is None else perspective_of(people, author)
        if perspective is None:
            raise PetNotFoundError
        if not category_allowed(cmd.category, perspective):
            raise CategoryNotAllowedError
        stored = await tx.traits.by_key(author, cmd.idempotency_key)
        if stored is None:
            if not has_room_for_trait(await tx.traits.about(cmd.pet_id), author):
                raise TraitsFullError
            new = NewPersonaTrait(
                pet_id=cmd.pet_id,
                author_user_id=author,
                perspective=perspective,
                category=cmd.category,
                content=cmd.content,
            )
            added = await tx.traits.add(
                new, at=clock.now(), idempotency_key=cmd.idempotency_key
            )
            if added is not None:
                return _seen_by(added, cmd.actor)
            stored = await tx.traits.by_key(author, cmd.idempotency_key)
    if (
        stored is None
        or stored.deleted_at is not None
        or (stored.pet_id, stored.category, stored.content)
        != (cmd.pet_id, cmd.category, cmd.content)
    ):
        raise IdempotencyKeyReusedError
    return _seen_by(stored, cmd.actor)


async def change_persona_trait(cmd: ChangePersonaTrait, *, db: Database) -> SeenTrait:
    """Edit a trait's content, if the actor wrote it, or switch it, if it is about the
    actor and their partner wrote it. Each change writes only its own column."""
    user = cmd.actor.user_id
    async with db.transaction(cmd.actor) as tx:
        trait = _seen(await tx.traits.get(cmd.trait_id), cmd.actor)
        if cmd.content is not None:
            if not may_edit(trait, user):
                raise TraitChangeRefusedError
            if not await tx.traits.edit(trait.id, cmd.content):
                raise TraitNotFoundError
            trait = replace(trait, content=cmd.content)
        if cmd.is_active is not None:
            if not may_switch(trait, user):
                raise TraitChangeRefusedError
            if not await tx.traits.switch(trait.id, active=cmd.is_active):
                raise TraitNotFoundError
            trait = replace(trait, is_active=cmd.is_active)
    return _seen_by(trait, cmd.actor)


async def delete_persona_trait(
    cmd: DeletePersonaTrait, *, db: Database, clock: Clock
) -> None:
    """Delete a trait, if the actor wrote it; deleting it again changes nothing."""
    user = cmd.actor.user_id
    async with db.transaction(cmd.actor) as tx:
        trait = await tx.traits.get(cmd.trait_id)
        if (
            trait is not None
            and trait.deleted_at is not None
            and trait.author_user_id == user
        ):
            return
        trait = _seen(trait, cmd.actor)
        if not may_edit(trait, user):
            raise TraitChangeRefusedError
        if not await tx.traits.delete(trait.id, at=clock.now()):
            raise TraitNotFoundError


def _seen(trait: PersonaTrait | None, actor: UserActor) -> PersonaTrait:
    # Unknown, another couple's, deleted or a partner's sensitive topic: all the same.
    if trait is None or not visible_to(trait, actor.user_id):
        raise TraitNotFoundError
    return trait


@dataclass(frozen=True, slots=True)
class AddStyleSample:
    """A person pastes a message of their own on the pet that represents them; the key
    makes a retry add it once."""

    actor: UserActor
    pet_id: PetId
    content: str
    idempotency_key: str


@dataclass(frozen=True, slots=True)
class DeleteStyleSample:
    """The author deletes a style sample."""

    actor: UserActor
    sample_id: StyleSampleId


class StyleSampleNotFoundError(TwochiError):
    """The sample does not exist for the actor: unknown, or anyone else's."""


class StyleSamplesFullError(TwochiError):
    """The person already has as many samples as fit (STYLE_SAMPLE_MAX_COUNT)."""


async def add_style_sample(
    cmd: AddStyleSample, *, db: Database, clock: Clock
) -> StyleSample:
    """Add a style sample once per key, only on the pet that represents the actor and
    only while there is room.

    The pet is locked first, so two adds never both take the last place and a retry
    waits for the add it repeats. A retry with the key returns the sample it added,
    even with no room left; the key is refused when it already named another sample:
    another pet or content, or one since deleted.
    """
    author = cmd.actor.user_id
    async with db.transaction(cmd.actor) as tx:
        pet = await tx.pets.lock(cmd.pet_id)
        # The samples of a pet exist only for the person it represents.
        if pet is None or pet.represents_user_id != author:
            raise PetNotFoundError
        stored = await tx.style_samples.by_key(author, cmd.idempotency_key)
        if stored is not None:
            if stored.deleted_at is not None or (stored.pet_id, stored.content) != (
                cmd.pet_id,
                cmd.content,
            ):
                raise IdempotencyKeyReusedError
            return stored
        if len(await tx.style_samples.of(cmd.pet_id)) >= STYLE_SAMPLE_MAX_COUNT:
            raise StyleSamplesFullError
        new = NewStyleSample(
            pet_id=cmd.pet_id, author_user_id=author, content=cmd.content
        )
        added = await tx.style_samples.add(
            new, at=clock.now(), idempotency_key=cmd.idempotency_key
        )
    if added is None:
        # The key was taken meanwhile on another pet, past the lock of this one.
        raise IdempotencyKeyReusedError
    return added


async def delete_style_sample(
    cmd: DeleteStyleSample, *, db: Database, clock: Clock
) -> None:
    """Delete a style sample of the actor's; deleting it again changes nothing."""
    async with db.transaction(cmd.actor) as tx:
        sample = await tx.style_samples.get(cmd.sample_id)
        if sample is None or sample.author_user_id != cmd.actor.user_id:
            raise StyleSampleNotFoundError
        if sample.deleted_at is not None:
            return
        # Nothing changed only if another delete of the author's got there first, on a
        # double tap or a retry in flight: deleted all the same.
        await tx.style_samples.delete(sample.id, at=clock.now())
