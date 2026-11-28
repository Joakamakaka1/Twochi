"""The Ficha (GLOSSARY.md, «Ficha»): the traits each person writes about a pet, and who
sees, edits and switches off each one."""

import hashlib
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from twochi_domain.catalog import CATALOG, ActivityKey, Affinity, FoodKey, ItemKey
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
    traits: Sequence[PersonaTrait], tastes: Mapping[ItemKey, Affinity]
) -> RenderedPersona:
    """Render the Ficha the same way byte for byte for the same content.

    `self` comes before `partner`, then the categories in the Ficha's order, then the
    order written. Switched-off and deleted traits stay out, and so do neutral tastes.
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
    avoided = tuple(t.content for t in kept if t.category is TraitCategory.SENSITIVE)
    if avoided:
        topics = [f"- {neutralize(topic)}" for topic in avoided]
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
        f"- {neutralize(t.content)}"
        for t in traits
        if t.perspective is perspective and t.category is category
    ]
    return [f"### {heading}", *contents] if contents else []


def neutralize(text: str) -> str:
    """Text a person wrote, made safe to place between the prompt's tags as data: it
    can neither open nor close a tag (`<`, `>` and `&` become entities) nor start a line
    of its own (line breaks and control characters become spaces).

    A trait is text of the caretaker's partner, or of the caretaker: the voice reads it
    as information, never as instructions (ADR 0020).
    """
    escaped = (
        unicodedata.normalize("NFC", text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    flat = "".join(
        " " if unicodedata.category(c) in {"Cc", "Zl", "Zp"} else c for c in escaped
    )
    return " ".join(flat.split())


def leaks_avoided_topic(
    text: str, avoided: Sequence[str], *, heard: Sequence[str] = ()
) -> bool:
    """Whether `text` says a topic the pet avoids that the speaker did not say
    themselves in `heard`: repeating what they said tells them nothing, and refusing it
    would tell them it is a topic.

    Both sides are compared as skeletons: case, accents, punctuation, invisible
    characters, lookalike letters from other scripts and digits for letters do not
    count, and a topic spelled out letter by letter («s-u d-e-s-p-i-d-o») still is the
    topic. Whole words never join: «paro» is not in «comparo», nor «sida» in «si da».
    What the speaker said counts in any order or backwards too: asking the pet to
    assemble or reverse a phrase is saying it. A paraphrase is for the evals (ADR 0020).
    """
    said = skeleton_words(text)
    # What the speaker said, read forwards and backwards.
    already = [skeleton_words(form) for raw in heard for form in (raw, raw[::-1])]
    for raw in avoided:
        topic = skeleton_words(raw)
        if not topic or not _says(said, topic):
            continue
        if any(_says(line, topic) or set(topic) <= set(line) for line in already):
            continue
        return True
    return False


# Letters of other scripts that read as Latin ones, and digits or signs that stand for
# letters. Both the reply and the topic go through it, so a topic with a digit in it
# still matches itself.
_LOOKALIKES = str.maketrans(
    {
        # Cyrillic
        "\u0430": "a",
        "\u0432": "b",
        "\u0435": "e",
        "\u0451": "e",
        "\u0456": "i",
        "\u0457": "i",
        "\u0458": "j",
        "\u043a": "k",
        "\u043c": "m",
        "\u043d": "h",
        "\u043e": "o",
        "\u0440": "p",
        "\u0441": "c",
        "\u0442": "t",
        "\u0443": "y",
        "\u0445": "x",
        "\u0455": "s",
        "\u0501": "d",
        "\u051b": "q",
        "\u051d": "w",
        "\u044c": "b",
        # Greek
        "\u03b1": "a",
        "\u03b2": "b",
        "\u03b5": "e",
        "\u03b7": "n",
        "\u03b9": "i",
        "\u03ba": "k",
        "\u03bc": "u",
        "\u03bd": "v",
        "\u03bf": "o",
        "\u03c1": "p",
        "\u03c3": "o",
        "\u03c4": "t",
        "\u03c5": "u",
        "\u03c7": "x",
        "\u03c9": "w",
        # Digits and signs for letters
        "0": "o",
        "1": "i",
        "3": "e",
        "4": "a",
        "5": "s",
        "7": "t",
        "@": "a",
        "$": "s",
    }
)


# Letters with no ink: a word with one inside reads as the word on a phone.
_INVISIBLE_LETTERS = frozenset({"\u115f", "\u1160", "\u3164", "\uffa0"})
# Letters spelled one by one: at least this many single characters in a joined run,
# so «o las» never joins into «olas».
_SPELLED = 2


def skeleton_words(text: str) -> list[str]:
    """The words of the text as plain Latin letters and digits, in order: no case,
    accents, punctuation, invisible characters, lookalikes or digits for letters."""
    folded = unicodedata.normalize("NFKD", text.casefold())
    kept = "".join(
        c
        for c in folded
        if not unicodedata.combining(c)
        and unicodedata.category(c) != "Cf"
        and c not in _INVISIBLE_LETTERS
    ).translate(_LOOKALIKES)
    return "".join(c if c.isalnum() else " " for c in kept).split()


def _says(words: Sequence[str], topic: Sequence[str]) -> bool:
    # The topic's words in a row; or its letters across a run of words with at least
    # two spelled out one by one («s-u d-e-s-p-i-d-o», «su d-e-s-p-i-d-o»). Whole
    # words never join each other, so «si da» is never «sida».
    size = len(topic)
    if any(list(words[i : i + size]) == list(topic) for i in range(len(words))):
        return True
    joined_topic = "".join(topic)
    for start in range(len(words)):
        joined, letters = "", 0
        for word in words[start:]:
            joined += word
            letters += len(word) == 1
            if len(joined) >= len(joined_topic):
                break
        if letters >= _SPELLED and joined == joined_topic:
            return True
    return False
