"""The chat (GLOSSARY.md, «Conversación»): who talks to a pet and in which mode, and how
long a conversation and a claimed message last."""

from datetime import datetime, timedelta
from enum import StrEnum

from twochi_domain.ids import UserId
from twochi_domain.persona import PetPeople


class ChatMode(StrEnum):
    """The caretaker talks to the pet (`normal`); the person it represents tries how it
    sounds (`mirror`)."""

    NORMAL = "normal"
    MIRROR = "mirror"


# A conversation stays open while no more than this passes without a message.
CONVERSATION_IDLE = timedelta(minutes=20)
# The whole turn, the voice included: past it the pet answers with its fixed phrase.
TURN_BUDGET = timedelta(seconds=25)
# A message still pending this long after its claim lost its turn (the database left
# before the answer was stored): a retry gets the fixed phrase, not a 409 forever.
CLAIM_TIMEOUT = timedelta(seconds=60)
# The enqueued job that follows a turn must not hold the answer back.
ENQUEUE_TIMEOUT = timedelta(seconds=2)
# Past this many answered messages outside the summary, the oldest are folded into it.
UNSUMMARIZED_LIMIT = 12
# How many of the oldest unsummarized messages each fold takes.
FOLD_SIZE = 6
# How many of the conversation's unsummarized messages the voice hears.
HISTORY_LIMIT = UNSUMMARIZED_LIMIT
# What a summary may take in the prompt: a few short paragraphs.
SUMMARY_MAX_LENGTH = 2000
# How many messages of the whole history one page brings.
HISTORY_PAGE_SIZE = 30


def chat_mode(people: PetPeople, user: UserId) -> ChatMode | None:
    """The mode `user` talks to the pet in; None if they have no chat with it."""
    if user == people.caretaker_user_id:
        return ChatMode.NORMAL
    if user == people.represents_user_id:
        return ChatMode.MIRROR
    return None


def claim_stale(claimed_at: datetime, now: datetime) -> bool:
    """Whether a message pending since `claimed_at` lost its turn."""
    return now - claimed_at > CLAIM_TIMEOUT


def fold_size(unsummarized: int) -> int:
    """How many of the oldest unsummarized messages to fold into the summary now: a
    fixed number once more than the limit are waiting, none before."""
    return FOLD_SIZE if unsummarized > UNSUMMARIZED_LIMIT else 0


def usable_summary(summary: str) -> bool:
    """Whether a summary says something and fits the prompt."""
    return bool(summary.strip()) and len(summary.strip()) <= SUMMARY_MAX_LENGTH
