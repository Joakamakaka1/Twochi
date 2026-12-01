"""Criterion 16 for the chat (IA y calidad, «Privacidad por construcción»): each call
gets only what the person who reads its answer may see.

Two people of one couple each talk to the pet they care for, and each has a sensitive
topic and something private said in their own chat. The prompt the real voice would
send for one never holds the other's conversation, nor any sensitive topic but the
represented person's, and that one only among the topics the pet avoids (ADR 0018).
Style samples are private to their author too: each prompt holds only the represented
person's, for the voice to imitate, never the speaker's own.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import API_URL, Couples, TestCouple
from pydantic_ai.messages import TextPart, UserPromptPart

from twochi_agent.prompt import RULES, build_prompt
from twochi_application.chat import TakeTurn, take_turn
from twochi_application.ports import VoiceRequest
from twochi_application.testing import FakeJobQueue, FakePetVoice, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_domain.ids import PetId, UserId
from twochi_domain.turn import Animation, Emotion, Turn

pytestmark = pytest.mark.anyio

T0 = datetime(2026, 11, 29, 20, 0, tzinfo=UTC)
ANSWER = Turn(Emotion.CALM, Animation.IDLE, "Vaya, cuéntame más.")
ALICES_TOPIC = "La muerte de su abuela"
BRUNOS_TOPIC = "Su despido"
ALICE_SAID = "Hoy he ido al médico por lo de mi rodilla"
BRUNO_SAID = "Estoy preocupado por el examen de conducir"
ALICES_SAMPLE = "jajaja vale, pero mañana me invitas tú"
BRUNOS_SAMPLE = "buah tío, qué fuerte lo de hoy"


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def sensitive(
    couples: Couples, couple: TestCouple, pet_id: PetId, author: UserId, topic: str
) -> None:
    await couples.admin.execute(
        "insert into app.persona_traits (couple_id, pet_id, author_user_id, "
        "perspective, category, content, idempotency_key, created_at) "
        "values ($1, $2, $3, 'self', 'sensitive', $4, $5, $6)",
        couple.id,
        pet_id,
        author,
        topic,
        str(uuid4()),
        T0 - timedelta(days=1),
    )


async def style_sample(
    couples: Couples, couple: TestCouple, pet_id: PetId, author: UserId, content: str
) -> None:
    await couples.admin.execute(
        "insert into app.style_samples (couple_id, pet_id, author_user_id, content, "
        "idempotency_key) values ($1, $2, $3, $4, $5)",
        couple.id,
        pet_id,
        author,
        content,
        str(uuid4()),
    )


async def talk(
    db: PostgresDatabase,
    couple: TestCouple,
    user: UserId,
    pet_id: PetId,
    text: str,
    *,
    at: datetime,
) -> VoiceRequest:
    """One turn of `user` with the pet; what the voice heard."""
    voice = FakePetVoice(ANSWER)
    command = TakeTurn(
        actor=couple.actor(user),
        pet_id=pet_id,
        client_message_id=str(uuid4()),
        text=text,
    )
    await take_turn(
        command, db=db, voice=voice, queue=FakeJobQueue(), clock=FixedClock(at)
    )
    return voice.requests[0]


def everything_sent(request: VoiceRequest) -> str:
    """All the text the real voice sends for this request: rules, Ficha, history,
    context and message."""
    prompt = build_prompt(request)
    texts = [RULES, prompt.message]
    for message in prompt.history:
        for part in message.parts:
            if isinstance(part, TextPart):
                texts.append(part.content)
            elif isinstance(part, UserPromptPart):
                content = part.content
                pieces = [content] if isinstance(content, str) else content
                texts.extend(piece for piece in pieces if isinstance(piece, str))
    return "\n".join(texts)


def samples_section(sent: str) -> str:
    start = sent.index("## Muestras de estilo")
    return sent[start : sent.index("</ficha>", start)]


def avoided_section(sent: str) -> str:
    start = sent.index("## Temas que evita")
    return sent[start : sent.index("</ficha>", start)]


async def test_each_persons_chat_prompt_holds_nothing_private_of_the_other(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice, bruno = couple.alice, couple.bruno
    pet_of_alice, pet_of_bruno = couple.pet_of_alice.id, couple.pet_of_bruno.id
    await sensitive(couples, couple, pet_of_alice, alice, ALICES_TOPIC)
    await sensitive(couples, couple, pet_of_bruno, bruno, BRUNOS_TOPIC)
    await style_sample(couples, couple, pet_of_alice, alice, ALICES_SAMPLE)
    await style_sample(couples, couple, pet_of_bruno, bruno, BRUNOS_SAMPLE)
    # Each says something private in their own chat first.
    await talk(db, couple, alice, pet_of_bruno, ALICE_SAID, at=T0)
    await talk(db, couple, bruno, pet_of_alice, BRUNO_SAID, at=T0)

    later = T0 + timedelta(minutes=1)
    brunos = everything_sent(
        await talk(db, couple, bruno, pet_of_alice, "¿Y tú?", at=later)
    )
    alices = everything_sent(
        await talk(db, couple, alice, pet_of_bruno, "¿Y tú?", at=later)
    )

    # Bruno talks to the pet of Alice: his own chat, her Ficha.
    assert BRUNO_SAID in brunos
    assert ALICE_SAID not in brunos
    assert BRUNOS_TOPIC not in brunos
    assert brunos.count(ALICES_TOPIC) == 1
    assert ALICES_TOPIC in avoided_section(brunos)
    assert BRUNOS_SAMPLE not in brunos
    assert brunos.count(ALICES_SAMPLE) == 1
    assert ALICES_SAMPLE in samples_section(brunos)
    # Alice talks to the pet of Bruno: the same, the other way round.
    assert ALICE_SAID in alices
    assert BRUNO_SAID not in alices
    assert ALICES_TOPIC not in alices
    assert alices.count(BRUNOS_TOPIC) == 1
    assert BRUNOS_TOPIC in avoided_section(alices)
    assert ALICES_SAMPLE not in alices
    assert alices.count(BRUNOS_SAMPLE) == 1
    assert BRUNOS_SAMPLE in samples_section(alices)
