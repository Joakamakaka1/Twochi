"""Hand-written doubles of the ports, one per port, for the tests.

`Database` has none: use cases are tested against local Postgres with real RLS.
"""

import asyncio
import hashlib
import math
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from twochi_application.jobs import Job
from twochi_application.ports import (
    EmbedderError,
    EmbeddingReply,
    ExtractionReply,
    ExtractionRequest,
    MemoryExtractorError,
    PetVoiceError,
    ReconcileReply,
    ReconcileRequest,
    SessionSummarizerError,
    SummaryReply,
    SummaryRequest,
    VoiceFailure,
    VoicePart,
    VoiceReply,
    VoiceRequest,
    VoiceState,
    VoiceText,
    VoiceUsage,
)
from twochi_domain.memory import (
    EMBEDDING_DIMENSIONS,
    MemoryAction,
    MemoryCandidate,
    MemoryChoice,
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
    it in flight through `entered`.

    By parts, it gives the mood, then the text `chunk_words` words at a time, and last
    the whole turn. With `break_after`, it fails with `break_with` once it has given
    that many parts of the text."""

    turn: Turn
    error: VoiceFailure | None = None
    usage: VoiceUsage = field(default_factory=VoiceUsage)
    model: str = "fake"
    prompt_version: str = "fake"
    latency_ms: int = 0
    stop_reason: str | None = None
    chunk_words: int = 2
    break_after: int | None = None
    break_with: VoiceFailure = VoiceFailure.FAILED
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
        return self._reply()

    async def stream(
        self, request: VoiceRequest, *, deadline: datetime
    ) -> AsyncGenerator[VoicePart]:
        """The mood, the text growing and the whole turn; PetVoiceError if set to fail,
        at once or after `break_after` parts of the text."""
        self.requests.append(request)
        self.deadlines.append(deadline)
        self.entered.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise PetVoiceError(self.error)
        yield VoiceState(self.turn.emotion, self.turn.animation)
        words = self.turn.text.split(" ")
        texts = [
            " ".join(words[:end])
            for end in range(self.chunk_words, len(words), self.chunk_words)
        ]
        for number, text in enumerate([*texts, self.turn.text]):
            if number == self.break_after:
                raise PetVoiceError(self.break_with)
            yield VoiceText(text)
        if self.break_after is not None:
            raise PetVoiceError(self.break_with)
        yield self._reply()

    def _reply(self) -> VoiceReply:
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
    # Runs inside the call, to let a test change the world while the model thinks.
    during_summarize: Callable[[], Awaitable[None]] | None = None

    async def summarize(self, request: SummaryRequest) -> SummaryReply:
        """The fixed summary; SessionSummarizerError if set to fail."""
        self.requests.append(request)
        if self.during_summarize is not None:
            await self.during_summarize()
        if self.fail:
            raise SessionSummarizerError("the summarizer failed")
        return SummaryReply(summary=self.summary, model=self.model, usage=self.usage)


@dataclass(slots=True)
class FakeMemoryExtractor:
    """An extractor that proposes fixed candidates and a fixed episode, chooses what the
    test says for each candidate (adding it by default) and keeps every request. It
    fails at the stage the test sets. `during_extract` runs inside the extraction, to
    let a test change the world while the model is thinking."""

    candidates: Sequence[MemoryCandidate] = ()
    episode: str = "Hablaron un rato."
    choices: Mapping[str, MemoryChoice] = field(default_factory=dict[str, MemoryChoice])
    fail_extract: bool = False
    fail_reconcile: bool = False
    during_extract: Callable[[], Awaitable[None]] | None = None
    model: str = "fake"
    version: str = "fake-extraction"
    usage: VoiceUsage = field(default_factory=VoiceUsage)
    extract_requests: list[ExtractionRequest] = field(
        default_factory=list[ExtractionRequest]
    )
    reconcile_requests: list[ReconcileRequest] = field(
        default_factory=list[ReconcileRequest]
    )

    async def extract(self, request: ExtractionRequest) -> ExtractionReply:
        """The fixed candidates and episode; MemoryExtractorError if set to fail."""
        self.extract_requests.append(request)
        if self.during_extract is not None:
            await self.during_extract()
        if self.fail_extract:
            raise MemoryExtractorError("the extractor failed")
        return ExtractionReply(
            candidates=tuple(self.candidates),
            episode=self.episode,
            model=self.model,
            usage=self.usage,
        )

    async def reconcile(self, request: ReconcileRequest) -> ReconcileReply:
        """The choice set for each candidate, or to add it; MemoryExtractorError if set
        to fail."""
        self.reconcile_requests.append(request)
        if self.fail_reconcile:
            raise MemoryExtractorError("the extractor failed")
        return ReconcileReply(
            choices=tuple(
                self.choices.get(case.candidate, MemoryChoice(MemoryAction.ADD, None))
                for case in request.cases
            ),
            model=self.model,
            usage=self.usage,
        )


def embedding_of(text: str) -> tuple[float, ...]:
    """A unit vector of 1024 numbers that depends on the words of the text: texts that
    share words are near, and the same text always gives the same vector."""
    counts = [0.0] * EMBEDDING_DIMENSIONS
    for word in re.findall(r"\w+", text.casefold()):
        digest = hashlib.sha256(word.encode("utf-8")).digest()
        counts[int.from_bytes(digest[:4]) % EMBEDDING_DIMENSIONS] += 1.0
    norm = math.hypot(*counts) or 1.0
    return tuple(count / norm for count in counts)


@dataclass(slots=True)
class FakeEmbedder:
    """An embedder that gives each text the vector of its words, or fails when set to,
    and keeps the texts of every call, documents and queries apart. A query waits at
    the `query_gate`, if there is one, until it is opened (a Voyage too slow), and
    `query_entered` tells that one is waiting. `fail_queries` fails only the queries."""

    fail: bool = False
    fail_queries: bool = False
    model: str = "fake-embed"
    query_gate: asyncio.Event | None = None
    query_entered: asyncio.Event = field(default_factory=asyncio.Event)
    calls: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])
    queries: list[str] = field(default_factory=list[str])

    async def embed_documents(self, texts: Sequence[str]) -> EmbeddingReply:
        """The vectors of the texts; EmbedderError if set to fail."""
        self.calls.append(tuple(texts))
        if self.fail:
            raise EmbedderError("the embedder failed")
        return EmbeddingReply(
            vectors=tuple(embedding_of(text) for text in texts),
            model=self.model,
            tokens=sum(len(text.split()) for text in texts),
            cost_usd=Decimal(0),
        )

    async def embed_query(self, text: str) -> EmbeddingReply:
        """The text's vector once the gate opens; EmbedderError if set to fail."""
        self.queries.append(text)
        self.query_entered.set()
        if self.query_gate is not None:
            await self.query_gate.wait()
        if self.fail or self.fail_queries:
            raise EmbedderError("the embedder failed")
        return EmbeddingReply(
            vectors=(embedding_of(text),),
            model=self.model,
            tokens=len(text.split()),
            cost_usd=Decimal(0),
        )
