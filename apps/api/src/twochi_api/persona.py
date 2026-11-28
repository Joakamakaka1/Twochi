"""The Ficha at the HTTP edge: the request and response schemas and their mapping."""

from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, Field, StrictBool, StringConstraints, model_validator

from twochi_application.actors import UserActor
from twochi_application.persona import (
    AddPersonaTrait,
    ChangePersonaTrait,
    PersonaSide,
    PersonaView,
)
from twochi_domain.ids import PetId, TraitId
from twochi_domain.persona import (
    TRAIT_MAX_LENGTH,
    PersonaTrait,
    Perspective,
    TraitCategory,
)

# One sentence: trimmed, on one line and without control characters, which Postgres
# would refuse (NUL) or the Ficha could not show.
type TraitContent = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=TRAIT_MAX_LENGTH,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]


class TraitIn(BaseModel):
    """A trait to add; the front reuses its key when it retries that same «añadir».

    No perspective: it is the one the caller has on the pet of the route.
    """

    category: TraitCategory
    content: TraitContent
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class TraitChangeIn(BaseModel):
    """Exactly one change: the content (its author) or `is_active` (the person the
    trait is about, on what their partner wrote)."""

    content: TraitContent | None = None
    is_active: StrictBool | None = None

    @model_validator(mode="after")
    def _one_change(self) -> Self:
        if (self.content is None) == (self.is_active is None):
            raise ValueError("send either content or is_active")
        return self


class TraitOut(BaseModel):
    """A trait as the caller sees it. Who wrote it follows from its perspective and
    the tab it is in: «cómo soy yo» `self` is the caller's, and so on."""

    id: UUID
    category: TraitCategory
    perspective: Perspective
    content: str
    is_active: bool
    created_at: datetime


class PersonaSideOut(BaseModel):
    """The traits about one person, in the order written; `pet_id` is null and the
    list empty until the pet that represents them is born."""

    pet_id: UUID | None
    traits: list[TraitOut]


class PersonaOut(BaseModel):
    """The Ficha's two tabs: «Cómo soy yo» (`about_me`) and «Cómo te veo»
    (`about_partner`). A partner's sensitive topics never come in it."""

    about_me: PersonaSideOut
    about_partner: PersonaSideOut


def trait_out(trait: PersonaTrait) -> TraitOut:
    """Map a trait to the response."""
    return TraitOut(
        id=trait.id,
        category=trait.category,
        perspective=trait.perspective,
        content=trait.content,
        is_active=trait.is_active,
        created_at=trait.created_at,
    )


def _side_out(side: PersonaSide) -> PersonaSideOut:
    return PersonaSideOut(
        pet_id=side.pet_id, traits=[trait_out(trait) for trait in side.traits]
    )


def persona_out(view: PersonaView) -> PersonaOut:
    """Map the use case's result to the response."""
    return PersonaOut(
        about_me=_side_out(view.about_me), about_partner=_side_out(view.about_partner)
    )


def add_command(actor: UserActor, pet_id: UUID, body: TraitIn) -> AddPersonaTrait:
    """Map the request to the use case's command."""
    return AddPersonaTrait(
        actor=actor,
        pet_id=PetId(pet_id),
        category=body.category,
        content=body.content,
        idempotency_key=body.idempotency_key,
    )


def change_command(
    actor: UserActor, trait_id: UUID, body: TraitChangeIn
) -> ChangePersonaTrait:
    """Map the request to the use case's command."""
    return ChangePersonaTrait(
        actor=actor,
        trait_id=TraitId(trait_id),
        content=body.content,
        is_active=body.is_active,
    )
