"""Hand-written doubles of the ports, one per port, for the tests.

`Database` has none: use cases are tested against local Postgres with real RLS.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime

from twochi_application.jobs import Job
from twochi_application.ports import (
    PetVoiceError,
    SessionSummarizerError,
    SummaryReply,
    SummaryRequest,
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


@dataclass(slots=True)
class FakeJobQueue:
    """A queue that keeps every job it is given, or fails with `error`. With a `gate`,
    it waits inside the call until it is opened: a queue that hangs."""

    error: Exception | None = None
    gate: asyncio.Event | None = None
    jobs: list[Job] = field(default_factory=list[Job])

    async def enqueue(self, job: Job) -> None:
        """Keep the job, after the gate opens; the error if set to fail."""
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        self.jobs.append(job)


@dataclass(slots=True)
class FakeSessionSummarizer:
    """A summarizer that answers a fixed summary, or fails when set to, and keeps every
    request it was given."""

    summary: str = "Resumen de prueba."
    fail: bool = False
    model: str = "fake"
    usage: VoiceUsage = field(default_factory=VoiceUsage)
    requests: list[SummaryRequest] = field(default_factory=list[SummaryRequest])

    async def summarize(self, request: SummaryRequest) -> SummaryReply:
        """The fixed summary; SessionSummarizerError if set to fail."""
        self.requests.append(request)
        if self.fail:
            raise SessionSummarizerError("the summarizer failed")
        return SummaryReply(summary=self.summary, model=self.model, usage=self.usage)
