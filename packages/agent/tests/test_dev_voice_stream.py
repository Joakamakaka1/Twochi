"""The development voice by parts (TWO-71): the mood, then the text growing, then the
same turn the voice gives whole, so the chat can be tried locally with no key."""

from datetime import UTC, datetime, timedelta
from itertools import pairwise
from time import perf_counter
from uuid import UUID

import pytest

from twochi_agent.dev_voice import DevPetVoice
from twochi_application.ports import (
    ChatSetting,
    HistoryLine,
    MessageRole,
    VoiceRequest,
    VoiceState,
    VoiceText,
)
from twochi_domain.ids import CoupleId, PetId, UserId
from twochi_domain.needs import Need, NeedState
from twochi_domain.persona import render_persona
from twochi_domain.pet import Pet, read_pet

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
DEADLINE = T0 + timedelta(seconds=25)
PET = Pet(
    id=PetId(UUID(int=1)),
    couple_id=CoupleId(UUID(int=2)),
    represents_user_id=UserId(UUID(int=3)),
    caretaker_user_id=UserId(UUID(int=4)),
    name="Ali",
    model_key="placeholder",
    needs={need: NeedState(value=80.0, updated_at=T0) for need in Need},
    asleep=False,
    sick_since=None,
)


def request(message: str) -> VoiceRequest:
    return VoiceRequest(
        pet=read_pet(PET, now=T0),
        persona=render_persona((), {}),
        history=(HistoryLine(MessageRole.USER, "Antes"),),
        message=message,
        now=T0,
        setting=ChatSetting("Europe/Madrid", "Alice", "Bruno"),
    )


async def test_it_gives_the_mood_then_the_text_growing_then_the_same_turn() -> None:
    voice = DevPetVoice(environment="local", delay=0)
    whole = await voice.reply(request("¿Qué tal el día?"), deadline=DEADLINE)

    parts = [
        part
        async for part in voice.stream(request("¿Qué tal el día?"), deadline=DEADLINE)
    ]

    mood, *texts, last = parts
    assert mood == VoiceState(whole.turn.emotion, whole.turn.animation)
    assert len(texts) > 1
    grown = [part.text for part in texts if isinstance(part, VoiceText)]
    assert len(grown) == len(texts)
    assert all(b.startswith(a) and a != b for a, b in pairwise(grown))
    assert whole.turn.text.startswith(grown[-1])
    assert last == whole


async def test_it_waits_between_the_parts_so_a_person_sees_it_arrive() -> None:
    voice = DevPetVoice(environment="local", delay=0.05)
    started = perf_counter()
    arrived: list[float] = []

    async for _ in voice.stream(request("Hola"), deadline=DEADLINE):
        arrived.append(perf_counter() - started)

    # The mood does not come with the first breath, and the text takes its time.
    assert arrived[0] >= 0.04
    assert arrived[-1] - arrived[0] >= 0.1
