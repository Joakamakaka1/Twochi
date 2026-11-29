"""The development voice: a `PetVoice` with no model and no key, so the chat runs on a
local machine without Anthropic's key (TWO-64). With the key, the real voice answers
instead (TWO-65).

It is deterministic: the same message, the same turn. It never repeats anything from
the Ficha, and it refuses to start in production. Its turns pass the same code
criteria as the real voice's, in `take_turn`.
"""

from datetime import datetime
from typing import Literal

from twochi_application.ports import VoiceReply, VoiceRequest, VoiceUsage
from twochi_domain.errors import TwochiError
from twochi_domain.turn import EMOTION_CLIPS, Emotion, Turn

type Environment = Literal["local", "production"]

# Cycled by the message's length, so a few tries show several clips.
_EMOTIONS = tuple(Emotion)
_ECHO_LENGTH = 60


class DevVoiceInProductionError(TwochiError):
    """The development voice was asked to start in production."""


class DevPetVoice:
    """Answers every message with a fixed shape: an emotion, its clip and an echo."""

    def __init__(self, *, environment: Environment) -> None:
        if environment != "local":
            raise DevVoiceInProductionError(environment)

    async def reply(self, request: VoiceRequest, *, deadline: datetime) -> VoiceReply:
        """A valid turn picked from the message alone, at once."""
        del deadline
        message = request.message
        emotion = _EMOTIONS[len(message) % len(_EMOTIONS)]
        echo = message if len(message) <= _ECHO_LENGTH else f"{message[:_ECHO_LENGTH]}…"
        turn = Turn(
            emotion=emotion,
            animation=EMOTION_CLIPS[emotion],
            text=f"(voz de desarrollo) {request.pet.pet.name} te ha oído: «{echo}»",
        )
        return VoiceReply(
            turn=turn,
            model="dev",
            prompt_version="dev",
            usage=VoiceUsage(),
            latency_ms=0,
        )
