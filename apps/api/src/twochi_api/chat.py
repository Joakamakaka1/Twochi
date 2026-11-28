"""The chat at the HTTP edge: the request and response schemas and their mapping.

No schema here carries the rendered Ficha, its version or anything of the partner's:
only the turn the caretaker reads.
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from twochi_application.actors import UserActor
from twochi_application.chat import TakeTurn, TurnResult
from twochi_application.ports import ChatMessage, MessageRole, MessageStatus
from twochi_domain.care import CareAction
from twochi_domain.catalog import ActivityKey, FoodKey
from twochi_domain.chat import ChatMode
from twochi_domain.errors import TwochiError
from twochi_domain.ids import PetId
from twochi_domain.turn import MESSAGE_MAX_LENGTH, Animation, Emotion

# Trimmed, up to the domain's length, and without what a trait refuses (persona.py):
# NUL, C0 and C1 controls, DEL, zero-width marks, direction controls and the line and
# paragraph separators. Only the line break stays: a message may have several lines.
# The front cleans the same set before sending (cleanMessageText).
type MessageText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MESSAGE_MAX_LENGTH,
        pattern=r"^[^\x00-\x09\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]+$",
    ),
]


class ChatUnavailableError(TwochiError):
    """The API started without a voice: production before the real one (TWO-65)."""


class TurnIn(BaseModel):
    """A message to the pet; the front reuses its key when it retries that message."""

    client_message_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    text: MessageText


class ProposedActionOut(BaseModel):
    """A button the caretaker may tap: the care action, ready for its route."""

    action: CareAction
    item_key: FoodKey | ActivityKey | None


class TurnOut(BaseModel):
    """The pet's turn, in the contract's order, and the chat's mode. `fallback` is true
    when the pet answers with a fixed phrase instead of its voice."""

    emotion: Emotion
    animation: Animation
    text: str
    # Empty until the proposals become buttons (TWO-67).
    proposed_actions: list[ProposedActionOut]
    mode: ChatMode
    fallback: bool


class MessageOut(BaseModel):
    """A message of the open conversation. `status` comes on the caller's messages;
    `emotion` and `animation` on the pet's answers."""

    id: int
    role: MessageRole
    text: str
    status: MessageStatus | None
    emotion: Emotion | None
    animation: Animation | None
    created_at: datetime


class MessagesOut(BaseModel):
    """The caller's open conversation with the pet, oldest first; empty once closed."""

    messages: list[MessageOut]
    # How long a message may be, counted in characters once trimmed.
    message_max_length: int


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
        proposed_actions=[],
        mode=result.mode,
        fallback=result.fallback is not None,
    )


def messages_out(messages: tuple[ChatMessage, ...]) -> MessagesOut:
    """Map the open conversation to the response."""
    return MessagesOut(
        message_max_length=MESSAGE_MAX_LENGTH,
        messages=[
            MessageOut(
                id=m.id,
                role=m.role,
                text=m.text,
                status=m.status,
                emotion=m.emotion,
                animation=m.animation,
                created_at=m.created_at,
            )
            for m in messages
        ],
    )
