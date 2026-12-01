"""The slow work a use case leaves for the worker, as it travels through the queue."""

from dataclasses import dataclass

from twochi_domain.ids import ConversationId


@dataclass(frozen=True, slots=True)
class TurnRecorded:
    """A turn of this conversation was answered and stored: its summary may roll."""

    conversation_id: ConversationId


type Job = TurnRecorded
