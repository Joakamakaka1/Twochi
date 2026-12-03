"""The turn by Server-Sent Events (TWO-71) on the mounted API: the wire format, the
order of the events, the heartbeat and what a failure half-way looks like.

The app is called as ASGI, with its own `receive` and `send`, because the test client
holds a response until it is whole: only a call like this sees a chunk leave while the
pet is still answering, and a client that goes away half-way.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable, MutableMapping
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any

import jwt
import pytest
from conftest import API_URL, Couples, TestCouple
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm

from twochi_agent.dev_voice import DevPetVoice
from twochi_api.app import create_app
from twochi_api.auth import TokenVerifier
from twochi_application.ports import PetVoice
from twochi_application.testing import FakePetVoice, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_domain.turn import Animation, Emotion, Turn

pytestmark = pytest.mark.anyio

type Message = MutableMapping[str, Any]

ISSUER = "https://example-project.supabase.co/auth/v1"
AUDIENCE = "authenticated"
KID = "test-key"
SIGNING_KEY = ec.generate_private_key(ec.SECP256R1())
NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)
HELLO = Turn(
    Emotion.HAPPY,
    Animation.HAPPY,
    "¡Hola! ¿Me has traído tortilla? Llevo todo el día esperándote con mucha hambre",
)


def public_jwk() -> jwt.PyJWK:
    jwk = json.loads(ECAlgorithm.to_jwk(SIGNING_KEY.public_key()))
    jwk.update(kid=KID, alg="ES256", use="sig")
    return jwt.PyJWK(jwk)


def token_of(couple: TestCouple, user: uuid.UUID) -> str:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": str(user),
        "couple_id": str(couple.id),
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "aal": "aal2",
        "role": "authenticated",
    }
    return jwt.encode(claims, SIGNING_KEY, algorithm="ES256", headers={"kid": KID})


def say(key: str = "m-1") -> dict[str, str]:
    return {"client_message_id": key, "text": "Hola, ¿qué tal?"}


class Call:
    """One request to the app, with the messages it sends kept in order and a way to
    hang up on it."""

    def __init__(self, app: Any, scope: Message, body: bytes) -> None:
        self.sent: asyncio.Queue[Message] = asyncio.Queue()
        self._hung_up = asyncio.Event()
        self._body = body
        self.task = asyncio.create_task(app(scope, self._receive, self._send))

    async def _receive(self) -> Message:
        if self._body:
            body, self._body = self._body, b""
            return {"type": "http.request", "body": body, "more_body": False}
        await self._hung_up.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message: Message) -> None:
        await self.sent.put(message)

    def hang_up(self) -> None:
        self._hung_up.set()

    async def start(self) -> Message:
        return await asyncio.wait_for(self.sent.get(), timeout=10)

    async def chunk(self) -> bytes:
        message = await asyncio.wait_for(self.sent.get(), timeout=10)
        assert message["type"] == "http.response.body", message
        return bytes(message.get("body", b""))

    async def frames(self) -> AsyncIterator[str]:
        """Each frame of the stream as text, until the response ends."""
        pending = ""
        while True:
            message = await asyncio.wait_for(self.sent.get(), timeout=10)
            pending += bytes(message.get("body", b"")).decode("utf-8")
            while "\n\n" in pending:
                frame, pending = pending.split("\n\n", 1)
                yield frame
            if not message.get("more_body", False):
                return


def scope_of(
    path: str, auth: str, *, accept: str = "text/event-stream", method: str = "POST"
) -> Message:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"test"),
            (b"content-type", b"application/json"),
            (b"accept", accept.encode()),
            (b"x-twochi-auth", auth.encode()),
        ],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
    }


def app_for(voice: PetVoice | None, *, heartbeat: float = 10.0) -> Any:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    return create_app(
        verifier,
        db=PostgresDatabase(API_URL, require_tls=False),
        clock=FixedClock(NOW),
        voice=voice,
        stream_heartbeat=heartbeat,
    )


def talk(app: Any, auth: str, pet_id: object, key: str = "m-1", **kw: str) -> Call:
    body = json.dumps(say(key)).encode()
    return Call(app, scope_of(f"/api/pets/{pet_id}/turns", auth, **kw), body)


def events_of(frames: list[str]) -> list[tuple[str, Any]]:
    """The named events of a stream, with their data read; comments are left out."""
    found: list[tuple[str, Any]] = []
    for frame in frames:
        lines = frame.split("\n")
        name = next((ln[7:] for ln in lines if ln.startswith("event: ")), None)
        data = "\n".join(ln[6:] for ln in lines if ln.startswith("data: "))
        if name is not None:
            found.append((name, json.loads(data)))
    return found


async def poll(check: Callable[[], Any], *, seconds: float = 10) -> Any:
    deadline = asyncio.get_running_loop().time() + seconds
    while True:
        value = await check()
        if value or asyncio.get_running_loop().time() > deadline:
            return value
        await asyncio.sleep(0.05)


async def test_the_events_come_in_order_and_the_end_is_the_json_turn(
    couples: Couples,
) -> None:
    couple = await couples.create()
    app = app_for(FakePetVoice(HELLO))
    call = talk(app, token_of(couple, couple.bruno), couple.pet_of_alice.id)

    start = await call.start()
    frames = [frame async for frame in call.frames()]

    assert start["status"] == 200
    headers = {k.decode(): v.decode() for k, v in start["headers"]}
    assert headers["content-type"].startswith("text/event-stream")
    assert headers["cache-control"] == "no-cache"
    assert headers["x-accel-buffering"] == "no"
    events = events_of(frames)
    names = [name for name, _ in events]
    assert names[0] == "estado"
    assert set(names[1:-1]) == {"texto"}
    assert len(names) >= 3
    assert names[-1] == "fin"
    assert events[0][1] == {"emotion": "happy", "animation": "happy"}
    texts = [data["text"] for name, data in events if name == "texto"]
    assert all(b.startswith(a) for a, b in pairwise(texts))
    assert HELLO.text.startswith(texts[-1])
    # The end is the turn as the JSON route gives it.
    assert events[-1][1] == {
        "emotion": "happy",
        "animation": "happy",
        "text": HELLO.text,
        "proposed_actions": [],
        "mode": "normal",
        "fallback": False,
    }


async def test_the_connection_opens_before_the_pet_has_said_anything(
    couples: Couples,
) -> None:
    couple = await couples.create()
    gate = asyncio.Event()
    voice = FakePetVoice(HELLO, gate=gate)
    app = app_for(voice)
    call = talk(app, token_of(couple, couple.bruno), couple.pet_of_alice.id)

    start = await call.start()
    first = await call.chunk()

    # The voice has not answered: what left is only the open connection, a comment.
    assert start["status"] == 200
    assert first.startswith(b":")
    assert not gate.is_set()
    voice.release()
    assert [name for name, _ in events_of([f async for f in call.frames()])][
        -1
    ] == "fin"


async def test_a_heartbeat_keeps_the_line_alive_while_the_pet_thinks(
    couples: Couples,
) -> None:
    couple = await couples.create()
    app = app_for(DevPetVoice(environment="local", delay=0.25), heartbeat=0.05)
    call = talk(app, token_of(couple, couple.bruno), couple.pet_of_alice.id)

    await call.start()
    frames = [frame async for frame in call.frames()]

    pings = [frame for frame in frames if frame.startswith(": ping")]
    assert len(pings) >= 3
    assert [name for name, _ in events_of(frames)][-1] == "fin"


async def test_a_failure_half_way_is_a_replacement_event_not_a_server_error(
    couples: Couples,
) -> None:
    couple = await couples.create()
    app = app_for(FakePetVoice(HELLO, break_after=4))
    call = talk(app, token_of(couple, couple.bruno), couple.pet_of_alice.id)

    start = await call.start()
    events = events_of([frame async for frame in call.frames()])

    assert start["status"] == 200
    assert [name for name, _ in events] == ["estado", "texto", "reemplazo"]
    replaced = events[-1][1]
    assert replaced["fallback"] is True
    assert replaced["proposed_actions"] == []
    assert replaced["text"] not in HELLO.text
    # Not kept as good: the message it answers is a failed one, and the pet's own is
    # the fixed phrase, not what was half said.
    kept = await couples.admin.fetch(
        "select role, status, content from app.messages where couple_id = $1 "
        "order by id",
        couple.id,
    )
    assert [(row["role"], row["status"]) for row in kept] == [
        ("user", "failed"),
        ("pet", None),
    ]
    assert kept[-1]["content"] == replaced["text"]


async def test_a_turn_that_was_left_by_its_client_is_still_kept(
    couples: Couples,
) -> None:
    couple = await couples.create()
    auth = token_of(couple, couple.bruno)
    app = app_for(DevPetVoice(environment="local", delay=0.1))
    call = talk(app, auth, couple.pet_of_alice.id, key="gone-1")
    await call.start()
    await call.chunk()

    call.hang_up()
    await asyncio.wait_for(call.task, timeout=10)

    async def answered() -> bool:
        rows = await couples.admin.fetch(
            "select role from app.messages where couple_id = $1 and role = 'pet'",
            couple.id,
        )
        return bool(rows)

    assert await poll(answered)
    kept = await couples.admin.fetch(
        "select status from app.messages where couple_id = $1 and role = 'user'",
        couple.id,
    )
    assert [row["status"] for row in kept] == ["done"]


@pytest.mark.parametrize(
    ("who", "status", "code"),
    [("alice", 404, "not_found")],
)
async def test_what_goes_wrong_before_the_stream_is_a_problem_not_a_stream(
    couples: Couples, who: str, status: int, code: str
) -> None:
    couple = await couples.create()
    # Alice has the mirror of her own pet since TWO-70: it is another couple's Alice who
    # has no chat with it.
    stranger = await couples.create()
    app = app_for(FakePetVoice(HELLO))
    call = talk(app, token_of(stranger, getattr(stranger, who)), couple.pet_of_alice.id)

    start = await call.start()
    body = json.loads(b"".join([await call.chunk()]))

    assert start["status"] == status
    headers = {k.decode(): v.decode() for k, v in start["headers"]}
    assert headers["content-type"] == "application/problem+json"
    assert body["code"] == code


async def test_a_message_in_flight_is_a_409_problem_whatever_the_client_accepts(
    couples: Couples,
) -> None:
    couple = await couples.create()
    await couples.admin.execute(
        "with conversation as ("
        "  insert into app.conversations (couple_id, pet_id, user_id, mode, "
        "    started_at, last_message_at) "
        "  values ($1, $2, $3, 'normal', $4, $4) returning id"
        ") insert into app.messages (couple_id, conversation_id, user_id, role, "
        "  content, status, client_message_id, created_at) "
        "select $1, id, $3, 'user', 'Hola, ¿qué tal?', 'pending', 'm-1', $4 "
        "from conversation",
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
        NOW,
    )
    app = app_for(FakePetVoice(HELLO))

    call = talk(app, token_of(couple, couple.bruno), couple.pet_of_alice.id)
    start = await call.start()

    assert start["status"] == 409


async def test_a_chat_without_a_voice_is_a_503_problem_for_a_stream_too(
    couples: Couples,
) -> None:
    couple = await couples.create()
    call = talk(app_for(None), token_of(couple, couple.bruno), couple.pet_of_alice.id)

    start = await call.start()

    assert start["status"] == 503


async def test_without_asking_for_a_stream_the_turn_is_json_as_ever(
    couples: Couples,
) -> None:
    couple = await couples.create()
    app = app_for(FakePetVoice(HELLO))
    call = talk(
        app,
        token_of(couple, couple.bruno),
        couple.pet_of_alice.id,
        accept="application/json",
    )

    start = await call.start()
    body = json.loads(await call.chunk())

    headers = {k.decode(): v.decode() for k, v in start["headers"]}
    assert headers["content-type"] == "application/json"
    assert body["text"] == HELLO.text
    assert body["mode"] == "normal"
