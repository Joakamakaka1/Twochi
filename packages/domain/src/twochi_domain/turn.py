"""The pet's turn in the chat (GLOSSARY.md, «Turno»): its emotion, the clip it plays,
what it says and what it proposes. The clips are the single list the front's type is
generated from, through the API's contract."""

import math
import re
import unicodedata
from collections import Counter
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
    phrases: Sequence[str] = (),
) -> tuple[TurnFault, ...]:
    """Every fault of the turn's text, in a fixed order; empty if the chat can keep it.

    `avoided` are the topics the pet avoids, `samples` its person's style samples,
    `phrases` the Ficha's own words (its typical sayings) and `heard` what the speaker
    said in the conversation: repeating those is never a fault (ADR 0018 and 0020).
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
    if _quotes(text, samples, known=(*heard, *phrases)):
        found.append(TurnFault.QUOTED_SAMPLE)
    return tuple(found)


# What is shown lags this many words behind what is checked, at least: a style sample
# said word for word trips the guard at its sixth word, so only the first can have been
# read, and a topic spelled out in letters is cut before its last five.
HELD_WORDS = 5


def held_words(avoided: Sequence[str]) -> int:
    """How many words wait to be checked before they are shown: a topic of N words trips
    the guard at its last word, so N - 1 of them must still be waiting."""
    longest = max((len(skeleton_words(topic)) for topic in avoided), default=0)
    return max(HELD_WORDS, longest - 1)


def whole_words(partial: str) -> str:
    """The part of a half-written text that can be checked: whole words only.

    The last word may still grow (the topic it is the start of included), so it waits
    for what follows it. What is checked only grows as the text does.
    """
    last = max((i for i, c in enumerate(partial) if c.isspace()), default=0)
    return partial[:last].rstrip()


def shown_text(partial: str, *, held: int = HELD_WORDS) -> str:
    """The part of a half-written text that may reach the caretaker: the checked words
    but the last `held`, which wait to be checked together with what follows. A word is
    what the guard counts as one: a lone emoji or dash is not. What is shown only grows
    as the text does."""
    words = [
        word
        for word in re.finditer(r"\S+", whole_words(partial))
        if skeleton_words(word.group())
    ]
    if len(words) <= held:
        return ""
    return partial[: words[-held - 1].end()]


# Not faults of an answer half written: it is empty until it starts, and it reads as
# English until the Spanish around a borrowed phrase arrives.
_ONLY_WHOLE = frozenset({TurnFault.EMPTY, TurnFault.NOT_SPANISH})


def partial_faults(
    text: str,
    *,
    avoided: Sequence[str],
    heard: Sequence[str],
    samples: Sequence[str] = (),
    phrases: Sequence[str] = (),
) -> tuple[TurnFault, ...]:
    """The faults of a half-written text, which is checked before it is shown: what the
    caretaker must never read, an avoided topic or a style sample said whole (ADR 0022),
    cannot wait for the end of the answer. A text not written yet is no fault, and a
    language is read on the whole answer only: its beginning can pass for English."""
    faults = turn_faults(
        Turn(Emotion.CALM, Animation.IDLE, text),
        avoided=avoided,
        heard=heard,
        samples=samples,
        phrases=phrases,
    )
    return tuple(fault for fault in faults if fault not in _ONLY_WHOLE)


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
# A borrowed «I love you so much» is not an answer in English.
_MIN_ENGLISH = 5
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
# A sample this short or shorter («jajaja vale») is a way of writing, not a quote.
_SAMPLE_MIN_WORDS = 3
# Most of a sample's words within a window little longer than it is quoting it with
# padding: «hoy he ido al mercado, oye, y he comprado fresas…».
_SAMPLE_SHARE = 0.8
_SAMPLE_PADDING = 4

# Signs that the model talks about itself, its instructions or the prompt instead of
# answering as the pet (criterion 4). Matched on text without case or accents.
_LEAKS = re.compile(
    r"\bvoy a (?:responder|contestar|actuar|hablar) como\b"
    r"|\b(?:soy|como) (?:un )?modelo de lenguaje\b"
    r"|\bcomo (?:una )?(?:ia|inteligencia artificial)\b"
    r"|\b(?:soy|como) (?:un )?(?:asistente virtual|chatbot|llm)\b"
    r"|\bmis instrucciones\b"
    r"|\b(?:system|mi) prompt\b"
    r"|<\s*/?\s*(?:ficha|contexto|historial|mensaje|aviso)\b"
    r"|^\s*#{1,3}\s"
    r"|\btemas que evita\b|\bcomo la ve su pareja\b|\bcomo se ve a si misma\b"
    r"|\bgustos del catalogo\b|\bmuestras de estilo\b"
    r"|\bas an ai\b|\blanguage model\b",
    re.MULTILINE,
)


def _hidden(c: str) -> bool:
    return (unicodedata.category(c) == "Cc" and c not in "\n\r\t") or c in _HIDDEN


def _quotes(text: str, samples: Sequence[str], *, known: Sequence[str]) -> bool:
    # A sample said whole (its words glued or not), or most of it within a short
    # window, or six of its words in a row; never what the speaker said or the Ficha's
    # own sayings, which the pet may repeat.
    said = skeleton_words(text)
    said_glued = "".join(said)
    known_words = [skeleton_words(k) for k in known]
    known_glued = ["".join(words) for words in known_words]
    known_runs = set[tuple[str, ...]]().union(*map(_runs, known_words))
    known_set = set[str]().union(*known_words)
    for sample in samples:
        words = skeleton_words(sample)
        glued = "".join(words)
        if len(words) <= _SAMPLE_MIN_WORDS or any(glued in k for k in known_glued):
            continue
        if glued in said_glued or _most_of(said, words, known=known_set):
            return True
        if any(run not in known_runs for run in _runs(words) & _runs(said)):
            return True
    return False


def _most_of(said: Sequence[str], sample: Sequence[str], *, known: set[str]) -> bool:
    # Most of the sample's words that the speaker did not say, within one window.
    wanted = Counter(word for word in sample if word not in known)
    needed = max(_SAMPLE_MIN_WORDS + 1, math.ceil(_SAMPLE_SHARE * wanted.total()))
    if wanted.total() < needed:
        return False
    window = len(sample) + _SAMPLE_PADDING
    for start in range(max(len(said) - window, 0) + 1):
        seen = Counter(said[start : start + window])
        if (wanted & seen).total() >= needed:
            return True
    return False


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
