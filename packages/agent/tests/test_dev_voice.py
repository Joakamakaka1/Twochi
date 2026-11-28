"""The development voice: a valid, deterministic turn with no model and no key, for
working on the chat locally (TWO-64). It never says anything from the Ficha."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from twochi_agent.dev_voice import DevPetVoice
from twochi_application.ports import (
    ChatSetting,
    HistoryLine,
    MessageRole,
    VoiceRequest,
)
from twochi_domain.ids import CoupleId, PetId, UserId
from twochi_domain.needs import Need, NeedState
from twochi_domain.persona import render_persona
from twochi_domain.pet import Pet, read_pet
from twochi_domain.turn import EMOTION_CLIPS, MESSAGE_MAX_LENGTH

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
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


@pytest.mark.parametrize("message", ["Hola", "¿Qué tal el día?", "x" * 1000])
async def test_it_answers_a_valid_turn_the_same_way_every_time(message: str) -> None:
    voice = DevPetVoice(environment="local")

    first = await voice.reply(request(message), deadline=T0 + timedelta(seconds=25))
    again = await voice.reply(request(message), deadline=T0 + timedelta(seconds=25))

    assert first == again
    assert first.turn.animation is EMOTION_CLIPS[first.turn.emotion]
    assert 0 < len(first.turn.text) <= MESSAGE_MAX_LENGTH
    assert first.turn.proposed_actions == ()
    assert first.model == "dev"


async def test_different_messages_show_more_than_one_clip() -> None:
    voice = DevPetVoice(environment="local")
    deadline = T0 + timedelta(seconds=25)

    clips = {
        (await voice.reply(request("x" * n), deadline=deadline)).turn.animation
        for n in range(1, 13)
    }

    assert len(clips) > 1
