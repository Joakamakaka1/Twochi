"""The development voice: a `PetVoice` with no model and no key, so the chat runs on a
local machine without Anthropic's key (TWO-64). With the key, the real voice answers
instead (TWO-65).

It is deterministic: the same message, the same turn. It never repeats anything from
the Ficha, and it refuses to start in production. Its turns pass the same code
criteria as the real voice's, in `take_turn`.

It also gives the turn by parts (TWO-71), with a pause between them, so that the chat's
stream can be tried on a local machine and seen to arrive: the mood first, then the
text a couple of words at a time.
"""

import asyncio
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Literal

from twochi_application.ports import (
    VoicePart,
    VoiceReply,
    VoiceRequest,
    VoiceState,
    VoiceText,
    VoiceUsage,
)
from twochi_domain.errors import TwochiError
from twochi_domain.turn import EMOTION_CLIPS, Emotion, Turn

type Environment = Literal["local", "production"]

# Cycled by the message's length, so a few tries show several clips.
_EMOTIONS = tuple(Emotion)
_ECHO_LENGTH = 60
# How many words each part of the text brings, and how long a part takes by default.
_CHUNK_WORDS = 2
_DELAY = 0.25


class DevVoiceInProductionError(TwochiError):
    """The development voice was asked to start in production."""


class DevPetVoice:
    """Answers every message with a fixed shape: an emotion, its clip and an echo."""

    def __init__(self, *, environment: Environment, delay: float = _DELAY) -> None:
        """`delay`: the pause, in seconds, before each part given by parts."""
        if environment != "local":
            raise DevVoiceInProductionError(environment)
        self._delay = delay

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

    async def stream(
        self, request: VoiceRequest, *, deadline: datetime
    ) -> AsyncGenerator[VoicePart]:
        """The same turn by parts: its mood, its text growing and the whole turn."""
        reply = await self.reply(request, deadline=deadline)
        turn = reply.turn
        await asyncio.sleep(self._delay)
        yield VoiceState(turn.emotion, turn.animation)
        words = turn.text.split(" ")
        for end in range(_CHUNK_WORDS, len(words), _CHUNK_WORDS):
            await asyncio.sleep(self._delay)
            yield VoiceText(" ".join(words[:end]))
        await asyncio.sleep(self._delay)
        yield VoiceText(turn.text)
        yield reply
