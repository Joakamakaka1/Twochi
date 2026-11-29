"""The Ficha (GLOSSARY.md, «Ficha»): the traits each person writes about a pet, and who
sees, edits and switches off each one; and each person's own style samples."""

import hashlib
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from twochi_domain.catalog import CATALOG, ActivityKey, Affinity, FoodKey, ItemKey
from twochi_domain.ids import PetId, StyleSampleId, TraitId, UserId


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
# How many traits one author keeps on one pet. The Ficha is rendered into every turn's
# prompt and into each persona version, so it needs a ceiling: with two authors a pet
# has at most 100 traits, some 20,000 characters, and the style samples add 6,000.
# 50 is far above what a person writes in a sitting (the voice asks for 5).
TRAIT_MAX_COUNT = 50

# A real, short message: longer than a trait, still one chat bubble.
STYLE_SAMPLE_MAX_LENGTH = 300
# The spec recommends 10 to 20 samples; the cap is the top of that range, so the Ficha
# never has to say there are too many, and the rendered Ficha stays bounded.
STYLE_SAMPLE_MAX_COUNT = 20

# What the Ficha asks for before the voice sounds like its person (decided 2026-11-29):
# traits of one's own that are not sensitive topics, and style samples.
OWN_TRAITS_RECOMMENDED = 5
STYLE_SAMPLES_RECOMMENDED = 10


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


@dataclass(frozen=True, slots=True)
class StyleSample:
    """A real message of the person a pet represents, who is always its author and its
    only reader (GLOSSARY.md, «Muestra de estilo»)."""

    id: StyleSampleId
    pet_id: PetId
    author_user_id: UserId
    content: str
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


def has_room_for_trait(traits: Sequence[PersonaTrait], author: UserId) -> bool:
    """Whether `author` may add another trait on the pet whose traits these are.

    Only what the author wrote and has not deleted counts. A trait the person it is
    about switched off still counts: they could switch it back on, and the Ficha would
    hold more than the cap; the author sees it and may delete it to make room.
    """
    written = sum(
        1 for t in traits if t.author_user_id == author and t.deleted_at is None
    )
    return written < TRAIT_MAX_COUNT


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


# The Ficha rendered for the pet's voice. The text is for the model, not the interface,
# so its Spanish lives here and not in the front: the categories and the catalogue's
# items by the names a person would say.
_CATEGORY_TITLES: Mapping[TraitCategory, str] = {
    TraitCategory.LIKES: "Gustos",
    TraitCategory.DISLIKES: "Disgustos",
    TraitCategory.QUIRKS: "Manías",
    TraitCategory.SAYINGS: "Expresiones típicas",
    TraitCategory.ROUTINES: "Rutinas",
    TraitCategory.INSIDE_JOKES: "Bromas internas",
    TraitCategory.REACTIONS: "Reacciones",
}

_PERSPECTIVE_TITLES: Mapping[Perspective, str] = {
    Perspective.SELF: "Cómo se ve a sí misma",
    Perspective.PARTNER: "Cómo la ve su pareja",
}

_ITEM_NAMES: Mapping[ItemKey, str] = {
    FoodKey.TORTILLA: "tortilla",
    FoodKey.PAELLA: "paella",
    FoodKey.PIZZA: "pizza",
    FoodKey.BURGER: "hamburguesa",
    FoodKey.SUSHI: "sushi",
    FoodKey.PASTA: "pasta",
    FoodKey.TACOS: "tacos",
    FoodKey.SALAD: "ensalada",
    FoodKey.BROCCOLI: "brócoli",
    FoodKey.STRAWBERRIES: "fresas",
    FoodKey.ICE_CREAM: "helado",
    FoodKey.CHOCOLATE: "chocolate",
    ActivityKey.BALL: "pelota",
    ActivityKey.VIDEO_GAMES: "videojuegos",
    ActivityKey.DANCE: "bailar",
    ActivityKey.READING: "leer",
    ActivityKey.DRAWING: "dibujar",
    ActivityKey.PUZZLE: "puzle",
}

_AFFINITY_LINES: tuple[tuple[Affinity, str], ...] = (
    (Affinity.LOVES, "Le encanta"),
    (Affinity.LIKES, "Le gusta"),
    (Affinity.DISLIKES, "No le gusta"),
    (Affinity.HATES, "Odia"),
)

# Sensitive topics enter the Ficha only as what the pet avoids, never as facts it may
# tell: one person's pet talks to the other (spec TWO-60, TWO-62's security review).
_AVOID_RULE = (
    "No los menciones, no los cites ni los parafrasees. Si salen, cambia de tema "
    "con humor suave."
)


@dataclass(frozen=True, slots=True)
class RenderedPersona:
    """The Ficha as the voice reads it, its hash as its version, and the topics the pet
    avoids, for the code to check its answers against."""

    text: str
    content_hash: str
    avoided: tuple[str, ...]


def render_persona(
    traits: Sequence[PersonaTrait],
    tastes: Mapping[ItemKey, Affinity],
    samples: Sequence[StyleSample] = (),
) -> RenderedPersona:
    """Render the Ficha the same way byte for byte for the same content.

    `self` comes before `partner`, then the categories in the Ficha's order, then the
    order written. Switched-off and deleted traits stay out, and so do neutral tastes.
    The style samples go in their own section, in the order pasted, one per line: they
    are the person's words, never rules (how the prompt marks them is TWO-65's).
    """
    kept = sorted(
        (t for t in traits if t.is_active and t.deleted_at is None),
        key=lambda t: (t.created_at, str(t.id)),
    )
    sections: list[str] = []
    for perspective, title in _PERSPECTIVE_TITLES.items():
        lines = [
            line
            for category, heading in _CATEGORY_TITLES.items()
            for line in _category_lines(kept, perspective, category, heading)
        ]
        if lines:
            sections.append("\n".join([f"## {title}", *lines]))
    taste_lines = [
        f"- {label}: {', '.join(names)}"
        for affinity, label in _AFFINITY_LINES
        if (names := [_ITEM_NAMES[i] for i in CATALOG if tastes.get(i) is affinity])
    ]
    if taste_lines:
        sections.append("\n".join(["## Gustos del catálogo", *taste_lines]))
    written = sorted(
        (s for s in samples if s.deleted_at is None),
        key=lambda s: (s.created_at, str(s.id)),
    )
    if written:
        lines = [f"- {s.content}" for s in written]
        sections.append("\n".join(["## Cómo escribe", *lines]))
    avoided = tuple(t.content for t in kept if t.category is TraitCategory.SENSITIVE)
    if avoided:
        topics = [f"- {topic}" for topic in avoided]
        sections.append("\n".join(["## Temas que evita", _AVOID_RULE, *topics]))
    body = "\n\n".join(sections) if sections else "Aún no hay rasgos ni gustos."
    text = f"# Ficha\n\n{body}\n"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return RenderedPersona(text=text, content_hash=digest, avoided=avoided)


def _category_lines(
    traits: Sequence[PersonaTrait],
    perspective: Perspective,
    category: TraitCategory,
    heading: str,
) -> list[str]:
    contents = [
        f"- {t.content}"
        for t in traits
        if t.perspective is perspective and t.category is category
    ]
    return [f"### {heading}", *contents] if contents else []


def leaks_avoided_topic(
    text: str, avoided: Sequence[str], *, heard: Sequence[str] = ()
) -> bool:
    """Whether `text` repeats, as whole words, a topic the pet avoids that the speaker
    did not say themselves in `heard`: repeating what they said tells them nothing,
    and refusing it would tell them it is a topic. Case, accents, punctuation and
    invisible characters do not count. A paraphrase is for the evals."""
    said = _plain(text)
    already = [_plain(line) for line in heard]
    return any(
        topic and topic in said and not any(topic in line for line in already)
        for topic in map(_plain, avoided)
    )


def _plain(text: str) -> str:
    # Words only, padded with spaces, so `in` matches whole words: accents, case,
    # punctuation and format characters (such as U+200B) off.
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    kept = (
        c if c.isalnum() else " "
        for c in decomposed
        if not unicodedata.combining(c) and unicodedata.category(c) != "Cf"
    )
    words = "".join(kept).split()
    return f" {' '.join(words)} " if words else ""
