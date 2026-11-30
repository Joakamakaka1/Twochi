"""Hand-written doubles of the ports, one per port, for the tests.

`Database` has none: use cases are tested against local Postgres with real RLS.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime

from twochi_application.ports import (
    PetVoiceError,
    VoiceFailure,
    VoiceReply,
    VoiceRequest,
    VoiceUsage,
)
from twochi_domain.turn import Turn


@dataclass(slots=True)
class FixedClock:
    """A clock stopped at a moment the test chooses."""

    moment: datetime

    def now(self) -> datetime:
        """The moment the clock was set to."""
        return self.moment


@dataclass(slots=True)
class FakePetVoice:
    """A voice that answers a fixed turn, or fails with `error`, and keeps every request
    it heard. With a `gate`, it waits inside the call until `release()`: the test sees
    it in flight through `entered`."""

    turn: Turn
    error: VoiceFailure | None = None
    usage: VoiceUsage = field(default_factory=VoiceUsage)
    model: str = "fake"
    prompt_version: str = "fake"
    latency_ms: int = 0
    stop_reason: str | None = None
    gate: asyncio.Event | None = None
    requests: list[VoiceRequest] = field(default_factory=list[VoiceRequest])
    deadlines: list[datetime] = field(default_factory=list[datetime])
    entered: asyncio.Event = field(default_factory=asyncio.Event)

    async def reply(self, request: VoiceRequest, *, deadline: datetime) -> VoiceReply:
        """The fixed turn, after the gate opens; PetVoiceError if set to fail."""
        self.requests.append(request)
        self.deadlines.append(deadline)
        self.entered.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise PetVoiceError(self.error)
        return VoiceReply(
            turn=self.turn,
            model=self.model,
            prompt_version=self.prompt_version,
            usage=self.usage,
            latency_ms=self.latency_ms,
            stop_reason=self.stop_reason,
        )

    def release(self) -> None:
        """Let the calls waiting at the gate answer."""
        if self.gate is not None:
            self.gate.set()
