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
# How many of the open conversation's last messages the voice hears.
HISTORY_LIMIT = 12


def chat_mode(people: PetPeople, user: UserId) -> ChatMode | None:
    """The mode `user` talks to the pet in; None if they have no chat with it."""
    if user == people.caretaker_user_id:
        return ChatMode.NORMAL
    if user == people.represents_user_id:
        return ChatMode.MIRROR
    return None


def conversation_open(last_message_at: datetime, now: datetime) -> bool:
    """Whether a conversation whose last message was at `last_message_at` is open."""
    return now - last_message_at <= CONVERSATION_IDLE


def claim_stale(claimed_at: datetime, now: datetime) -> bool:
    """Whether a message pending since `claimed_at` lost its turn."""
    return now - claimed_at > CLAIM_TIMEOUT
