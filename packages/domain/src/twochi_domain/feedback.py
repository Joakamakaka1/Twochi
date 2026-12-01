"""«Eso no lo diría» and «me encanta» (GLOSSARY.md): what a person says of a pet's
answer, and where they heard it."""

from dataclasses import dataclass
from enum import StrEnum

from twochi_domain.chat import ChatMode

# The longest note on a mark, in characters.
FEEDBACK_NOTE_MAX_LENGTH = 500


class FeedbackVerdict(StrEnum):
    """What the person says of the answer: it is not how the person it represents would
    say it, or it is so much theirs that it is worth keeping."""

    NOT_ME = "not_me"
    LOVE_IT = "love_it"


@dataclass(frozen=True, slots=True)
class Feedback:
    """A verdict on an answer and, if the person gave one, their reason."""

    verdict: FeedbackVerdict
    note: str | None


class FeedbackSource(StrEnum):
    """Where the answer was heard: the caretaker's chat or the person's own mirror."""

    CHAT = "chat"
    MIRROR = "mirror"


def feedback_source(mode: ChatMode) -> FeedbackSource:
    """The source of a mark on an answer of a conversation in this mode."""
    return FeedbackSource.CHAT if mode is ChatMode.NORMAL else FeedbackSource.MIRROR
