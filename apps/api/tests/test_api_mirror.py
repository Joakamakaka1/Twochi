"""The mirror (TWO-70) on the mounted API, with local Supabase behind it.

The mode is not in the request: the server reads it from the caller's place on the pet.
The person a pet represents talks to it in `mirror` and never gets a button; its history
and its marks are its own, and nobody else reads them, the partner included.
"""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from conftest import API_URL, Couples, TestCouple
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jwt.algorithms import ECAlgorithm

from twochi_api.app import create_app
from twochi_api.auth import TokenVerifier
from twochi_application.testing import FakePetVoice, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_domain.catalog import FoodKey
from twochi_domain.needs import Need
from twochi_domain.turn import ActionKind, Animation, Emotion, ProposedAction, Turn

ISSUER = "https://example-project.supabase.co/auth/v1"
AUDIENCE = "authenticated"
KID = "test-key"
SIGNING_KEY = ec.generate_private_key(ec.SECP256R1())
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
HELLO = Turn(Emotion.HAPPY, Animation.HAPPY, "¡Hola! Tú pagas la cena, que lo sé.")
ASKS = Turn(
    Emotion.HAPPY,
    Animation.HAPPY,
    "¿Me haces tortilla?",
    (ProposedAction(ActionKind.ASK_FOOD, FoodKey.TORTILLA),),
)


def public_jwk() -> jwt.PyJWK:
    jwk = json.loads(ECAlgorithm.to_jwk(SIGNING_KEY.public_key()))
    jwk.update(kid=KID, alg="ES256", use="sig")
    return jwt.PyJWK(jwk)


def token_of(
    couple: TestCouple, user: uuid.UUID, *, couple_id: uuid.UUID | None = None
) -> str:
    """A token of `user`; with `couple_id`, one that names another couple."""
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": str(user),
        "couple_id": str(couple_id or couple.id),
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "aal": "aal2",
        "role": "authenticated",
    }
    return jwt.encode(claims, SIGNING_KEY, algorithm="ES256", headers={"kid": KID})


_OPEN: list[TestClient] = []


@pytest.fixture(autouse=True)
def _close_clients() -> Iterator[None]:
    yield
    while _OPEN:
        _OPEN.pop().__exit__(None, None, None)


def client_with(turn: Turn = HELLO) -> TestClient:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(
        verifier,
        db=PostgresDatabase(API_URL, require_tls=False),
        clock=FixedClock(NOW),
        voice=FakePetVoice(turn),
    )
    # Entered, so every request of a test runs on one event loop, as the connection
    # pool needs; the fixture below leaves it when the test is over.
    client = TestClient(app, raise_server_exceptions=False).__enter__()
    _OPEN.append(client)
    return client


def talk(
    client: TestClient, auth: str, pet: object, key: str = "m-1", **headers: str
) -> Any:
    return client.post(
        f"/api/pets/{pet}/turns",
        json={"client_message_id": key, "text": "Hola, ¿qué tal?"},
        headers={"X-Twochi-Auth": auth, **headers},
    )


def history(client: TestClient, auth: str, pet: object) -> Any:
    return client.get(f"/api/pets/{pet}/messages", headers={"X-Twochi-Auth": auth})


def mark(client: TestClient, auth: str, message: object, body: object) -> Any:
    return client.post(
        f"/api/messages/{message}/feedback", json=body, headers={"X-Twochi-Auth": auth}
    )


def answer_of(client: TestClient, auth: str, pet: object) -> int:
    messages = history(client, auth, pet).json()["messages"]
    return next(m["id"] for m in reversed(messages) if m["role"] == "pet")


@pytest.mark.anyio
async def test_the_person_a_pet_represents_talks_to_it_in_mirror_with_no_buttons(
    couples: Couples,
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=NOW)
    client = client_with(ASKS)

    response = talk(client, token_of(couple, couple.alice), couple.pet_of_alice.id)

    assert response.status_code == 200
    assert response.json() == {
        "emotion": "happy",
        "animation": "happy",
        "text": ASKS.text,
        "proposed_actions": [],
        "mode": "mirror",
        "fallback": False,
    }
    # The caretaker, with the same voice, gets its button and the normal mode.
    cared = talk(client, token_of(couple, couple.bruno), couple.pet_of_alice.id, "m-2")
    assert cared.json()["mode"] == "normal"
    assert cared.json()["proposed_actions"] == [
        {"action": "feed", "item_key": "tortilla"}
    ]
    events = await couples.admin.fetch(
        "select 1 from app.pet_events where couple_id = $1", couple.id
    )
    assert events == []


@pytest.mark.anyio
async def test_the_mirror_streams_with_its_mode_and_no_buttons(
    couples: Couples,
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=NOW)

    response = talk(
        client_with(ASKS),
        token_of(couple, couple.alice),
        couple.pet_of_alice.id,
        Accept="text/event-stream",
    )

    assert response.status_code == 200
    assert "event: fin" in response.text
    assert '"mode":"mirror"' in response.text
    assert '"proposed_actions":[]' in response.text


@pytest.mark.anyio
async def test_each_history_is_the_callers_own(couples: Couples) -> None:
    couple = await couples.create()
    client = client_with()
    alice, bruno = (token_of(couple, user) for user in (couple.alice, couple.bruno))
    pet = couple.pet_of_alice.id
    talk(client, alice, pet, "m-1")
    talk(client, bruno, pet, "m-2")
    talk(client, alice, couple.pet_of_bruno.id, "m-3")

    for auth, target in (
        (alice, pet),
        (bruno, pet),
        (alice, couple.pet_of_bruno.id),
    ):
        listed = history(client, auth, target)
        assert listed.status_code == 200
        assert [m["role"] for m in listed.json()["messages"]] == ["user", "pet"]
    # Neither history holds the other's: three people-and-pet chats, three rows.
    modes = await couples.admin.fetch(
        "select mode, user_id, pet_id from app.conversations where couple_id = $1",
        couple.id,
    )
    assert {(r["mode"], r["user_id"], r["pet_id"]) for r in modes} == {
        ("mirror", couple.alice, couple.pet_of_alice.id),
        ("normal", couple.bruno, couple.pet_of_alice.id),
        ("normal", couple.alice, couple.pet_of_bruno.id),
    }


@pytest.mark.anyio
async def test_not_me_in_the_mirror_is_stored_as_the_mirrors(couples: Couples) -> None:
    couple = await couples.create()
    client = client_with()
    alice = token_of(couple, couple.alice)
    pet = couple.pet_of_alice.id
    talk(client, alice, pet)
    answer = answer_of(client, alice, pet)

    marked = mark(
        client, alice, answer, {"verdict": "not_me", "note": "Yo no diría cena"}
    )

    assert marked.status_code == 200
    assert marked.json() == {
        "message_id": answer,
        "verdict": "not_me",
        "note": "Yo no diría cena",
    }
    stored = await couples.admin.fetch(
        "select source, user_id from app.feedback where couple_id = $1", couple.id
    )
    assert [(r["source"], r["user_id"]) for r in stored] == [("mirror", couple.alice)]
    shown = history(client, alice, pet).json()["messages"][-1]
    assert shown["feedback"] == {"verdict": "not_me", "note": "Yo no diría cena"}


@pytest.mark.anyio
async def test_the_partner_gets_nothing_of_the_persons_mirror(couples: Couples) -> None:
    couple = await couples.create()
    client = client_with()
    alice, bruno = (token_of(couple, user) for user in (couple.alice, couple.bruno))
    pet = couple.pet_of_alice.id
    talk(client, alice, pet, "m-1")
    answer = answer_of(client, alice, pet)
    mark(client, alice, answer, {"verdict": "not_me"})

    assert history(client, bruno, pet).json()["messages"] == []
    found = client.get(
        f"/api/pets/{pet}/messages/m-1", headers={"X-Twochi-Auth": bruno}
    )
    assert found.status_code == 404
    refused = mark(client, bruno, answer, {"verdict": "love_it"})
    assert refused.status_code == 404
    assert refused.json()["code"] == "not_found"
    stored = await couples.admin.fetch(
        "select user_id, verdict from app.feedback where couple_id = $1", couple.id
    )
    assert [(r["user_id"], r["verdict"]) for r in stored] == [(couple.alice, "not_me")]


@pytest.mark.anyio
async def test_a_second_couple_gets_a_404_everywhere_even_with_a_mixed_token(
    couples: Couples,
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    client = client_with()
    pet = ours.pet_of_alice.id
    talk(client, token_of(ours, ours.alice), pet, "m-1")
    answer = answer_of(client, token_of(ours, ours.alice), pet)
    mixes = [
        token_of(theirs, theirs.alice),
        token_of(theirs, theirs.bruno),
        # The person of one couple with the couple of the other in their token.
        token_of(theirs, theirs.alice, couple_id=ours.id),
        token_of(ours, ours.alice, couple_id=theirs.id),
        token_of(theirs, theirs.bruno, couple_id=ours.id),
    ]

    for auth in mixes:
        responses = [
            talk(client, auth, pet, "m-9"),
            history(client, auth, pet),
            client.get(
                f"/api/pets/{pet}/messages/m-1", headers={"X-Twochi-Auth": auth}
            ),
            mark(client, auth, answer, {"verdict": "not_me"}),
        ]
        assert [r.status_code for r in responses] == [404, 404, 404, 404]
    # The mixed token of Alice on the other couple's pet is nobody's mirror either.
    other = theirs.pet_of_alice.id
    assert (
        talk(client, token_of(ours, ours.alice, couple_id=theirs.id), other).status_code
        == 404
    )
    ids = [ours.id, theirs.id]
    feedback = await couples.admin.fetch(
        "select 1 from app.feedback where couple_id = any($1)", ids
    )
    assert feedback == []
    left = await couples.admin.fetch(
        "select couple_id, user_id from app.conversations where couple_id = any($1)",
        ids,
    )
    assert [(r["couple_id"], r["user_id"]) for r in left] == [(ours.id, ours.alice)]
