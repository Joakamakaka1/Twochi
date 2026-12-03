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
from twochi_application.testing import (
    FakeEmbedder,
    FakeJobQueue,
    FakePetVoice,
    FixedClock,
    embedding_of,
)
from twochi_data.database import PostgresDatabase
from twochi_data.sql import vector_literal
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
    embedder: FakeEmbedder | None = None,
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
        command,
        db=db,
        voice=voice,
        queue=FakeJobQueue(),
        clock=FixedClock(at),
        embedder=embedder,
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


# Memories (TWO-75). Each person's chat holds the memories they told and those shared
# with the couple, never what the other kept private, whichever pet it is on.
ALICES_PRIVATE = "Alice esconde regalos bajo cama"
ALICES_PRIVATE_ON_THE_OTHER_PET = "Alice llora escuchando tango"
ALICES_SHARED = "Alice compartió viaje Lisboa verano"
BRUNOS_PRIVATE = "Bruno adora perro Lúa"
BRUNOS_PRIVATE_ON_THE_OTHER_PET = "Bruno teme alturas puentes"
BRUNOS_SHARED = "Bruno compartió concierto Sevilla marzo"
# What each says holds the words of every memory, in the opposite order: they are all
# near it, and no memory gets into the prompt through the message itself.
EVERY_MEMORY = " ".join(
    reversed(
        " ".join(
            (
                ALICES_PRIVATE,
                ALICES_PRIVATE_ON_THE_OTHER_PET,
                ALICES_SHARED,
                BRUNOS_PRIVATE,
                BRUNOS_PRIVATE_ON_THE_OTHER_PET,
                BRUNOS_SHARED,
            )
        ).split()
    )
)


async def memory(
    couples: Couples,
    couple: TestCouple,
    *,
    pet_id: PetId,
    speaker: UserId,
    content: str,
    visibility: str = "speaker",
) -> None:
    await couples.admin.execute(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, visibility, "
        "kind, content, content_hash, importance, embedding, embedding_model, "
        "extraction_version, created_at) "
        "values ($1, $2, $3, $4, 'fact', $5, md5($5), 5, $6::text::extensions.vector, "
        "'fake-embed', 'test', $7)",
        couple.id,
        pet_id,
        speaker,
        visibility,
        content,
        vector_literal(embedding_of(content)),
        T0 - timedelta(days=1),
    )


def recuerdos_of(request: VoiceRequest) -> str:
    """The part of the prompt the memories go in."""
    message = build_prompt(request).message
    start = message.index("<recuerdos>")
    return message[start : message.index("</recuerdos>", start)]


async def test_each_persons_chat_prompt_holds_no_private_memory_of_the_other(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create()
    alice, bruno = couple.alice, couple.bruno
    pet_of_alice, pet_of_bruno = couple.pet_of_alice.id, couple.pet_of_bruno.id
    # What each told the pet they care for, in private; what they shared with the
    # couple; and, in case a bug of the extraction or a mirror ever wrote it, a private
    # memory of each on the pet the other one cares for.
    for pet, speaker, content, visibility in (
        (pet_of_alice, bruno, BRUNOS_PRIVATE, "speaker"),
        (pet_of_bruno, alice, ALICES_PRIVATE, "speaker"),
        (pet_of_alice, alice, ALICES_SHARED, "couple"),
        (pet_of_bruno, bruno, BRUNOS_SHARED, "couple"),
        (pet_of_alice, alice, ALICES_PRIVATE_ON_THE_OTHER_PET, "speaker"),
        (pet_of_bruno, bruno, BRUNOS_PRIVATE_ON_THE_OTHER_PET, "speaker"),
    ):
        await memory(
            couples,
            couple,
            pet_id=pet,
            speaker=speaker,
            content=content,
            visibility=visibility,
        )

    # Every memory is near what each one says: the other's stay out for being theirs.
    brunos_request = await talk(
        db, couple, bruno, pet_of_alice, EVERY_MEMORY, at=T0, embedder=FakeEmbedder()
    )
    alices_request = await talk(
        db, couple, alice, pet_of_bruno, EVERY_MEMORY, at=T0, embedder=FakeEmbedder()
    )

    brunos = recuerdos_of(brunos_request)
    alices = recuerdos_of(alices_request)
    # Bruno talks to the pet of Alice: what he told it and what Alice shared.
    assert BRUNOS_PRIVATE in brunos
    assert ALICES_SHARED in brunos
    assert ALICES_PRIVATE not in everything_sent(brunos_request)
    assert ALICES_PRIVATE_ON_THE_OTHER_PET not in everything_sent(brunos_request)
    assert BRUNOS_SHARED not in brunos
    assert BRUNOS_PRIVATE_ON_THE_OTHER_PET not in brunos
    # Alice talks to the pet of Bruno: the same, the other way round.
    assert ALICES_PRIVATE in alices
    assert BRUNOS_SHARED in alices
    assert BRUNOS_PRIVATE not in everything_sent(alices_request)
    assert BRUNOS_PRIVATE_ON_THE_OTHER_PET not in everything_sent(alices_request)
    assert ALICES_SHARED not in alices
    assert ALICES_PRIVATE_ON_THE_OTHER_PET not in alices
