"""The memories' real model: Haiku 5.5 through Pydantic AI (spec TWO-60, «Agente»). It
extracts the candidates of a conversation and, in a second call, chooses what to do with
each next to what the pet remembers. It runs in the worker, with nobody waiting: a
failure is a failure of the job, and the queue gives it its next try, so there are no
retries of any kind here. Logs carry the reason, never a text.

The model proposes and the code decides: what it writes is mapped to the domain's types
here, and the rules about what may be kept are the domain's (`twochi_domain.memory`).
"""

import asyncio
import hashlib
import json
import logging
from datetime import date, timedelta
from decimal import Decimal
from importlib.resources import files

import httpx2
from anthropic import AsyncAnthropic
from pydantic import BaseModel
from pydantic_ai import Agent, NativeOutput
from pydantic_ai.capabilities import RaiseContentFilterError
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    UnexpectedModelBehavior,
)
from pydantic_ai.models.anthropic import AnthropicModel, AnthropicModelSettings
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.usage import RunUsage

from twochi_application.ports import (
    ExtractionReply,
    ExtractionRequest,
    MemoryExtractorError,
    MessageRole,
    ReconcileReply,
    ReconcileRequest,
    VoiceUsage,
)
from twochi_domain.memory import (
    MemoryAction,
    MemoryCandidate,
    MemoryChoice,
    MemoryKind,
    Subject,
)
from twochi_domain.persona import neutralize

__all__ = ["EXTRACTION_VERSION", "MODEL", "HaikuMemoryExtractor"]

_log = logging.getLogger(__name__)

MODEL = "claude-haiku-5-5"
# Thinking counts inside and bills as output. Haiku 5.5 defaults to medium: what the pet
# remembers is decided here, so every call is sent as high.
_EXTRACT_SETTINGS = AnthropicModelSettings(max_tokens=8000, anthropic_effort="high")
_RECONCILE_SETTINGS = AnthropicModelSettings(max_tokens=3000, anthropic_effort="high")

# Haiku 5.5, dollars per million tokens, up to 100K input tokens a request. No cache
# point is set (these prompts are far under the minimum to cache), but a cached token
# would bill at the usual multipliers of the input price.
_PRICE_INPUT = Decimal("0.10")
_PRICE_OUTPUT = Decimal("0.50")
_PRICE_CACHE_READ = Decimal("0.01")
_PRICE_CACHE_WRITE = Decimal("0.125")
_MILLION = Decimal(1_000_000)

_PROMPTS = files("twochi_agent") / "prompts"
_EXTRACTION = (_PROMPTS / "extraccion.md").read_text(encoding="utf-8")
_RECONCILIATION = (_PROMPTS / "reconciliacion.md").read_text(encoding="utf-8")
_LABELS = {MessageRole.USER: "Persona", MessageRole.PET: "Mascota"}
_WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


class CandidateOut(BaseModel):
    """A memory as the model writes it; its kinds, subjects and ranges are read in code,
    since the schema does not enforce them."""

    content: str
    kind: str
    subject: str
    occurred_on: str | None
    importance: int
    source_message_ids: list[int]


class ExtractionOut(BaseModel):
    """The candidates of a conversation and its episode."""

    memories: list[CandidateOut]
    episode: str


class ChoiceOut(BaseModel):
    """What to do with one candidate: the number of its case, an action and, for an
    update or a delete, the number of the memory within the case."""

    case: int
    action: str
    memory: int | None


class ReconcileOut(BaseModel):
    """The choices of a reconciliation."""

    choices: list[ChoiceOut]


def _version() -> str:
    """The version of the extraction: the hash of everything the models read besides
    the data."""
    parts = (
        _EXTRACTION.encode("utf-8"),
        _RECONCILIATION.encode("utf-8"),
        (files("twochi_agent") / "haiku_memory_extractor.py").read_bytes(),
        json.dumps(ExtractionOut.model_json_schema(), sort_keys=True).encode("utf-8"),
        json.dumps(ReconcileOut.model_json_schema(), sort_keys=True).encode("utf-8"),
    )
    return hashlib.sha256(b"\0".join(parts)).hexdigest()[:16]


EXTRACTION_VERSION = _version()


def _people(speaker: str, partner: str) -> str:
    return (
        "<personas>\n"
        f"Persona que habla: {neutralize(speaker)}\n"
        f"Su pareja, a quien representa la mascota: {neutralize(partner)}\n"
        "</personas>"
    )


def build_extraction_message(request: ExtractionRequest) -> str:
    """The people and the conversation as data: what they wrote goes neutralized, so it
    can close no tag."""
    lines = "\n".join(
        f"[{m.id}] {m.sent_at:%Y-%m-%d} ({_WEEKDAYS[m.sent_at.weekday()]}) "
        f"{m.sent_at:%H:%M} {_LABELS[m.role]}: {neutralize(m.text)}"
        for m in request.messages
    )
    return (
        f"{_people(request.speaker_name, request.partner_name)}\n\n"
        f"<mensajes>\n{lines}\n</mensajes>"
    )


def build_reconcile_message(request: ReconcileRequest) -> str:
    """The cases as data, each memory by its number within the case."""
    cases: list[str] = []
    for number, case in enumerate(request.cases, start=1):
        memories = "\n".join(
            f"{n}. {neutralize(memory.content)}"
            for n, memory in enumerate(case.similar, start=1)
        )
        cases.append(
            f'<caso numero="{number}">\n'
            f"<candidata>{neutralize(case.candidate)}</candidata>\n"
            f"<memorias>\n{memories}\n</memorias>\n"
            "</caso>"
        )
    return (
        f"{_people(request.speaker_name, request.partner_name)}\n\n"
        "<casos>\n" + "\n".join(cases) + "\n</casos>"
    )


def _candidate(found: CandidateOut) -> MemoryCandidate | None:
    """The domain's candidate, or None for one whose kind is not one it knows."""
    try:
        kind = MemoryKind(found.kind.strip().lower())
    except ValueError:
        return None
    try:
        subject = Subject(found.subject.strip().lower())
    except ValueError:
        subject = Subject.OTHER
    try:
        occurred_on = (
            date.fromisoformat(found.occurred_on.strip()) if found.occurred_on else None
        )
    except ValueError:
        occurred_on = None
    return MemoryCandidate(
        content=found.content,
        kind=kind,
        subject=subject,
        occurred_on=occurred_on,
        importance=found.importance,
        source_message_ids=tuple(found.source_message_ids),
    )


def _choices(out: ReconcileOut, request: ReconcileRequest) -> tuple[MemoryChoice, ...]:
    """One choice per case. A case the model left out, or whose action is not one it
    knows, is added. A memory number the case does not have names no memory, and the
    code then settles the choice."""
    answered: dict[int, ChoiceOut] = {}
    for found in out.choices:
        answered.setdefault(found.case, found)
    choices: list[MemoryChoice] = []
    for number, case in enumerate(request.cases, start=1):
        found = answered.get(number)
        try:
            action = (
                MemoryAction(found.action.strip().lower())
                if found
                else MemoryAction.ADD
            )
        except ValueError:
            action = MemoryAction.ADD
        target = None
        if (
            found is not None
            and action in {MemoryAction.UPDATE, MemoryAction.DELETE}
            and found.memory is not None
            and 1 <= found.memory <= len(case.similar)
        ):
            target = case.similar[found.memory - 1].id
        choices.append(MemoryChoice(action, target))
    return tuple(choices)


class HaikuMemoryExtractor:
    """The `MemoryExtractor` port on Haiku 5.5, without retries in the SDK or in
    Pydantic AI."""

    def __init__(
        self,
        api_key: str,
        *,
        call_timeout: timedelta = timedelta(seconds=60),
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        client = AsyncAnthropic(api_key=api_key, max_retries=0, http_client=http_client)
        model = AnthropicModel(
            MODEL, provider=AnthropicProvider(anthropic_client=client)
        )
        self._extract = Agent(
            model,
            instructions=_EXTRACTION,
            output_type=NativeOutput(ExtractionOut),
            retries={"output": 0},
            capabilities=[RaiseContentFilterError()],
        )
        self._reconcile = Agent(
            model,
            instructions=_RECONCILIATION,
            output_type=NativeOutput(ReconcileOut),
            retries={"output": 0},
            capabilities=[RaiseContentFilterError()],
        )
        self._call_timeout = call_timeout

    @property
    def version(self) -> str:
        """The hash of the prompts, the schemas and this module."""
        return EXTRACTION_VERSION

    async def extract(self, request: ExtractionRequest) -> ExtractionReply:
        """The candidates of the conversation, its episode and what it cost;
        MemoryExtractorError if none came."""
        out, usage = await self._call(
            self._extract, build_extraction_message(request), _EXTRACT_SETTINGS
        )
        candidates = tuple(
            candidate
            for found in out.memories
            if (candidate := _candidate(found)) is not None
        )
        return ExtractionReply(
            candidates=candidates, episode=out.episode, model=MODEL, usage=usage
        )

    async def reconcile(self, request: ReconcileRequest) -> ReconcileReply:
        """One choice per case and what they cost; MemoryExtractorError if none came."""
        out, usage = await self._call(
            self._reconcile, build_reconcile_message(request), _RECONCILE_SETTINGS
        )
        return ReconcileReply(choices=_choices(out, request), model=MODEL, usage=usage)

    async def _call[Out: BaseModel](
        self,
        agent: Agent[None, Out],
        message: str,
        settings: AnthropicModelSettings,
    ) -> tuple[Out, VoiceUsage]:
        try:
            async with asyncio.timeout(self._call_timeout.total_seconds()):
                result = await agent.run(message, model_settings=settings)
        except TimeoutError:
            _log.info("memory extractor call timed out")
            raise MemoryExtractorError("timed out") from None
        except ContentFilterError:
            _log.info("memory extractor refused")
            raise MemoryExtractorError("refused") from None
        except (UnexpectedModelBehavior, ModelAPIError) as error:
            # Only the type: the provider's messages can echo what was sent.
            _log.info("memory extractor call failed: %s", type(error).__name__)
            raise MemoryExtractorError(type(error).__name__) from None
        if result.response.finish_reason == "length":
            # Truncated is a failure even when the JSON is whole.
            _log.info("memory extractor answer truncated")
            raise MemoryExtractorError("truncated")
        return result.output, _usage(result.usage)


def _usage(used: RunUsage) -> VoiceUsage:
    # Pydantic AI counts cached tokens inside `input_tokens`; the messages' columns, and
    # Anthropic, keep them apart.
    uncached = used.input_tokens - used.cache_read_tokens - used.cache_write_tokens
    cost = (
        uncached * _PRICE_INPUT
        + used.output_tokens * _PRICE_OUTPUT
        + used.cache_read_tokens * _PRICE_CACHE_READ
        + used.cache_write_tokens * _PRICE_CACHE_WRITE
    ) / _MILLION
    return VoiceUsage(
        input_tokens=uncached,
        output_tokens=used.output_tokens,
        cache_read_tokens=used.cache_read_tokens,
        cache_write_tokens=used.cache_write_tokens,
        cost_usd=cost,
    )
