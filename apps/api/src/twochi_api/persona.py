"""The Ficha at the HTTP edge: the request and response schemas and their mapping."""

from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, Field, StrictBool, StringConstraints, model_validator

from twochi_application.actors import UserActor
from twochi_application.persona import (
    AddPersonaTrait,
    AddStyleSample,
    ChangePersonaTrait,
    PersonaSide,
    PersonaView,
    SeenTrait,
)
from twochi_domain.ids import PetId, TraitId
from twochi_domain.persona import (
    OWN_TRAITS_RECOMMENDED,
    STYLE_SAMPLE_MAX_COUNT,
    STYLE_SAMPLE_MAX_LENGTH,
    STYLE_SAMPLES_RECOMMENDED,
    TRAIT_MAX_LENGTH,
    Perspective,
    StyleSample,
    TraitAction,
    TraitCategory,
)

# One sentence: trimmed, on one line and without characters that Postgres would refuse
# (NUL) or that would make it look empty, split or reversed in the Ficha: C0 and C1
# controls, DEL, zero-width marks (U+200B to U+200F), direction controls (U+202A to
# U+202E, U+2066 to U+2069) and the line and paragraph separators (U+2028, U+2029).
# The front cleans the same set before sending (cleanTraitText).
type TraitContent = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=TRAIT_MAX_LENGTH,
        pattern=r"^[^\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]+$",
    ),
]


# A real message: the same set as a trait, except the zero-width joiner (U+200D),
# which joins the parts of many emoji (decided 2026-11-29). It must hold something
# to read besides joiners and spaces: `allowed* visible allowed*`, since the
# pattern engine has no lookarounds. The front cleans the same set
# (cleanSampleText). No line breaks, so in the rendered Ficha a sample never
# leaves its line.
_SAMPLE_ALLOWED = (
    r"[^\x00-\x1f\x7f-\x9f\u200b\u200c\u200e\u200f\u2028-\u202e\u2066-\u2069]"
)
_SAMPLE_VISIBLE = r"[^\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069\s]"
type StyleSampleContent = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=STYLE_SAMPLE_MAX_LENGTH,
        pattern=f"^{_SAMPLE_ALLOWED}*{_SAMPLE_VISIBLE}{_SAMPLE_ALLOWED}*$",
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
    """A trait as the caller sees it, and what the engine lets them do with it: edit
    it (and delete it), switch it, or only read it."""

    id: UUID
    category: TraitCategory
    perspective: Perspective
    content: str
    is_active: bool
    created_at: datetime
    action: TraitAction


class StyleSampleIn(BaseModel):
    """A style sample to add; the front reuses its key when it retries that same
    «añadir». No author: it is the caller, on the pet that represents them."""

    content: StyleSampleContent
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class StyleSampleOut(BaseModel):
    """A style sample of the caller's own: nobody else ever sees it."""

    id: UUID
    content: str
    created_at: datetime


class PersonaSideOut(BaseModel):
    """The traits about one person, in the order written; `pet_id` is null and the
    list empty until the pet that represents them is born."""

    pet_id: UUID | None
    traits: list[TraitOut]
    # What the caller may write on this pet, in the Ficha's order; null while they may
    # write nothing, before the pet is born.
    add_categories: list[TraitCategory] | None


class PersonaOut(BaseModel):
    """The Ficha's two tabs: «Cómo soy yo» (`about_me`) and «Cómo te veo»
    (`about_partner`). A partner's sensitive topics never come in it."""

    about_me: PersonaSideOut
    about_partner: PersonaSideOut
    # How long a trait may be, counted in characters once trimmed.
    trait_max_length: int
    # The caller's own style samples, on the pet that represents them, in the order
    # pasted; empty before it is born. Nobody else's ever come.
    style_samples: list[StyleSampleOut]
    # How long a sample may be (characters once trimmed) and how many fit.
    style_sample_max_length: int
    style_sample_max_count: int
    # What the Ficha asks for before the voice sounds like its person: traits of
    # one's own that are not sensitive topics, and style samples.
    own_traits_recommended: int
    style_samples_recommended: int


def trait_out(seen: SeenTrait) -> TraitOut:
    """Map a trait, and what the caller may do with it, to the response."""
    trait = seen.trait
    return TraitOut(
        id=trait.id,
        category=trait.category,
        perspective=trait.perspective,
        content=trait.content,
        is_active=trait.is_active,
        created_at=trait.created_at,
        action=seen.action,
    )


def _side_out(side: PersonaSide) -> PersonaSideOut:
    categories = side.add_categories
    return PersonaSideOut(
        pet_id=side.pet_id,
        traits=[trait_out(seen) for seen in side.traits],
        add_categories=None if categories is None else list(categories),
    )


def persona_out(view: PersonaView) -> PersonaOut:
    """Map the use case's result to the response."""
    return PersonaOut(
        about_me=_side_out(view.about_me),
        about_partner=_side_out(view.about_partner),
        trait_max_length=TRAIT_MAX_LENGTH,
        style_samples=[sample_out(sample) for sample in view.style_samples],
        style_sample_max_length=STYLE_SAMPLE_MAX_LENGTH,
        style_sample_max_count=STYLE_SAMPLE_MAX_COUNT,
        own_traits_recommended=OWN_TRAITS_RECOMMENDED,
        style_samples_recommended=STYLE_SAMPLES_RECOMMENDED,
    )


def sample_out(sample: StyleSample) -> StyleSampleOut:
    """Map a style sample to the response."""
    return StyleSampleOut(
        id=sample.id, content=sample.content, created_at=sample.created_at
    )


def sample_command(
    actor: UserActor, pet_id: UUID, body: StyleSampleIn
) -> AddStyleSample:
    """Map the request to the use case's command."""
    return AddStyleSample(
        actor=actor,
        pet_id=PetId(pet_id),
        content=body.content,
        idempotency_key=body.idempotency_key,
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
