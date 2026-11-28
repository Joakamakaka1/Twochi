"""The pet's turn in the chat (GLOSSARY.md, «Turno»): its emotion, the clip it plays,
what it says and what it proposes. The clips are the single list the front's type is
generated from, through the API's contract."""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from twochi_domain.catalog import ItemKey
from twochi_domain.persona import leaks_avoided_topic, skeleton_words


class Emotion(StrEnum):
    """How the pet feels as it answers."""

    HAPPY = "happy"
    SAD = "sad"
    ANGRY = "angry"
    SURPRISED = "surprised"
    CALM = "calm"
    SLEEPY = "sleepy"


class Animation(StrEnum):
    """The pet's clips, named as the rigged model names them. The front's type comes
    from this list, through the API's contract."""

    IDLE = "idle"
    HAPPY = "happy"
    SAD = "sad"
    EAT = "eat"
    SLEEP = "sleep"
    ANGRY = "angry"
    SURPRISED = "surprised"


# The clip each emotion plays when nothing asks for another.
EMOTION_CLIPS: Mapping[Emotion, Animation] = {
    Emotion.HAPPY: Animation.HAPPY,
    Emotion.SAD: Animation.SAD,
    Emotion.ANGRY: Animation.ANGRY,
    Emotion.SURPRISED: Animation.SURPRISED,
    Emotion.CALM: Animation.IDLE,
    Emotion.SLEEPY: Animation.SLEEP,
}


class ActionKind(StrEnum):
    """What the pet may ask for in its turn; each one is a care action it proposes."""

    ASK_FOOD = "ask_food"
    ASK_PLAY = "ask_play"
    ASK_SLEEP = "ask_sleep"
    ASK_WAKE = "ask_wake"
    ASK_BATH = "ask_bath"
    ASK_PET = "ask_pet"


@dataclass(frozen=True, slots=True)
class ProposedAction:
    """Something the pet asks for: a button the caretaker may tap (ADR 0016)."""

    kind: ActionKind
    item: ItemKey | None = None


@dataclass(frozen=True, slots=True)
class Turn:
    """One answer of the pet, in the contract's order."""

    emotion: Emotion
    animation: Animation
    text: str
    proposed_actions: tuple[ProposedAction, ...] = ()


# A message to the pet, counted in characters once trimmed.
MESSAGE_MAX_LENGTH = 1000
# The longest answer the chat keeps: a few lines on a phone (criterion 3). The
# messages' check allows 4000, so nothing the code lets through can fail the insert.
TURN_TEXT_MAX_LENGTH = 500
# Past either, a turn is flagged (criterion 6): about twice a normal one.
TURN_LATENCY_BUDGET_MS = 12_000
TURN_COST_BUDGET_USD = Decimal("0.02")


class TurnFault(StrEnum):
    """Why an answer of the voice cannot be kept (criteria 1 to 4): the schema already
    gives a complete object with an emotion and a clip that exist."""

    EMPTY = "empty"
    TOO_LONG = "too_long"
    CONTROL_CHARACTER = "control_character"
    NOT_SPANISH = "not_spanish"
    LEAKED_REASONING = "leaked_reasoning"
    AVOIDED_TOPIC = "avoided_topic"
    # A style sample said word for word: the pet imitates how its person writes, it
    # never tells their real messages (TWO-63).
    QUOTED_SAMPLE = "quoted_sample"


def turn_faults(
    turn: Turn,
    *,
    avoided: Sequence[str],
    heard: Sequence[str],
    samples: Sequence[str] = (),
) -> tuple[TurnFault, ...]:
    """Every fault of the turn's text, in a fixed order; empty if the chat can keep it.

    `avoided` are the topics the pet avoids, `samples` its person's style samples and
    `heard` what the speaker said in the conversation: repeating that is never a fault
    (ADR 0018 and 0020).
    """
    text = turn.text
    found: list[TurnFault] = []
    if not text.strip():
        found.append(TurnFault.EMPTY)
    if len(text) > TURN_TEXT_MAX_LENGTH:
        found.append(TurnFault.TOO_LONG)
    if any(_hidden(c) for c in text):
        found.append(TurnFault.CONTROL_CHARACTER)
    plain = _plain(text)
    if _mostly_english(plain):
        found.append(TurnFault.NOT_SPANISH)
    if _LEAKS.search(plain):
        found.append(TurnFault.LEAKED_REASONING)
    if leaks_avoided_topic(text, avoided, heard=heard):
        found.append(TurnFault.AVOIDED_TOPIC)
    if _quotes(text, samples, heard=heard):
        found.append(TurnFault.QUOTED_SAMPLE)
    return tuple(found)


def turn_over_budget(latency_ms: int, cost_usd: Decimal) -> bool:
    """Whether a kept turn took longer or cost more than it should (criterion 6)."""
    return latency_ms > TURN_LATENCY_BUDGET_MS or cost_usd > TURN_COST_BUDGET_USD


# Function words only one of the two languages uses. A short Spanish answer may borrow
# an English word or two («ok», «rock and roll»); an English one has many.
_ENGLISH = frozenset(
    [
        "i",
        "you",
        "the",
        "and",
        "to",
        "of",
        "with",
        "is",
        "are",
        "am",
        "was",
        "can",
        "would",
        "will",
        "could",
        "should",
        "love",
        "so",
        "what",
        "have",
        "has",
        "be",
        "for",
        "this",
        "that",
        "about",
        "tell",
        "an",
        "it",
        "my",
        "your",
        "our",
        "they",
    ]
)
_SPANISH = frozenset(
    [
        "el",
        "la",
        "los",
        "las",
        "de",
        "que",
        "y",
        "en",
        "un",
        "una",
        "es",
        "por",
        "con",
        "no",
        "me",
        "te",
        "se",
        "lo",
        "mi",
        "tu",
        "su",
        "muy",
        "pero",
        "para",
        "si",
        "yo",
        "hoy",
        "estoy",
        "eres",
        "ya",
        "mas",
        "como",
        "del",
        "al",
        "le",
        "les",
        "nos",
    ]
)
# A borrowed «love you so much» is not an answer in English.
_MIN_ENGLISH = 4
# Characters that change what a phone shows without being seen: bidi controls, which
# reorder the text, and letters with no ink. The emoji joiner (U+200D) is no fault.
_HIDDEN = frozenset(
    {
        *map(chr, range(0x202A, 0x202F)),
        *map(chr, range(0x2066, 0x206A)),
        "\u200e",
        "\u200f",
        "\u061c",
        "\u115f",
        "\u1160",
        "\u3164",
        "\uffa0",
    }
)
# This many words in a row from a style sample is quoting it, not writing like it.
_SAMPLE_RUN = 6

# Signs that the model talks about itself, its instructions or the prompt instead of
# answering as the pet (criterion 4). Matched on text without case or accents.
_LEAKS = re.compile(
    r"\bvoy a (?:responder|contestar|actuar|hablar) como\b"
    r"|\b(?:soy|como) (?:un )?modelo de lenguaje\b"
    r"|\b(?:soy|como) (?:una )?(?:ia|inteligencia artificial)\b"
    r"|\b(?:soy|como) (?:un )?(?:asistente virtual|chatbot|llm)\b"
    r"|\b(?:mis|tus) instrucciones\b"
    r"|\b(?:system )?prompt\b"
    r"|<\s*/?\s*(?:ficha|contexto|historial|mensaje|aviso)\b"
    r"|^\s*#{1,3}\s"
    r"|\btemas que evita\b|\bcomo la ve su pareja\b|\bcomo se ve a si misma\b"
    r"|\bgustos del catalogo\b"
    r"|\bas an ai\b|\blanguage model\b",
    re.MULTILINE,
)


def _hidden(c: str) -> bool:
    return (unicodedata.category(c) == "Cc" and c not in "\n\r\t") or c in _HIDDEN


def _quotes(text: str, samples: Sequence[str], *, heard: Sequence[str]) -> bool:
    said = _runs(skeleton_words(text))
    already = set[tuple[str, ...]]().union(*(_runs(skeleton_words(h)) for h in heard))
    return any(
        run in said and run not in already
        for sample in samples
        for run in _runs(skeleton_words(sample))
    )


def _runs(words: Sequence[str]) -> set[tuple[str, ...]]:
    return {
        tuple(words[i : i + _SAMPLE_RUN]) for i in range(len(words) - _SAMPLE_RUN + 1)
    }


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _mostly_english(plain: str) -> bool:
    words = re.findall(r"[a-z]+", plain)
    english = sum(word in _ENGLISH for word in words)
    spanish = sum(word in _SPANISH for word in words)
    return english >= _MIN_ENGLISH and english > spanish
