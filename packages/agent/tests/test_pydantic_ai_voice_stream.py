"""The real voice by parts (TWO-71), against a fake Anthropic API that streams: the
pet's mood is read from the answer while it is still being written, its text grows, and
a failure half-way is the voice's failure, never a second call over what was shown.

Same transport double as the voice's own tests: only the real `AnthropicModel` shows
what Anthropic receives.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any
from uuid import UUID

import httpx2
import pytest

from twochi_agent.pydantic_ai_voice import (
    PROMPT_VERSION,
    PydanticAiPetVoice,
    partial_turn,
)
from twochi_application.ports import (
    ChatSetting,
    HistoryLine,
    MessageRole,
    PetVoiceError,
    VoiceFailure,
    VoicePart,
    VoiceReply,
    VoiceRequest,
    VoiceState,
    VoiceText,
)
from twochi_application.testing import FixedClock
from twochi_domain.ids import CoupleId, PetId, UserId
from twochi_domain.needs import Need, NeedState
from twochi_domain.persona import render_persona
from twochi_domain.pet import Pet, read_pet
from twochi_domain.turn import Animation, Emotion

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 11, 29, 20, 30, tzinfo=UTC)
DEADLINE = T0 + timedelta(seconds=25)
ALICE = UserId(UUID(int=3))
BRUNO = UserId(UUID(int=4))
PET = Pet(
    id=PetId(UUID(int=1)),
    couple_id=CoupleId(UUID(int=2)),
    represents_user_id=ALICE,
    caretaker_user_id=BRUNO,
    name="Ali",
    model_key="placeholder",
    needs={need: NeedState(value=80.0, updated_at=T0) for need in Need},
    asleep=False,
    sick_since=None,
)
GOOD = {
    "emotion": "happy",
    "animation": "happy",
    "text": "¡Hola! ¿Me haces una tortilla?",
    "proposed_actions": [{"kind": "ask_food", "item": "tortilla"}],
}


def request(message: str = "¿Qué tal el día?") -> VoiceRequest:
    return VoiceRequest(
        pet=read_pet(PET, now=T0),
        persona=render_persona((), {}),
        history=(
            HistoryLine(MessageRole.USER, "Hola"),
            HistoryLine(MessageRole.PET, "¡Hola, Bruno!"),
        ),
        message=message,
        now=T0,
        setting=ChatSetting("Europe/Madrid", "Alice", "Bruno"),
    )


def error(status: int, kind: str) -> httpx2.Response:
    return httpx2.Response(
        status, json={"type": "error", "error": {"type": kind, "message": "nope"}}
    )


class FakeAnthropic:
    """Answers each request with the next reply in line, the last one again when the
    line runs out, and keeps every request body it got."""

    def __init__(self, *replies: httpx2.Response) -> None:
        self.replies = list(replies)
        self.bodies: list[dict[str, Any]] = []

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


def voice_on(
    api: FakeAnthropic, *, call_timeout: timedelta = timedelta(seconds=12)
) -> PydanticAiPetVoice:
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(api.handle))
    return PydanticAiPetVoice(
        "test-key",
        clock=FixedClock(T0),
        call_timeout=call_timeout,
        http_client=client,
    )


WHOLE = json.dumps(GOOD, ensure_ascii=False)
# The answer in pieces, cut where a model might: inside a value, inside the text.
PIECES = [
    WHOLE[: WHOLE.index("ppy", WHOLE.index("animation"))],
    WHOLE[
        len(WHOLE[: WHOLE.index("ppy", WHOLE.index("animation"))]) : WHOLE.index(
            "haces"
        )
    ],
    WHOLE[WHOLE.index("haces") : WHOLE.index('"proposed_actions"')],
    WHOLE[WHOLE.index('"proposed_actions"') :],
]
assert "".join(PIECES) == WHOLE


def frame(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def streamed(
    pieces: list[str] = PIECES,
    *,
    stop: str | None = "end_turn",
    details: dict[str, Any] | None = None,
    hold: asyncio.Event | None = None,
    hold_before: int = 2,
    fail_with: str | None = None,
    pause: float = 0,
) -> httpx2.Response:
    """An Anthropic streamed answer. With `hold`, it waits before piece `hold_before`
    until the event is set; with `stop` None the stream just ends, as a cut connection
    does; with `fail_with`, it ends in an error event after the pieces."""

    async def body() -> AsyncIterator[bytes]:
        yield frame(
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-sonnet-5-5",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 10, "output_tokens": 1},
                },
            },
        )
        yield frame(
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        )
        for number, piece in enumerate(pieces):
            if hold is not None and number == hold_before:
                await hold.wait()
            yield frame(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": piece},
                },
            )
        # What came is read before the end does: a stream is not read all at once.
        await asyncio.sleep(pause)
        if fail_with is not None:
            yield frame(
                "error",
                {"type": "error", "error": {"type": fail_with, "message": "nope"}},
            )
            return
        if stop is None:
            return
        yield frame("content_block_stop", {"type": "content_block_stop", "index": 0})
        yield frame(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {
                    "stop_reason": stop,
                    "stop_details": details,
                    "stop_sequence": None,
                },
                "usage": {"output_tokens": 20},
            },
        )
        yield frame("message_stop", {"type": "message_stop"})

    return httpx2.Response(
        200, headers={"content-type": "text/event-stream"}, content=body()
    )


async def parts_of(
    voice: PydanticAiPetVoice,
) -> tuple[list[VoicePart], PetVoiceError | None]:
    got: list[VoicePart] = []
    try:
        async for part in voice.stream(request(), deadline=DEADLINE):
            got.append(part)
    except PetVoiceError as failed:
        return got, failed
    return got, None


def texts(parts: list[VoicePart]) -> list[str]:
    return [part.text for part in parts if isinstance(part, VoiceText)]


def test_the_mood_is_read_once_both_its_values_are_whole() -> None:
    assert partial_turn("") == (None, "")
    assert partial_turn('{"emotion": "ha') == (None, "")
    assert partial_turn('{"emotion": "happy", "animation": "ha') == (None, "")
    assert partial_turn('{"emotion": "happy", "animation": "happy", "te') == (
        VoiceState(Emotion.HAPPY, Animation.HAPPY),
        "",
    )
    assert partial_turn(
        '{"emotion": "SAD", "animation": "Sad", "text": "Uy, qué pe'
    ) == (VoiceState(Emotion.SAD, Animation.SAD), "Uy, qué pe")


def test_what_is_not_the_turn_yet_is_read_as_nothing() -> None:
    assert partial_turn("no soy json") == (None, "")
    assert partial_turn('{"emotion": "furious", "animation": "happy"}') == (None, "")
    assert partial_turn('{"emotion": 3, "text": 4}') == (None, "")
    assert partial_turn("[1, 2") == (None, "")


async def test_the_mood_and_the_text_come_while_the_answer_is_still_being_written() -> (
    None
):
    hold = asyncio.Event()
    api = FakeAnthropic(streamed(hold=hold))
    seen: list[VoicePart] = []
    stream = voice_on(api).stream(request(), deadline=DEADLINE)

    async for part in stream:
        seen.append(part)
        if any(isinstance(p, VoiceText) for p in seen):
            break
    # The last two pieces have not been sent: the turn is not whole, and the pet
    # already has its mood and the start of its sentence.
    assert isinstance(seen[0], VoiceState)
    assert seen[0] == VoiceState(Emotion.HAPPY, Animation.HAPPY)
    assert not any(isinstance(p, VoiceReply) for p in seen)
    hold.set()
    async for part in stream:
        seen.append(part)

    *growing, last = seen
    assert isinstance(last, VoiceReply)
    grown = texts(growing)
    assert grown[-1] == GOOD["text"]
    assert all(b.startswith(a) for a, b in pairwise(grown))
    assert len(grown) >= 2


async def test_the_whole_turn_closes_the_stream_with_what_produced_it() -> None:
    api = FakeAnthropic(streamed())

    parts, failed = await parts_of(voice_on(api))

    assert failed is None
    *_, last = parts
    assert isinstance(last, VoiceReply)
    assert last.turn.text == GOOD["text"]
    assert [a.kind.value for a in last.turn.proposed_actions] == ["ask_food"]
    assert last.model == "claude-sonnet-5-5"
    assert last.prompt_version == PROMPT_VERSION
    assert last.stop_reason == "end_turn"
    assert last.usage.output_tokens == 20
    assert len(api.bodies) == 1


async def test_the_request_asks_for_a_stream_with_the_same_prompt_and_settings() -> (
    None
):
    api = FakeAnthropic(streamed())

    await parts_of(voice_on(api))

    body = api.bodies[0]
    assert body["stream"] is True
    assert body["model"] == "claude-sonnet-5-5"
    assert body["max_tokens"] == 1500
    assert body["output_config"]["effort"] == "medium"
    for absent in ("thinking", "temperature", "top_p", "top_k", "tools", "tool_choice"):
        assert absent not in body
    assert body["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}


async def test_a_truncated_answer_after_its_text_began_is_a_failure_not_a_retry() -> (
    None
):
    api = FakeAnthropic(streamed(stop="max_tokens"), streamed())

    parts, failed = await parts_of(voice_on(api))

    assert failed is not None
    assert failed.reason is VoiceFailure.FAILED
    assert texts(parts)  # what was shown stays shown: the use case replaces it
    assert not any(isinstance(p, VoiceReply) for p in parts)
    assert len(api.bodies) == 1


async def test_an_answer_truncated_before_any_text_gets_one_more_try() -> None:
    api = FakeAnthropic(streamed([], stop="max_tokens"), streamed())

    parts, failed = await parts_of(voice_on(api))

    assert failed is None
    assert isinstance(parts[-1], VoiceReply)
    assert len(api.bodies) == 2


async def test_a_busy_api_is_tried_again_while_nothing_was_shown() -> None:
    api = FakeAnthropic(error(529, "overloaded_error"), streamed())

    parts, failed = await parts_of(voice_on(api))

    assert failed is None
    assert isinstance(parts[-1], VoiceReply)
    assert len(api.bodies) == 2


async def test_an_error_in_the_middle_of_the_stream_is_a_failure_not_a_retry() -> None:
    api = FakeAnthropic(
        streamed(PIECES[:3], fail_with="overloaded_error", pause=0.2), streamed()
    )

    parts, failed = await parts_of(voice_on(api))

    assert failed is not None
    assert failed.reason is VoiceFailure.FAILED
    assert texts(parts)
    assert len(api.bodies) == 1


async def test_a_connection_cut_in_the_middle_is_the_voices_failure() -> None:
    api = FakeAnthropic(streamed(PIECES[:3], stop=None, pause=0.2), streamed())

    parts, failed = await parts_of(voice_on(api))

    assert failed is not None
    assert failed.reason is VoiceFailure.FAILED
    assert texts(parts)
    assert len(api.bodies) == 1


async def test_a_stream_that_goes_quiet_times_out_with_what_it_had_shown() -> None:
    stuck = asyncio.Event()
    api = FakeAnthropic(streamed(hold=stuck, hold_before=3))

    parts, failed = await parts_of(
        voice_on(api, call_timeout=timedelta(milliseconds=300))
    )

    assert failed is not None
    assert failed.reason is VoiceFailure.TIMED_OUT
    assert texts(parts)
    assert len(api.bodies) == 1


async def test_a_refusal_is_given_up_at_once() -> None:
    refused = streamed(
        PIECES[:1],
        stop="refusal",
        details={"type": "refusal", "category": "cyber", "explanation": "x"},
    )
    api = FakeAnthropic(refused, streamed())

    _, failed = await parts_of(voice_on(api))

    assert failed is not None
    assert failed.reason is VoiceFailure.REFUSED
    assert len(api.bodies) == 1


async def test_leaving_the_stream_half_way_ends_the_call_without_an_error() -> None:
    hold = asyncio.Event()
    api = FakeAnthropic(streamed(hold=hold, hold_before=3))
    stream = voice_on(api).stream(request(), deadline=DEADLINE)

    async for part in stream:
        if isinstance(part, VoiceText):
            break
    # The use case stops at a topic it will not show: the call is over, quietly.
    await stream.aclose()

    assert len(api.bodies) == 1
