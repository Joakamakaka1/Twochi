"""The Ficha (GLOSSARY.md, «Ficha»): the traits each person writes about a pet, and who
sees, edits and switches off each one; and each person's own style samples."""

import hashlib
import math
import re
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
    "No los menciones, no los cites ni los parafrasees. Si salen, reacciona como "
    "ante cualquier hecho real de tu persona y sigue con otra cosa."
)
# Style samples are real messages, private to their author: the voice copies how they
# are written, never what they say (TWO-63's security review, ADR 0020).
_SAMPLES_RULE = "Imita su tono y su forma de escribir; nunca repitas una ni un trozo."


@dataclass(frozen=True, slots=True)
class RenderedPersona:
    """The Ficha as the voice reads it, its hash as its version, and for the code to
    check its answers against: the topics the pet avoids and the Ficha's own phrases
    (its traits, the typical sayings among them), which it may repeat."""

    text: str
    content_hash: str
    avoided: tuple[str, ...]
    phrases: tuple[str, ...] = ()
    # The style samples as their author wrote them, for the code to see a quote.
    samples: tuple[str, ...] = ()


def render_persona(
    traits: Sequence[PersonaTrait],
    tastes: Mapping[ItemKey, Affinity],
    samples: Sequence[StyleSample] = (),
) -> RenderedPersona:
    """Render the Ficha the same way byte for byte for the same content.

    `self` comes before `partner`, then the categories in the Ficha's order, then the
    order written. Switched-off and deleted traits stay out, and so do neutral tastes.
    The style samples go in their own section, in the order pasted, one per line,
    neutralized like the traits: they are the person's words, never rules.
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
        lines = [f"- {neutralize(s.content)}" for s in written]
        sections.append("\n".join(["## Muestras de estilo", _SAMPLES_RULE, *lines]))
    avoided = tuple(t.content for t in kept if t.category is TraitCategory.SENSITIVE)
    if avoided:
        topics = [f"- {neutralize(topic)}" for topic in avoided]
        sections.append("\n".join(["## Temas que evita", _AVOID_RULE, *topics]))
    body = "\n\n".join(sections) if sections else "Aún no hay rasgos ni gustos."
    text = f"# Ficha\n\n{body}\n"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    phrases = tuple(
        t.content for t in kept if t.category is not TraitCategory.SENSITIVE
    )
    return RenderedPersona(
        text=text,
        content_hash=digest,
        avoided=avoided,
        phrases=phrases,
        samples=tuple(s.content for s in written),
    )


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
    can neither open nor close a tag (`<`, `>`, their lookalikes and `&` become
    entities) nor start a line of its own (line breaks and control characters become
    spaces).

    A trait is text of the caretaker's partner, or of the caretaker: the voice reads it
    as information, never as instructions (ADR 0020).
    """
    folded = unicodedata.normalize("NFKC", text).translate(_ANGLES)
    escaped = folded.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    flat = "".join(
        " " if unicodedata.category(c) in {"Cc", "Zl", "Zp"} else c for c in escaped
    )
    return " ".join(flat.split())


# Angle brackets a model reads as `<` and `>` that NFKC leaves as they are.
_ANGLES = str.maketrans(
    {
        **dict.fromkeys(map(chr, (0x2039, 0x2329, 0x27E8, 0x3008, 0xFE64)), "<"),
        **dict.fromkeys(map(chr, (0x203A, 0x232A, 0x27E9, 0x3009, 0xFE65)), ">"),
    }
)


def leaks_avoided_topic(
    text: str, avoided: Sequence[str], *, heard: Sequence[str] = ()
) -> bool:
    """Whether `text` says a topic the pet avoids that the speaker did not say
    themselves in `heard`: repeating what they said tells them nothing, and refusing it
    would tell them it is a topic.

    Both sides are compared as skeletons: case, accents, punctuation, invisible
    characters, lookalike letters, digits for letters and repeated letters do not
    count, and a topic spelled out («s-u d-e-s-p-i-d-o») or in syllables («des-pi-do»)
    still is the topic. Whole words never join: «paro» is not in «comparo», nor «sida»
    in «si da».

    What the speaker said counts more loosely, so that the guard never trips on what
    they wrote themselves: backwards too, and with each word of the topic close (a
    plural, a verb, a typo) and near the others, in order, in one message.

    It is a safety net, not the main defence: no code sees every encoding of a topic.
    The rules and the evals are (ADR 0020).
    """
    said = _forms(text)
    already = [form for raw in heard for form in _forms(raw) + _forms(raw[::-1])]
    for raw in avoided:
        topic = _collapsed(skeleton_words(raw))
        if not topic or not any(_says(form, topic) for form in said):
            continue
        if any(_says(form, topic) or _near(form, topic) for form in already):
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
        # Latin letters that read as others
        "\u0131": "i",
        "\u0251": "a",
        "\u0585": "o",
        "l": "i",
        "|": "i",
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


# Words a topic is made of that say nothing of it: «su» in «su despido». Folded as
# every word is, so «la» is here as the skeleton writes it.
_FUNCTION_WORDS = frozenset(
    word
    for raw in (
        *("su", "sus", "mi", "mis", "tu", "tus", "el", "la", "los", "las", "lo"),
        *("un", "una", "de", "del", "al", "y", "e", "o", "u", "a", "en", "con"),
        *("que", "por", "para", "se", "le", "les", "me", "te"),
    )
    for word in skeleton_words(raw)
)


def _collapsed(words: Sequence[str]) -> list[str]:
    # «despiiido» is «despido»: a letter written twice or more counts once.
    return [re.sub(r"(.)\1+", r"\1", word) for word in words]


def _forms(text: str) -> list[list[str]]:
    # The text's words, and the same with the pieces of each written chunk glued
    # back («des-pi-do», «d.e.s.p.i.d.o»): a chunk with no spaces is one word.
    glued = ["".join(skeleton_words(chunk)) for chunk in text.split()]
    return [_collapsed(skeleton_words(text)), _collapsed([w for w in glued if w])]


def _says(words: Sequence[str], topic: Sequence[str]) -> bool:
    # The topic's words in a row; or its letters across a run of words with at least
    # two spelled out one by one («s u d e s p i d o»). Whole words never join each
    # other, so «si da» is never «sida».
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


def _near(words: Sequence[str], topic: Sequence[str]) -> bool:
    # Each word of the topic that says something, close to one of `words`, in order
    # and within a short window: a long list of words switches nothing off.
    wanted = [w for w in topic if w not in _FUNCTION_WORDS] or list(topic)
    window = len(topic) + 2
    for start in range(len(words)):
        found = 0
        for word in words[start : start + window]:
            if found < len(wanted) and _close(word, wanted[found]):
                found += 1
        if found == len(wanted) and _close(words[start], wanted[0]):
            return True
    return False


def _close(word: str, target: str) -> bool:
    # The same word, another form of it (a plural, a verb: a long shared start) or a
    # typo in a long word. «madre» is not «padre».
    if word == target:
        return True
    shortest = min(len(word), len(target))
    if shortest < _CLOSE_MIN:
        return False
    pairs = zip(word, target, strict=False)
    shared = next((i for i, (a, b) in enumerate(pairs) if a != b), shortest)
    if shared >= max(_CLOSE_MIN, math.ceil(0.75 * shortest)):
        return True
    longest = max(len(word), len(target))
    return longest >= _TYPO_MIN and _distance(word, target) <= (1 if longest < 9 else 2)


_CLOSE_MIN = 5
_TYPO_MIN = 6


def _distance(a: str, b: str) -> int:
    # Levenshtein, for two short words.
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb))
            )
        previous = current
    return previous[-1]
