"""The pet's turn in the chat (GLOSSARY.md, «Turno»): its emotion, the clip it plays,
what it says and what it proposes. The clips are the single list the front's type is
generated from, through the API's contract."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from twochi_domain.catalog import ItemKey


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
# The longest answer the chat keeps (the messages' check); a few lines are far less.
TURN_TEXT_MAX_LENGTH = 4000


def turn_fits(turn: Turn) -> bool:
    """Whether the chat can keep the turn: something to read, and not past the limit."""
    return bool(turn.text.strip()) and len(turn.text) <= TURN_TEXT_MAX_LENGTH
