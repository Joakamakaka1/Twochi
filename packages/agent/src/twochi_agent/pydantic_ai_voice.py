"""The pet's real voice: Sonnet 5.5 through Pydantic AI (IA y calidad, «Configuración
de Sonnet 5.5» and «Qué hacer cuando falla»).

Two calls at most within the turn's deadline, each with the lesser of 12 s and what is
left. The second goes out only after a failure worth trying again: a timeout, a busy
API, a truncated answer, an answer that is not the turn, or one the code criteria
reject, the guard on avoided topics included (ADR 0022). A refusal is given up at
once. Logs carry the reason, never a text.

By parts (`stream`, TWO-71) the turn is read as it is written: the mood as soon as both
of its values are whole, the text as it grows. The partial answer is not validated by
the engine (its schema asks for every field, so Pydantic AI would give nothing until the
end): it is read with a tolerant parser, and only the whole answer is validated. Once
any text was given, a failure is the voice's failure and no second call is made: the
use case replaces what was shown with the fixed phrase.
"""

import asyncio
import hashlib
import json
import logging
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack
from datetime import datetime, timedelta
from decimal import Decimal
from time import perf_counter
from typing import NoReturn

import httpx2
from anthropic import AsyncAnthropic
from pydantic import BaseModel, field_validator
from pydantic_ai import Agent, NativeOutput
from pydantic_ai.capabilities import RaiseContentFilterError
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    ModelConnectionError,
    ModelRateLimitError,
    ModelRequestTimeout,
    ModelServerError,
    ModelUnavailableError,
    UnexpectedModelBehavior,
)
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models.anthropic import AnthropicModel, AnthropicModelSettings
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.result import StreamedRunResult
from pydantic_ai.usage import RunUsage
from pydantic_core import from_json

from twochi_agent.prompt import CONTEXT, MODULE_SOURCE, RULES, build_prompt
from twochi_application.ports import (
    Clock,
    MessageRole,
    PetVoiceError,
    VoiceFailure,
    VoiceMood,
    VoicePart,
    VoiceReply,
    VoiceRequest,
    VoiceText,
    VoiceUsage,
)
from twochi_domain.catalog import ActivityKey, FoodKey
from twochi_domain.turn import (
    ActionKind,
    Animation,
    Emotion,
    ProposedAction,
    Turn,
    turn_faults,
)

__all__ = [
    "MODEL",
    "PROMPT_VERSION",
    "PydanticAiPetVoice",
    "partial_turn",
    "prompt_version",
]

_log = logging.getLogger(__name__)

MODEL = "claude-sonnet-5-5"
_SETTINGS = AnthropicModelSettings(
    # Thinking counts inside and bills as output: it is also the turn's cost cap.
    max_tokens=1500,
    # Sonnet 5.5 defaults to high; sent on every call, as a change breaks the cache.
    anthropic_effort="medium",
    # The rules' cache point; the Ficha's is in the prompt. Both one hour: a longer
    # entry must come before a shorter one.
    anthropic_cache_instructions="1h",
)
_ATTEMPTS = 2
# A second call needs room to answer; with less left, the turn gives up.
_MIN_RETRY = timedelta(seconds=2)
# How long the stream groups what arrives before it is read again, in seconds.
_DEBOUNCE = 0.05

# Sonnet 5.5, dollars per million tokens. genai-prices bills every cache write at the
# five-minute rate; the Ficha's is a one-hour write, twice the input price.
_PRICE_INPUT = Decimal("2")
_PRICE_OUTPUT = Decimal("10")
_PRICE_CACHE_READ = Decimal("0.10")
_PRICE_CACHE_WRITE_5M = Decimal("2.50")
_PRICE_CACHE_WRITE_1H = Decimal("4")
_MILLION = Decimal(1_000_000)

_RETRYABLE = (
    ModelRateLimitError,
    ModelUnavailableError,
    ModelServerError,
    ModelConnectionError,
    ModelRequestTimeout,
)


class ActionOut(BaseModel):
    """A proposal as the model writes it."""

    kind: ActionKind
    item: FoodKey | ActivityKey | None

    @field_validator("kind", "item", mode="before")
    @classmethod
    def _lower(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value


class TurnOut(BaseModel):
    """The turn as the model writes it: every field required, in the order the pet
    reacts before it speaks. Lengths are the code criteria's, not the schema's."""

    emotion: Emotion
    animation: Animation
    text: str
    proposed_actions: list[ActionOut]

    # The structured output does not promise the enums' case.
    @field_validator("emotion", "animation", mode="before")
    @classmethod
    def _lower(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value

    def to_turn(self) -> Turn:
        return Turn(
            emotion=self.emotion,
            animation=self.animation,
            text=self.text,
            proposed_actions=tuple(
                ProposedAction(kind=a.kind, item=a.item) for a in self.proposed_actions
            ),
        )


def prompt_version(rules: bytes, context: bytes, module: bytes, schema: bytes) -> str:
    """The prompt's version: the hash of everything the model reads besides the turn's
    data. Changing a word of any part is a new version, kept in every message."""
    return hashlib.sha256(b"\0".join((rules, context, module, schema))).hexdigest()[:16]


PROMPT_VERSION = prompt_version(
    RULES.encode("utf-8"),
    CONTEXT.encode("utf-8"),
    MODULE_SOURCE,
    # The output schema is prompt too: its fields, descriptions and enums.
    json.dumps(TurnOut.model_json_schema(), sort_keys=True).encode("utf-8"),
)


class PydanticAiPetVoice:
    """The `PetVoice` port on Sonnet 5.5. Without retries of its own in the SDK or in
    Pydantic AI: every call counts against the turn's deadline."""

    def __init__(
        self,
        api_key: str,
        *,
        clock: Clock,
        call_timeout: timedelta = timedelta(seconds=12),
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        client = AsyncAnthropic(api_key=api_key, max_retries=0, http_client=http_client)
        model = AnthropicModel(
            MODEL, provider=AnthropicProvider(anthropic_client=client)
        )
        self._agent = Agent(
            model,
            instructions=RULES,
            output_type=NativeOutput(TurnOut),
            retries={"output": 0},
            # A refusal with partial text is still a refusal, not an unusable answer.
            capabilities=[RaiseContentFilterError()],
        )
        self._clock = clock
        self._call_timeout = call_timeout

    async def reply(self, request: VoiceRequest, *, deadline: datetime) -> VoiceReply:
        """The pet's turn before `deadline`, in two calls at most."""
        started = perf_counter()
        # Only what the speaker said: the pet's own lines are not theirs.
        heard = (
            request.message,
            *(line.text for line in request.history if line.role is MessageRole.USER),
        )
        # Every answered call is paid, kept or not: they all add up here.
        usage = RunUsage()
        failure = VoiceFailure.FAILED
        retry_note = False
        for attempt in range(_ATTEMPTS):
            left = deadline - self._clock.now()
            if left <= timedelta(0):
                failure = VoiceFailure.TIMED_OUT
                break
            if attempt and left < _MIN_RETRY:
                break
            prompt = build_prompt(request, retry=retry_note)
            try:
                async with asyncio.timeout(
                    min(left, self._call_timeout).total_seconds()
                ):
                    result = await self._agent.run(
                        prompt.message,
                        message_history=prompt.history,
                        model_settings=_SETTINGS,
                        usage=usage,
                    )
            except TimeoutError:
                failure = VoiceFailure.TIMED_OUT
                _log.info("pet voice call timed out")
                continue
            except ContentFilterError:
                # Sending the same again gives the same refusal.
                _log.info("pet voice refused")
                raise PetVoiceError(VoiceFailure.REFUSED) from None
            except UnexpectedModelBehavior as error:
                failure, retry_note = VoiceFailure.FAILED, True
                _log.info("pet voice answer unusable: %s", type(error).__name__)
                continue
            except _RETRYABLE as error:
                failure = VoiceFailure.FAILED
                _log.info("pet voice call failed: %s", type(error).__name__)
                continue
            except ModelAPIError as error:
                # Rejected as sent (a spent usage limit, a bad key): no retry helps.
                _log.warning("pet voice request rejected: %s", type(error).__name__)
                raise PetVoiceError(VoiceFailure.FAILED) from None
            response = result.response
            if response.finish_reason == "length":
                # Truncated is a failure even when the JSON is whole (IA y calidad).
                failure = VoiceFailure.FAILED
                _log.info("pet voice answer truncated")
                continue
            turn = result.output.to_turn()
            persona = request.persona
            faults = turn_faults(
                turn,
                avoided=persona.avoided,
                heard=heard,
                phrases=persona.phrases,
                samples=persona.samples,
            )
            if faults:
                failure, retry_note = VoiceFailure.FAILED, True
                _log.info(
                    "pet voice answer rejected: %s", ",".join(f.value for f in faults)
                )
                continue
            return VoiceReply(
                turn=turn,
                model=MODEL,
                prompt_version=PROMPT_VERSION,
                usage=_voice_usage(usage),
                latency_ms=round((perf_counter() - started) * 1000),
                stop_reason=_stop_reason(response),
            )
        raise PetVoiceError(failure)

    async def stream(
        self, request: VoiceRequest, *, deadline: datetime
    ) -> AsyncGenerator[VoicePart]:
        """The pet's turn by parts before `deadline`: its mood, its text growing and the
        whole turn. Two calls at most, and the second only while no text was given."""
        started = perf_counter()
        # Every answered call is paid, kept or not: they all add up here.
        usage = RunUsage()
        failure = VoiceFailure.FAILED
        retry_note = False
        loop = asyncio.get_running_loop()
        for attempt in range(_ATTEMPTS):
            left = deadline - self._clock.now()
            if left <= timedelta(0):
                failure = VoiceFailure.TIMED_OUT
                break
            if attempt and left < _MIN_RETRY:
                break
            prompt = build_prompt(request, retry=retry_note)
            limit = loop.time() + min(left, self._call_timeout).total_seconds()
            given = ""
            mood: VoiceMood | None = None
            try:
                async with AsyncExitStack() as stack:
                    async with asyncio.timeout_at(limit):
                        run = await stack.enter_async_context(
                            self._agent.run_stream(
                                prompt.message,
                                message_history=prompt.history,
                                model_settings=_SETTINGS,
                                usage=usage,
                            )
                        )
                    try:
                        snapshots = run.stream_response(
                            debounce_by=_DEBOUNCE
                        ).__aiter__()
                        while True:
                            async with asyncio.timeout_at(limit):
                                snapshot = await anext(snapshots, None)
                            if snapshot is None:
                                break
                            seen, text = partial_turn(snapshot.text or "")
                            if seen is not None and seen != mood:
                                mood = seen
                                yield seen
                            if text and text != given and text.startswith(given):
                                given = text
                                yield VoiceText(text)
                        if run.response.finish_reason == "content_filter":
                            await _refused(run)
                        async with asyncio.timeout_at(limit):
                            output = await run.get_output()
                        response = run.response
                    except UnexpectedModelBehavior:
                        # A refusal leaves partial text, which the run fails to read
                        # when it completes: why it ended is what counts.
                        if run.response.finish_reason == "content_filter":
                            await _refused(run)
                        raise
            except TimeoutError:
                failure = VoiceFailure.TIMED_OUT
                _log.info("pet voice call timed out")
            except ContentFilterError:
                # Sending the same again gives the same refusal.
                _log.info("pet voice refused")
                raise PetVoiceError(VoiceFailure.REFUSED) from None
            except UnexpectedModelBehavior as error:
                failure, retry_note = VoiceFailure.FAILED, True
                _log.info("pet voice answer unusable: %s", type(error).__name__)
            except _RETRYABLE as error:
                failure = VoiceFailure.FAILED
                _log.info("pet voice call failed: %s", type(error).__name__)
            except ModelAPIError as error:
                # Rejected as sent (a spent usage limit, a bad key): no retry helps.
                _log.warning("pet voice request rejected: %s", type(error).__name__)
                raise PetVoiceError(VoiceFailure.FAILED) from None
            else:
                if response.finish_reason == "length":
                    # Truncated is a failure even when the JSON is whole (IA y calidad).
                    failure = VoiceFailure.FAILED
                    _log.info("pet voice answer truncated")
                else:
                    yield VoiceReply(
                        turn=output.to_turn(),
                        model=MODEL,
                        prompt_version=PROMPT_VERSION,
                        usage=_voice_usage(usage),
                        latency_ms=round((perf_counter() - started) * 1000),
                        stop_reason=_stop_reason(response),
                    )
                    return
            if given:
                # What was shown cannot be taken back by a second call: it is the use
                # case's to replace.
                raise PetVoiceError(failure)
        raise PetVoiceError(failure)


async def _refused(run: StreamedRunResult[None, TurnOut]) -> NoReturn:
    # Declined: the same again gives the same refusal. Streamed, the capability that
    # raises it for a whole answer does not see it. The run is cancelled, or leaving it
    # would validate what the refusal left.
    _log.info("pet voice refused")
    await run.cancel()
    raise PetVoiceError(VoiceFailure.REFUSED)


def partial_turn(raw: str) -> tuple[VoiceMood | None, str]:
    """The pet's mood and text as far as the answer has been written, from its raw JSON.

    The mood is known once both of its values are whole: the emotions and the clips are
    each a set where no value starts another (the engine's tests keep it so), so a value
    that already reads as one is not the start of another. The text is what is written
    of it so far. What is not the turn yet, or not valid yet, reads as nothing.
    """
    try:
        value: object = from_json(raw, allow_partial="trailing-strings")
    except ValueError:
        return None, ""
    if not isinstance(value, dict):
        return None, ""
    fields = {str(k): v for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    text = fields.get("text")
    return _mood_of(fields), text if isinstance(text, str) else ""


def _mood_of(fields: dict[str, object]) -> VoiceMood | None:
    emotion, animation = fields.get("emotion"), fields.get("animation")
    if not (isinstance(emotion, str) and isinstance(animation, str)):
        return None
    try:
        return VoiceMood(Emotion(emotion.lower()), Animation(animation.lower()))
    except ValueError:
        return None


def _stop_reason(response: ModelResponse) -> str | None:
    details = response.provider_details or {}
    reason = details.get("finish_reason")
    return reason if isinstance(reason, str) else None


def _voice_usage(used: RunUsage) -> VoiceUsage:
    # Pydantic AI counts cached tokens inside `input_tokens`; Anthropic, and the
    # messages' columns, keep them apart.
    written = used.cache_write_tokens
    written_1h = used.cache_write_1h_tokens
    uncached = used.input_tokens - used.cache_read_tokens - written
    cost = (
        uncached * _PRICE_INPUT
        + used.output_tokens * _PRICE_OUTPUT
        + used.cache_read_tokens * _PRICE_CACHE_READ
        + written_1h * _PRICE_CACHE_WRITE_1H
        + (written - written_1h) * _PRICE_CACHE_WRITE_5M
    ) / _MILLION
    return VoiceUsage(
        input_tokens=uncached,
        output_tokens=used.output_tokens,
        cache_read_tokens=used.cache_read_tokens,
        cache_write_tokens=written,
        cost_usd=cost,
    )
