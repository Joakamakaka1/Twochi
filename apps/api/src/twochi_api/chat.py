"""The chat at the HTTP edge: the request and response schemas and their mapping.

No schema here carries the rendered Ficha, its version or anything of the partner's:
only the turn the caretaker reads.
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator

from twochi_api.text import ReadableLines
from twochi_application.actors import UserActor
from twochi_application.chat import TakeTurn, TurnResult
from twochi_application.history import (
    GiveFeedback,
    MessageExchange,
    MessagesPage,
)
from twochi_application.ports import HistoryMessage, MessageRole, MessageStatus
from twochi_domain.care import CareAction
from twochi_domain.catalog import ActivityKey, FoodKey
from twochi_domain.chat import ChatMode
from twochi_domain.errors import TwochiError
from twochi_domain.feedback import FEEDBACK_NOTE_MAX_LENGTH, Feedback, FeedbackVerdict
from twochi_domain.ids import PetId
from twochi_domain.proposals import OfferedAction, care_action_of
from twochi_domain.turn import MESSAGE_MAX_LENGTH, Animation, Emotion, ProposedAction

# Trimmed, up to the domain's length, under the one rule for written text (text.py):
# only the line break stays, since a message may have several lines.
type MessageText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=MESSAGE_MAX_LENGTH
    ),
    ReadableLines,
]


# The note on a mark: trimmed, up to the domain's length, under the same rule.
type NoteText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=FEEDBACK_NOTE_MAX_LENGTH),
    ReadableLines,
]

# The id of a message is a bigint: one past it is no message, not a server error.
MAX_MESSAGE_ID = 2**63 - 1


class ChatUnavailableError(TwochiError):
    """The API started without a voice: production before the real one (TWO-65)."""


class TurnIn(BaseModel):
    """A message to the pet; the front reuses its key when it retries that message."""

    client_message_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    text: MessageText


class ProposedActionOut(BaseModel):
    """A button the caretaker may tap: the body of the care route without its key, which
    the front gives each tap."""

    action: CareAction
    item_key: FoodKey | ActivityKey | None


class OfferedActionOut(ProposedActionOut):
    """A button the chat shows when it is read again: `done` when the caretaker already
    gave that care, so it reads «hecho» and is not offered again."""

    done: bool


class TurnOut(BaseModel):
    """The pet's turn, in the contract's order, and the chat's mode. `fallback` is true
    when the pet answers with a fixed phrase instead of its voice."""

    emotion: Emotion
    animation: Animation
    text: str
    # At most two buttons, each the engine would accept now (ADR 0016).
    proposed_actions: list[ProposedActionOut]
    mode: ChatMode
    fallback: bool


class TurnStateOut(BaseModel):
    """The `estado` event of the stream: the pet's emotion and clip, before its text."""

    emotion: Emotion
    animation: Animation


class TurnTextOut(BaseModel):
    """The `texto` event of the stream: the text so far, all of it, whole words only."""

    text: str


class MessageFeedbackOut(BaseModel):
    """What the caller said of a pet's answer."""

    verdict: FeedbackVerdict
    note: str | None


class FeedbackOut(MessageFeedbackOut):
    """The mark now on the answer."""

    message_id: int


class FeedbackIn(BaseModel):
    """A verdict on a pet's answer, with a note if the caller wants. Marking again
    replaces both; a note of blanks is no note."""

    verdict: FeedbackVerdict
    note: NoteText | None = None

    @field_validator("note", mode="before")
    @classmethod
    def _blank_is_none(cls, note: object) -> object:
        return None if isinstance(note, str) and not note.strip() else note


class MessageOut(BaseModel):
    """A message of the history. `status` comes on the caller's messages; `emotion`,
    `animation` and `feedback` (their own mark) on the pet's answers. `proposed_actions`
    are the buttons of the pet's last answer, only on the newest page and only when that
    answer is the newest message: those the engine would still accept and those already
    done. Every other message has none (TWO-125)."""

    id: int
    role: MessageRole
    text: str
    status: MessageStatus | None
    emotion: Emotion | None
    animation: Animation | None
    feedback: MessageFeedbackOut | None
    proposed_actions: list[OfferedActionOut]
    created_at: datetime


class MessagesOut(BaseModel):
    """A page of the caller's history with the pet, oldest first. `next_before` is the
    `before` that asks for the earlier page, or null on the first of the history."""

    messages: list[MessageOut]
    next_before: int | None
    # How long a message may be, counted in characters once trimmed; and a note.
    message_max_length: int
    note_max_length: int


class MessageExchangeOut(BaseModel):
    """A message the caller sent and the pet's answer, null while it has none."""

    message: MessageOut
    reply: MessageOut | None


def turn_command(actor: UserActor, pet_id: UUID, body: TurnIn) -> TakeTurn:
    """Map the request to the use case's command."""
    return TakeTurn(
        actor=actor,
        pet_id=PetId(pet_id),
        client_message_id=body.client_message_id,
        text=body.text,
    )


def turn_out(result: TurnResult) -> TurnOut:
    """Map the use case's result to the response."""
    turn = result.turn
    return TurnOut(
        emotion=turn.emotion,
        animation=turn.animation,
        text=turn.text,
        proposed_actions=[_proposed_action_out(a) for a in turn.proposed_actions],
        mode=result.mode,
        fallback=result.fallback is not None,
    )


def _proposed_action_out(proposal: ProposedAction) -> ProposedActionOut:
    return ProposedActionOut(
        action=care_action_of(proposal.kind), item_key=proposal.item
    )


def _offered_action_out(offered: OfferedAction) -> OfferedActionOut:
    proposal = offered.proposal
    return OfferedActionOut(
        action=care_action_of(proposal.kind), item_key=proposal.item, done=offered.done
    )


def messages_out(page: MessagesPage) -> MessagesOut:
    """Map a page of the history to the response."""
    return MessagesOut(
        messages=[message_out(m) for m in page.messages],
        next_before=page.next_before,
        message_max_length=MESSAGE_MAX_LENGTH,
        note_max_length=FEEDBACK_NOTE_MAX_LENGTH,
    )


def exchange_out(found: MessageExchange) -> MessageExchangeOut:
    """Map a message and its answer to the response."""
    return MessageExchangeOut(
        message=message_out(found.message),
        reply=None if found.reply is None else message_out(found.reply),
    )


def message_out(m: HistoryMessage) -> MessageOut:
    """Map a message of the history to the response."""
    return MessageOut(
        id=m.id,
        role=m.role,
        text=m.text,
        status=m.status,
        emotion=m.emotion,
        animation=m.animation,
        feedback=None if m.feedback is None else _mark_out(m.feedback),
        proposed_actions=[_offered_action_out(o) for o in m.offered],
        created_at=m.created_at,
    )


def feedback_command(
    actor: UserActor, message_id: int, body: FeedbackIn
) -> GiveFeedback:
    """Map the request to the use case's command."""
    return GiveFeedback(
        actor=actor, message_id=message_id, verdict=body.verdict, note=body.note
    )


def feedback_out(message_id: int, feedback: Feedback) -> FeedbackOut:
    """Map the mark now on the answer to the response."""
    return FeedbackOut(
        message_id=message_id, verdict=feedback.verdict, note=feedback.note
    )


def _mark_out(feedback: Feedback) -> MessageFeedbackOut:
    return MessageFeedbackOut(verdict=feedback.verdict, note=feedback.note)
