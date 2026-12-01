"""The rolling summary's real model: Haiku 5.5 through Pydantic AI (spec TWO-60,
«Agente»). It runs in the worker, with nobody waiting: a failure is a failure of the
job, and the queue gives it its next try, so there are no retries of any kind here.
Logs carry the reason, never a text.
"""

import asyncio
import hashlib
import json
import logging
from datetime import timedelta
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
    MessageRole,
    SessionSummarizerError,
    SummaryReply,
    SummaryRequest,
    VoiceUsage,
)
from twochi_domain.persona import neutralize

__all__ = ["MODEL", "PROMPT_VERSION", "HaikuSessionSummarizer"]

_log = logging.getLogger(__name__)

MODEL = "claude-haiku-5-5"
_SETTINGS = AnthropicModelSettings(
    # Thinking counts inside and bills as output; the summary itself is under 700.
    max_tokens=3000,
    # Haiku 5.5 defaults to medium: the summary is what the pet remembers, so it is sent
    # as high, on every call.
    anthropic_effort="high",
)

# Haiku 5.5, dollars per million tokens, up to 100K input tokens a request. No cache
# point is set (a summary prompt is far under the minimum to cache), but a cached token
# would bill at the usual multipliers of the input price.
_PRICE_INPUT = Decimal("0.10")
_PRICE_OUTPUT = Decimal("0.50")
_PRICE_CACHE_READ = Decimal("0.01")
_PRICE_CACHE_WRITE = Decimal("0.125")
_MILLION = Decimal(1_000_000)

_PROMPT = files("twochi_agent") / "prompts" / "resumen.md"
INSTRUCTIONS = _PROMPT.read_text(encoding="utf-8")
_LABELS = {MessageRole.USER: "Persona", MessageRole.PET: "Mascota"}


class SummaryOut(BaseModel):
    """The summary as the model writes it; its length is the code criteria's."""

    summary: str


def prompt_version(instructions: bytes, module: bytes, schema: bytes) -> str:
    """The prompt's version: the hash of everything the model reads besides the data."""
    return hashlib.sha256(b"\0".join((instructions, module, schema))).hexdigest()[:16]


PROMPT_VERSION = prompt_version(
    INSTRUCTIONS.encode("utf-8"),
    (files("twochi_agent") / "haiku_session_summarizer.py").read_bytes(),
    json.dumps(SummaryOut.model_json_schema(), sort_keys=True).encode("utf-8"),
)


def build_message(request: SummaryRequest) -> str:
    """The summary so far and the new messages, as data: what people wrote goes
    neutralized, so it can close no tag."""
    parts: list[str] = []
    if request.summary:
        parts.append(f"<resumen>{neutralize(request.summary)}</resumen>")
    lines = "\n".join(
        f"{_LABELS[line.role]}: {neutralize(line.text)}" for line in request.lines
    )
    parts.append(f"<mensajes>\n{lines}\n</mensajes>")
    return "\n\n".join(parts)


class HaikuSessionSummarizer:
    """The `SessionSummarizer` port on Haiku 5.5, without retries in the SDK or in
    Pydantic AI."""

    def __init__(
        self,
        api_key: str,
        *,
        call_timeout: timedelta = timedelta(seconds=30),
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        client = AsyncAnthropic(api_key=api_key, max_retries=0, http_client=http_client)
        model = AnthropicModel(
            MODEL, provider=AnthropicProvider(anthropic_client=client)
        )
        self._agent = Agent(
            model,
            instructions=INSTRUCTIONS,
            output_type=NativeOutput(SummaryOut),
            retries={"output": 0},
            capabilities=[RaiseContentFilterError()],
        )
        self._call_timeout = call_timeout

    async def summarize(self, request: SummaryRequest) -> SummaryReply:
        """The new summary and what it cost; SessionSummarizerError if none came."""
        try:
            async with asyncio.timeout(self._call_timeout.total_seconds()):
                result = await self._agent.run(
                    build_message(request), model_settings=_SETTINGS
                )
        except TimeoutError:
            _log.info("session summarizer call timed out")
            raise SessionSummarizerError("timed out") from None
        except ContentFilterError:
            _log.info("session summarizer refused")
            raise SessionSummarizerError("refused") from None
        except (UnexpectedModelBehavior, ModelAPIError) as error:
            # Only the type: the provider's messages can echo what was sent.
            _log.info("session summarizer call failed: %s", type(error).__name__)
            raise SessionSummarizerError(type(error).__name__) from None
        if result.response.finish_reason == "length":
            # Truncated is a failure even when the JSON is whole.
            _log.info("session summarizer answer truncated")
            raise SessionSummarizerError("truncated")
        return SummaryReply(
            summary=result.output.summary,
            model=MODEL,
            usage=_usage(result.usage),
        )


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
