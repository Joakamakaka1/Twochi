"""The mounted API with a fixed signing key: auth at the edge, the error shape and
the responses, with local Supabase behind the routes that read the game."""

import json
import uuid
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import jwt
import pytest
from conftest import API_URL, Couples, TestCouple
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jwt.algorithms import ECAlgorithm

from twochi_api.app import create_app
from twochi_api.auth import TokenVerifier
from twochi_application.ports import PetVoice
from twochi_application.testing import FakePetVoice, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_domain.catalog import FoodKey
from twochi_domain.needs import Need
from twochi_domain.turn import ActionKind, Animation, Emotion, ProposedAction, Turn

ISSUER = "https://example-project.supabase.co/auth/v1"
AUDIENCE = "authenticated"
KID = "test-key"
USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")

SIGNING_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())


def public_jwk() -> jwt.PyJWK:
    jwk = json.loads(ECAlgorithm.to_jwk(SIGNING_KEY.public_key()))
    jwk.update(kid=KID, alg="ES256", use="sig")
    return jwt.PyJWK(jwk)


def token(
    *,
    key: ec.EllipticCurvePrivateKey = SIGNING_KEY,
    expires_in: timedelta = timedelta(minutes=5),
    drop: tuple[str, ...] = (),
    **overrides: Any,
) -> str:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": str(USER_ID),
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + expires_in,
        "aal": "aal2",
        "role": "authenticated",
    }
    claims.update(overrides)
    for claim in drop:
        del claims[claim]
    return jwt.encode(claims, key, algorithm="ES256", headers={"kid": KID})


NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)


def app_with(
    lookup: Callable[[str], jwt.PyJWK],
    *,
    database_url: str | None = API_URL,
    voice: PetVoice | None = None,
) -> TestClient:
    verifier = TokenVerifier(issuer=ISSUER, audience=AUDIENCE, signing_key=lookup)
    database = PostgresDatabase(database_url, require_tls=False)
    app = create_app(
        verifier,
        db=database,
        clock=FixedClock(NOW),
        voice=voice,
    )
    # Unexpected errors must still answer with a problem, so they are not re-raised.
    client = TestClient(app, raise_server_exceptions=False)
    DATABASES[id(client)] = database
    return client


# The database of each client, so that a test that uses the client as a context manager
# closes its connection with it instead of leaving it to the garbage collector: a suite
# that runs fast enough would otherwise fill the connections of the local database.
DATABASES: dict[int, PostgresDatabase] = {}


def close_database(client: TestClient) -> None:
    database = DATABASES.pop(id(client), None)
    if database is not None and client.portal is not None:
        client.portal.call(database.close)


@pytest.fixture
def client() -> TestClient:
    return app_with(lambda _token: public_jwk())


def ping(client: TestClient, auth: str | None) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.post("/api/pings", json={"nonce": "n-1"}, headers=headers)


def test_health_needs_no_token(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ping_returns_the_user_from_the_token_and_the_nonce(client: TestClient) -> None:
    response = ping(client, token())
    assert response.status_code == 200
    assert response.json() == {"user_id": str(USER_ID), "nonce": "n-1"}


def test_bearer_prefix_is_accepted(client: TestClient) -> None:
    assert ping(client, f"Bearer {token()}").status_code == 200


@pytest.mark.parametrize(
    "auth",
    [
        None,
        "",
        "not-a-jwt",
        token(key=OTHER_KEY),
        token(expires_in=timedelta(minutes=-1)),
        token(iss="https://someone-else.supabase.co/auth/v1"),
        token(aud="anon"),
        token(sub="not-a-uuid"),
        token(drop=("exp",)),
        token(drop=("iat",)),
        token(drop=("sub",)),
        jwt.encode({"sub": str(USER_ID)}, "a-shared-secret-of-32-bytes-long!", "HS256"),
    ],
    ids=[
        "missing",
        "empty",
        "garbage",
        "bad-signature",
        "expired",
        "wrong-issuer",
        "wrong-audience",
        "bad-subject",
        "no-exp",
        "no-iat",
        "no-sub",
        "hs256",
    ],
)
def test_rejects_unauthenticated_requests(client: TestClient, auth: str | None) -> None:
    response = ping(client, auth)
    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "unauthenticated"


def test_authorization_header_is_not_read(client: TestClient) -> None:
    # CloudFront signs the origin request in Authorization; the JWT travels apart.
    response = client.post(
        "/api/pings",
        json={"nonce": "n-1"},
        headers={"Authorization": f"Bearer {token()}"},
    )
    assert response.status_code == 401


def test_rejects_tokens_without_second_factor(client: TestClient) -> None:
    response = ping(client, token(aal="aal1"))
    assert response.status_code == 403
    assert response.json()["code"] == "mfa_required"


def test_invalid_body_is_a_problem(client: TestClient) -> None:
    response = client.post(
        "/api/pings", json={"nonce": ""}, headers={"X-Twochi-Auth": token()}
    )
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_request"


def test_unknown_route_is_a_problem(client: TestClient) -> None:
    response = client.get("/api/nothing-here")
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_rejects_tokens_without_aal_claim(client: TestClient) -> None:
    response = ping(client, token(drop=("aal",)))
    assert response.status_code == 403
    assert response.json()["code"] == "mfa_required"


def test_tolerates_a_token_issued_a_moment_ahead_of_our_clock(
    client: TestClient,
) -> None:
    ahead = datetime.now(UTC) + timedelta(seconds=2)
    assert ping(client, token(iat=ahead)).status_code == 200


def test_unknown_key_id_is_unauthenticated() -> None:
    def lookup(_token: str) -> jwt.PyJWK:
        raise jwt.PyJWKClientError("Unable to find a signing key that matches")

    response = ping(app_with(lookup), token())
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


@pytest.mark.parametrize(
    "failure",
    [
        jwt.PyJWKClientConnectionError("JWKS endpoint unreachable"),
        jwt.PyJWKSetError("The JWKS endpoint did not return any usable keys"),
        json.JSONDecodeError("Expecting value", "<html>", 0),
    ],
    ids=["unreachable", "no-usable-keys", "not-json"],
)
def test_broken_key_set_is_unavailable_not_unauthenticated(
    failure: Exception,
) -> None:
    def lookup(_token: str) -> jwt.PyJWK:
        raise failure

    response = ping(app_with(lookup), token())
    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "auth_unavailable"


def test_unexpected_error_is_a_problem_without_details() -> None:
    def lookup(_token: str) -> jwt.PyJWK:
        raise RuntimeError("secret internals")

    response = ping(app_with(lookup), token())
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "internal_error"
    assert "secret internals" not in response.text


# Casa. The client is a context manager: one event loop for the database connection.


@pytest.fixture
def game() -> Iterator[TestClient]:
    with app_with(lambda _token: public_jwk()) as client:
        yield client
        close_database(client)


def home(client: TestClient, auth: str | None) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.get("/api/homes/me", headers=headers)


def token_of(couple: TestCouple, user: uuid.UUID, **overrides: Any) -> str:
    return token(sub=str(user), couple_id=str(couple.id), **overrides)


@pytest.mark.anyio
async def test_home_returns_the_pet_the_caller_cares_for(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW - timedelta(hours=1))

    response = home(game, token_of(couple, couple.bruno))

    assert response.status_code == 200
    pet = response.json()["pet"]
    assert pet["id"] == str(couple.pet_of_alice.id)
    assert pet["name"] == "Ali"
    assert pet["model_key"] == "placeholder"
    assert pet["asleep"] is False
    assert pet["mood"] == "happy"
    assert set(pet["needs"]) == {"hunger", "energy", "hygiene", "fun", "affection"}
    assert pet["needs"]["hunger"] == {
        "value": 74.0,
        "updated_at": "2026-11-22T12:00:00Z",
        "rate_per_hour": -6.0,
    }


@pytest.mark.anyio
async def test_home_has_no_pet_until_both_people_arrive(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(with_pets=False)

    response = home(game, token_of(couple, couple.bruno))

    assert response.status_code == 200
    assert response.json() == {
        "pet": None,
        "streak": {
            "current": 0,
            "best": 0,
            "today": "both_missing",
            "ended": 0,
            "to_beat": 0,
        },
        "chat_available": False,
    }


def test_home_needs_a_token(game: TestClient) -> None:
    response = home(game, None)

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


def test_home_needs_the_second_factor(game: TestClient) -> None:
    response = home(game, token(aal="aal1"))

    assert response.status_code == 403
    assert response.json()["code"] == "mfa_required"


def test_home_without_a_database_is_a_problem_not_a_crash() -> None:
    unreachable = "postgresql://twochi_api:x@127.0.0.1:1/postgres"
    with app_with(lambda _token: public_jwk(), database_url=unreachable) as client:
        response = home(client, token())

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "database_unavailable"


def test_home_without_a_configured_database_is_unavailable() -> None:
    with app_with(lambda _token: public_jwk(), database_url=None) as client:
        response = home(client, token())

    assert response.status_code == 503
    assert response.json()["code"] == "database_unavailable"


@pytest.mark.anyio
async def test_home_never_shows_another_couples_pet(
    couples: Couples, game: TestClient
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    # Our caretaker's id with the other couple's claim: RLS hides our pet from it.
    forged_mix = token(sub=str(ours.bruno), couple_id=str(theirs.id))

    response = home(game, forged_mix)

    assert response.status_code == 200
    assert response.json() == {
        "pet": None,
        "streak": {
            "current": 0,
            "best": 0,
            "today": "both_missing",
            "ended": 0,
            "to_beat": 0,
        },
        "chat_available": False,
    }


def collections_of(paths: Iterable[str]) -> set[str]:
    """The first segment after /api of each path: the collection it names."""
    return {path.split("/")[2] for path in paths if path.startswith("/api/")}


def test_every_api_collection_is_a_plural_noun() -> None:
    # CODING_STANDARDS, «Nombres»: routes under /api use plural nouns. A caller's own
    # view is `/api/<collection>/me`; health predates the rule.
    singular_allowed = {"health"}
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    paths: dict[str, object] = app.openapi()["paths"]

    collections = collections_of(paths)
    singular = {c for c in collections if not c.endswith("s")} - singular_allowed

    assert {
        "homes",
        "pets",
        "tastes",
        "personas",
        "persona-traits",
        "style-samples",
    } <= collections
    assert {"/api/pets/{pet_id}/turns", "/api/pets/{pet_id}/messages"} <= set(paths)
    assert singular == set()


def test_the_plural_rule_catches_a_singular_collection() -> None:
    collections = collections_of(["/api/homes/me", "/api/home"])

    assert {c for c in collections if not c.endswith("s")} == {"home"}


# Care actions.


def care(client: TestClient, auth: str | None, pet_id: object, body: object) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.post(f"/api/pets/{pet_id}/care-actions", json=body, headers=headers)


def feed(key: str = "tap-1", item: str = "pizza") -> dict[str, str]:
    return {"action": "feed", "idempotency_key": key, "item_key": item}


@pytest.mark.anyio
async def test_care_action_applies_and_returns_the_pet(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 50}, updated_at=NOW)

    response = care(
        game, token_of(couple, couple.bruno), couple.pet_of_alice.id, feed()
    )

    assert response.status_code == 200
    body = response.json()
    assert body["applied"] is True
    assert body["rejection"] is None
    assert body["deltas"] == {"hunger": 30.0}
    assert body["reaction"] == {"item_key": "pizza", "affinity": 0}
    assert body["sickness"] is None
    assert body["pet"]["id"] == str(couple.pet_of_alice.id)
    assert body["pet"]["needs"]["hunger"] == {
        "value": 80.0,
        "updated_at": "2026-11-22T12:00:00Z",
        "rate_per_hour": -6.0,
    }
    assert set(body["pet"]) == {"id", "name", "model_key", "asleep", "mood", "needs"}


@pytest.mark.anyio
async def test_a_refused_care_action_is_a_200_with_its_reason(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)

    # Alice is the person this pet represents: she does not care for it.
    response = care(
        game, token_of(couple, couple.alice), couple.pet_of_alice.id, feed()
    )

    assert response.status_code == 200
    body = response.json()
    assert body["applied"] is False
    assert body["rejection"] == "not_caretaker"
    assert body["deltas"] == {}
    assert body["reaction"] is None
    assert body["sickness"] is None
    assert body["pet"]["needs"]["hunger"]["value"] == 80.0


@pytest.mark.anyio
async def test_another_couples_pet_is_a_404_problem(
    couples: Couples, game: TestClient
) -> None:
    ours = await couples.create(updated_at=NOW)
    theirs = await couples.create(updated_at=NOW)

    response = care(game, token_of(ours, ours.bruno), theirs.pet_of_alice.id, feed())

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "not_found"


@pytest.mark.parametrize(
    ("pet_id", "body"),
    [
        (USER_ID, {"action": "dance", "idempotency_key": "k"}),
        (USER_ID, {"action": "feed"}),
        (USER_ID, {"action": "feed", "idempotency_key": ""}),
        (USER_ID, {"action": "feed", "idempotency_key": "k" * 65}),
        (USER_ID, {"action": "feed", "idempotency_key": "nul\u0000"}),
        ("not-a-uuid", {"action": "feed", "idempotency_key": "k"}),
    ],
    ids=[
        "unknown-action",
        "no-key",
        "empty-key",
        "long-key",
        "nul-in-key",
        "bad-pet-id",
    ],
)
def test_an_invalid_care_action_is_a_422_problem(
    game: TestClient, pet_id: object, body: object
) -> None:
    response = care(game, token(), pet_id, body)

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_request"


def test_a_care_action_needs_a_token(game: TestClient) -> None:
    response = care(game, None, USER_ID, feed())

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


def test_a_care_action_needs_the_second_factor(game: TestClient) -> None:
    response = care(game, token(aal="aal1"), USER_ID, feed())

    assert response.status_code == 403
    assert response.json()["code"] == "mfa_required"


@pytest.mark.anyio
async def test_a_key_reused_for_another_action_is_a_422_problem(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)
    auth = token_of(couple, couple.bruno)
    pet = couple.pet_of_alice.id
    care(game, auth, pet, feed("reused"))

    response = care(game, auth, pet, {"action": "bathe", "idempotency_key": "reused"})

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "idempotency_key_reused"


@pytest.mark.parametrize(
    "body",
    [
        {"action": "feed", "idempotency_key": "k", "item_key": "caviar"},
        {"action": "feed", "idempotency_key": "k", "item_key": "ball"},
        {"action": "play", "idempotency_key": "k", "item_key": "pizza"},
        {"action": "feed", "idempotency_key": "k"},
        {"action": "play", "idempotency_key": "k", "item_key": None},
        {"action": "bathe", "idempotency_key": "k", "item_key": "pizza"},
        {"action": "feed", "idempotency_key": "k", "item_key": 7},
    ],
    ids=[
        "unknown",
        "an-activity-to-eat",
        "a-food-to-play",
        "feed-without-item",
        "play-without-item",
        "an-item-to-bathe",
        "not-a-key",
    ],
)
def test_an_item_that_does_not_fit_the_action_is_its_own_422_problem(
    game: TestClient, body: object
) -> None:
    response = care(game, token(), USER_ID, body)

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_item"


@pytest.mark.anyio
async def test_a_care_action_says_when_the_pet_fell_sick(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(
        needs_of_alices_pet=dict.fromkeys(Need, 19), updated_at=NOW
    )

    response = care(
        game, token_of(couple, couple.bruno), couple.pet_of_alice.id, feed()
    )

    assert response.status_code == 200
    assert response.json()["sickness"] == "fell_sick"


def test_the_contract_names_every_item_of_the_catalogue() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    schemas: dict[str, Any] = app.openapi()["components"]["schemas"]

    # Foods and activities apart, so the front's trays are typed by their kind.
    assert schemas["FoodKey"]["enum"] == [
        "tortilla",
        "paella",
        "pizza",
        "burger",
        "sushi",
        "pasta",
        "tacos",
        "salad",
        "broccoli",
        "strawberries",
        "ice_cream",
        "chocolate",
    ]
    assert schemas["ActivityKey"]["enum"] == [
        "ball",
        "video_games",
        "dance",
        "reading",
        "drawing",
        "puzzle",
    ]
    item_key = (
        {"$ref": "#/components/schemas/FoodKey"},
        {"$ref": "#/components/schemas/ActivityKey"},
    )
    for where in (schemas["CareActionIn"], schemas["ReactionOut"]):
        refs = [
            kind for kind in where["properties"]["item_key"]["anyOf"] if "$ref" in kind
        ]
        assert tuple(refs) == item_key
    assert schemas["Affinity"]["enum"] == [-2, -1, 0, 1, 2]
    assert schemas["SicknessChange"]["enum"] == ["fell_sick", "healed"]


# Tastes: each person rates the pet that represents them (ADR 0015).


def my_tastes(client: TestClient, auth: str | None) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.get("/api/tastes/me", headers=headers)


def rate(client: TestClient, auth: str | None, item: object, body: object) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.put(f"/api/tastes/me/{item}", json=body, headers=headers)


@pytest.mark.anyio
async def test_tastes_list_only_what_the_caller_rated_for_their_own_pet(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice = token_of(couple, couple.alice)

    rated = rate(game, alice, "pizza", {"affinity": 2})
    rate(game, alice, "ball", {"affinity": -2})
    rate(game, alice, "pizza", {"affinity": 1})

    assert rated.status_code == 200
    assert rated.json() == {"item_key": "pizza", "affinity": 2}
    response = my_tastes(game, alice)
    assert response.status_code == 200
    assert response.json() == {
        "pet_id": str(couple.pet_of_alice.id),
        "tastes": {"pizza": 1, "ball": -2},
    }


@pytest.mark.anyio
async def test_the_caretaker_never_reads_the_tastes_of_the_pet_they_care_for(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    rate(game, token_of(couple, couple.alice), "sushi", {"affinity": 2})

    # Bruno cares for Alice's pet: his `me` is his own pet, with nothing rated.
    response = my_tastes(game, token_of(couple, couple.bruno))

    assert response.json() == {"pet_id": str(couple.pet_of_bruno.id), "tastes": {}}


def test_no_route_reads_the_tastes_of_a_pet_by_its_id() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    paths: dict[str, Any] = app.openapi()["paths"]

    # Only the caller's own: no pet id, no other person, in any route about tastes.
    tastes = {path for path in paths if "taste" in path}
    assert tastes == {"/api/tastes/me", "/api/tastes/me/{item_key}"}
    assert set(paths["/api/tastes/me/{item_key}"]) == {"put"}


@pytest.mark.anyio
async def test_tastes_have_no_pet_until_both_people_arrive(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(with_pets=False)
    alice = token_of(couple, couple.alice)

    listed = my_tastes(game, alice)
    rated = rate(game, alice, "pizza", {"affinity": 2})

    assert listed.json() == {"pet_id": None, "tastes": {}}
    assert rated.status_code == 409
    assert rated.headers["content-type"] == "application/problem+json"
    assert rated.json()["code"] == "no_pet_yet"


@pytest.mark.parametrize("item", ["caviar", "PIZZA", "pizza%20", "1"])
def test_rating_an_unknown_item_is_an_invalid_item(game: TestClient, item: str) -> None:
    response = rate(game, token(), item, {"affinity": 1})

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_item"


@pytest.mark.parametrize(
    "body",
    [
        {"affinity": 3},
        {"affinity": -3},
        {"affinity": "2"},
        {"affinity": 1.5},
        {"affinity": True},
        {},
    ],
    ids=["above", "below", "text", "fraction", "boolean", "missing"],
)
def test_an_affinity_out_of_range_is_a_422_problem(
    game: TestClient, body: object
) -> None:
    response = rate(game, token(), "pizza", body)

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_request"


def rate_pizza(client: TestClient, auth: str | None) -> Any:
    return rate(client, auth, "pizza", {"affinity": 1})


TASTE_ROUTES = pytest.mark.parametrize(
    "call", [my_tastes, rate_pizza], ids=["get", "put"]
)


@TASTE_ROUTES
def test_tastes_need_a_token(game: TestClient, call: Callable[..., Any]) -> None:
    response = call(game, None)

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


@TASTE_ROUTES
def test_tastes_need_the_second_factor(
    game: TestClient, call: Callable[..., Any]
) -> None:
    response = call(game, token(aal="aal1"))

    assert response.status_code == 403
    assert response.json()["code"] == "mfa_required"


def test_the_tastes_contract_names_the_catalogue() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    schemas: dict[str, Any] = app.openapi()["components"]["schemas"]

    item_key = [
        {"$ref": "#/components/schemas/FoodKey"},
        {"$ref": "#/components/schemas/ActivityKey"},
    ]
    assert schemas["TasteOut"]["properties"]["item_key"]["anyOf"] == item_key
    assert schemas["TasteIn"]["properties"]["affinity"] == {
        "$ref": "#/components/schemas/Affinity"
    }
    assert schemas["TastesOut"]["required"] == ["pet_id", "tastes"]
    # The map's keys are the catalogue's: as an enum for JSON Schema, and as one
    # optional property per item, which is what the generated client types.
    tastes = schemas["TastesOut"]["properties"]["tastes"]
    assert tastes["propertyNames"] == {"anyOf": item_key}
    catalogue = [*schemas["FoodKey"]["enum"], *schemas["ActivityKey"]["enum"]]
    assert tastes["properties"] == {
        key: {"$ref": "#/components/schemas/Affinity"} for key in catalogue
    }
    assert tastes["additionalProperties"] is False
    assert "required" not in tastes


# Gustos descubiertos: Casa shows the caretaker what they saw, never the tastes.


@pytest.mark.anyio
async def test_home_brings_the_tastes_discovered_with_the_pet(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)

    response = home(game, token_of(couple, couple.bruno))

    # What each item discovers is the use case's job (test_get_home.py).
    assert response.json()["pet"]["discovered"] == {}


def test_the_home_contract_names_the_catalogue_in_the_tastes_discovered() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    schemas: dict[str, Any] = app.openapi()["components"]["schemas"]

    pet = schemas["HomeOut"]["properties"]["pet"]["anyOf"][0]["$ref"].split("/")[-1]
    assert "discovered" in schemas[pet]["required"]
    discovered = schemas[pet]["properties"]["discovered"]
    assert discovered["additionalProperties"] is False
    catalogue = [*schemas["FoodKey"]["enum"], *schemas["ActivityKey"]["enum"]]
    assert discovered["properties"] == {
        key: {"$ref": "#/components/schemas/Affinity"} for key in catalogue
    }
    # The care response's pet is the same as ever: its reaction is what discovers.
    assert "discovered" not in schemas["PetOut"]["properties"]


# The Ficha: «Cómo soy yo» and «Cómo te veo» (spec TWO-60). Who may change what is the
# use cases' job (test_persona.py); here, the contract and the problems.


def my_persona(client: TestClient, auth: str | None) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.get("/api/personas/me", headers=headers)


def add_trait(
    client: TestClient, auth: str | None, pet_id: object, body: object
) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.post(f"/api/pets/{pet_id}/persona-traits", json=body, headers=headers)


def change_trait(
    client: TestClient, auth: str | None, trait_id: object, body: object
) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.patch(f"/api/persona-traits/{trait_id}", json=body, headers=headers)


def delete_trait(client: TestClient, auth: str | None, trait_id: object) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.delete(f"/api/persona-traits/{trait_id}", headers=headers)


ALL_CATEGORIES = [
    "likes",
    "dislikes",
    "quirks",
    "sayings",
    "routines",
    "inside_jokes",
    "reactions",
    "sensitive",
]
PARTNER_CATEGORIES = [c for c in ALL_CATEGORIES if c != "sensitive"]

# What the Ficha holds for style samples and what it asks for (TWO-63).
SAMPLE_LIMITS = {
    "style_sample_max_length": 300,
    "style_sample_max_count": 20,
    "style_samples_recommended": 10,
    "own_traits_recommended": 5,
}


def trait_body(
    content: str = "Odia el cilantro", category: str = "likes", key: str | None = None
) -> dict[str, str]:
    return {
        "category": category,
        "content": content,
        "idempotency_key": key or str(uuid.uuid4()),
    }


@pytest.mark.anyio
async def test_a_trait_added_shows_in_both_peoples_ficha(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice, bruno = token_of(couple, couple.alice), token_of(couple, couple.bruno)

    added = add_trait(
        game, alice, couple.pet_of_alice.id, trait_body("  Canta en la ducha  ")
    )

    assert added.status_code == 201
    trait = added.json()
    assert set(trait) == {
        "id",
        "category",
        "perspective",
        "content",
        "is_active",
        "created_at",
        "action",
    }
    assert trait["content"] == "Canta en la ducha"
    assert trait["perspective"] == "self"
    assert trait["is_active"] is True
    assert trait["created_at"] == "2026-11-22T12:00:00Z"
    # What each person may do with it is the server's call: Alice wrote it, Bruno reads.
    assert trait["action"] == "edit"
    assert my_persona(game, alice).json() == {
        "about_me": {
            "pet_id": str(couple.pet_of_alice.id),
            "traits": [trait],
            "add_categories": ALL_CATEGORIES,
        },
        "about_partner": {
            "pet_id": str(couple.pet_of_bruno.id),
            "traits": [],
            "add_categories": PARTNER_CATEGORIES,
        },
        "trait_max_length": 200,
        "style_samples": [],
        **SAMPLE_LIMITS,
    }
    assert my_persona(game, bruno).json() == {
        "about_me": {
            "pet_id": str(couple.pet_of_bruno.id),
            "traits": [],
            "add_categories": ALL_CATEGORIES,
        },
        "about_partner": {
            "pet_id": str(couple.pet_of_alice.id),
            "traits": [trait | {"action": "read"}],
            "add_categories": PARTNER_CATEGORIES,
        },
        "trait_max_length": 200,
        "style_samples": [],
        **SAMPLE_LIMITS,
    }


@pytest.mark.anyio
async def test_a_sensitive_topic_never_reaches_the_partner(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice, bruno = token_of(couple, couple.alice), token_of(couple, couple.bruno)
    sensitive = add_trait(
        game, alice, couple.pet_of_alice.id, trait_body("Su abuela", "sensitive")
    ).json()

    alices = my_persona(game, alice).json()
    brunos = my_persona(game, bruno).json()

    assert alices["about_me"]["traits"] == [sensitive]
    assert brunos["about_partner"]["traits"] == []
    assert "Su abuela" not in json.dumps(brunos)
    edit = change_trait(game, bruno, sensitive["id"], {"content": "Otra cosa"})
    assert edit.status_code == 404
    assert edit.json()["code"] == "not_found"
    assert delete_trait(game, bruno, sensitive["id"]).status_code == 404


@pytest.mark.anyio
async def test_the_author_edits_and_deletes_and_the_represented_person_switches(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice, bruno = token_of(couple, couple.alice), token_of(couple, couple.bruno)
    # Bruno writes how he sees Alice.
    trait = add_trait(game, bruno, couple.pet_of_alice.id, trait_body()).json()
    assert trait["perspective"] == "partner"

    edited = change_trait(game, bruno, trait["id"], {"content": "Ama el cilantro"})
    switched = change_trait(game, alice, trait["id"], {"is_active": False})

    assert edited.status_code == 200
    assert edited.json()["content"] == "Ama el cilantro"
    assert switched.status_code == 200
    assert switched.json()["is_active"] is False
    assert edited.json()["action"] == "edit"
    assert switched.json()["action"] == "switch"
    seen_by_bruno = my_persona(game, bruno).json()["about_partner"]["traits"]
    assert [each["is_active"] for each in seen_by_bruno] == [False]

    deleted = delete_trait(game, bruno, trait["id"])

    assert deleted.status_code == 204
    assert my_persona(game, alice).json()["about_me"]["traits"] == []


@pytest.mark.anyio
async def test_a_change_the_caller_may_not_make_is_a_403_problem(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice = token_of(couple, couple.alice)
    trait = add_trait(
        game, token_of(couple, couple.bruno), couple.pet_of_alice.id, trait_body()
    ).json()

    responses = [
        change_trait(game, alice, trait["id"], {"content": "No es verdad"}),
        delete_trait(game, alice, trait["id"]),
    ]

    for response in responses:
        assert response.status_code == 403
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["code"] == "trait_change_refused"


@pytest.mark.anyio
async def test_a_sensitive_topic_about_the_partner_is_a_422_problem(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()

    response = add_trait(
        game,
        token_of(couple, couple.alice),
        couple.pet_of_bruno.id,
        trait_body(category="sensitive"),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "category_not_allowed"


@pytest.mark.anyio
async def test_the_same_key_adds_one_trait_and_another_trait_with_it_is_refused(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice = token_of(couple, couple.alice)
    pet = couple.pet_of_alice.id

    first = add_trait(game, alice, pet, trait_body(key="tap-1"))
    retried = add_trait(game, alice, pet, trait_body(key="tap-1"))
    reused = add_trait(game, alice, pet, trait_body(category="quirks", key="tap-1"))

    assert retried.json() == first.json()
    assert reused.status_code == 422
    assert reused.json()["code"] == "idempotency_key_reused"
    assert len(my_persona(game, alice).json()["about_me"]["traits"]) == 1


@pytest.mark.anyio
async def test_another_couples_pet_and_traits_are_404_problems(
    couples: Couples, game: TestClient
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    their_trait = add_trait(
        game, token_of(theirs, theirs.bruno), theirs.pet_of_alice.id, trait_body()
    ).json()
    ours_bruno = token_of(ours, ours.bruno)

    responses = [
        add_trait(game, ours_bruno, theirs.pet_of_alice.id, trait_body()),
        change_trait(game, ours_bruno, their_trait["id"], {"content": "x"}),
        delete_trait(game, ours_bruno, their_trait["id"]),
    ]

    assert [r.status_code for r in responses] == [404, 404, 404]
    assert {r.json()["code"] for r in responses} == {"not_found"}


@pytest.mark.anyio
async def test_the_ficha_has_no_pets_until_both_people_arrive(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(with_pets=False)

    response = my_persona(game, token_of(couple, couple.alice))

    assert response.json() == {
        "about_me": {"pet_id": None, "traits": [], "add_categories": None},
        "about_partner": {"pet_id": None, "traits": [], "add_categories": None},
        "trait_max_length": 200,
        "style_samples": [],
        **SAMPLE_LIMITS,
    }


@pytest.mark.parametrize(
    "body",
    [
        {"category": "likes", "content": "", "idempotency_key": "k"},
        {"category": "likes", "content": "   ", "idempotency_key": "k"},
        {"category": "likes", "content": "x" * 201, "idempotency_key": "k"},
        {"category": "likes", "content": "una\nlinea", "idempotency_key": "k"},
        {"category": "likes", "content": "nul\u0000", "idempotency_key": "k"},
        {"category": "secrets", "content": "x", "idempotency_key": "k"},
        {"category": "likes", "content": "x"},
        {"category": "likes", "content": "x", "idempotency_key": "nul\u0000"},
    ],
    ids=[
        "empty",
        "blank",
        "long",
        "newline",
        "nul",
        "unknown-category",
        "no-key",
        "bad-key",
    ],
)
def test_an_invalid_trait_is_a_422_problem(game: TestClient, body: object) -> None:
    response = add_trait(game, token(), USER_ID, body)

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_request"


# Characters that would make a trait look empty, split or reversed in the Ficha: C1
# controls, zero-width marks, direction controls and the Unicode line separators.
HIDDEN_CHARACTERS = pytest.mark.parametrize(
    "content",
    [
        "a\u0085b",
        "a\u009fb",
        "\u200b",
        "a\u200db",
        "a\u200fb",
        "a\u202ab",
        "abc\u202e",
        "a\u2066b",
        "a\u2069b",
        "a\u2028b",
        "a\u2029b",
    ],
    ids=[
        "c1-nel",
        "c1-last",
        "zero-width-space",
        "zero-width-joiner",
        "rtl-mark",
        "ltr-embedding",
        "rtl-override",
        "ltr-isolate",
        "pop-isolate",
        "line-separator",
        "paragraph-separator",
    ],
)


@HIDDEN_CHARACTERS
def test_a_trait_with_hidden_characters_is_a_422_problem(
    game: TestClient, content: str
) -> None:
    added = add_trait(game, token(), USER_ID, trait_body(content))
    changed = change_trait(game, token(), USER_ID, {"content": content})

    for response in (added, changed):
        assert response.status_code == 422
        assert response.json()["code"] == "invalid_request"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"content": "x", "is_active": False},
        {"content": ""},
        {"is_active": "false"},
        {"content": None},
    ],
    ids=["nothing", "both", "empty", "text-boolean", "null"],
)
def test_a_change_names_one_valid_field(game: TestClient, body: object) -> None:
    response = change_trait(game, token(), USER_ID, body)

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def get_persona_route(client: TestClient, auth: str | None) -> Any:
    return my_persona(client, auth)


def post_trait(client: TestClient, auth: str | None) -> Any:
    return add_trait(client, auth, USER_ID, trait_body())


def patch_trait(client: TestClient, auth: str | None) -> Any:
    return change_trait(client, auth, USER_ID, {"is_active": True})


def delete_trait_route(client: TestClient, auth: str | None) -> Any:
    return delete_trait(client, auth, USER_ID)


PERSONA_ROUTES = pytest.mark.parametrize(
    "call",
    [get_persona_route, post_trait, patch_trait, delete_trait_route],
    ids=["get", "post", "patch", "delete"],
)


@PERSONA_ROUTES
def test_the_ficha_needs_a_token(game: TestClient, call: Callable[..., Any]) -> None:
    response = call(game, None)

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


@PERSONA_ROUTES
def test_the_ficha_needs_the_second_factor(
    game: TestClient, call: Callable[..., Any]
) -> None:
    response = call(game, token(aal="aal1"))

    assert response.status_code == 403
    assert response.json()["code"] == "mfa_required"


def test_the_ficha_contract_names_the_categories_and_perspectives() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    schemas: dict[str, Any] = app.openapi()["components"]["schemas"]

    assert schemas["TraitCategory"]["enum"] == [
        "likes",
        "dislikes",
        "quirks",
        "sayings",
        "routines",
        "inside_jokes",
        "reactions",
        "sensitive",
    ]
    assert schemas["Perspective"]["enum"] == ["self", "partner"]
    assert schemas["TraitAction"]["enum"] == ["edit", "switch", "read"]
    assert schemas["PersonaOut"]["required"] == [
        "about_me",
        "about_partner",
        "trait_max_length",
        "style_samples",
        "style_sample_max_length",
        "style_sample_max_count",
        "own_traits_recommended",
        "style_samples_recommended",
    ]
    assert schemas["StyleSampleOut"]["required"] == ["id", "content", "created_at"]
    assert "action" in schemas["TraitOut"]["required"]
    assert "add_categories" in schemas["PersonaSideOut"]["required"]


# The chat (TWO-64): one turn in JSON and the open conversation's messages.

HELLO = Turn(Emotion.HAPPY, Animation.HAPPY, "¡Hola! ¿Me has traído tortilla?")


@pytest.fixture
def chat() -> Iterator[TestClient]:
    with app_with(lambda _token: public_jwk(), voice=FakePetVoice(HELLO)) as client:
        yield client
        close_database(client)


def talk(client: TestClient, auth: str | None, pet_id: object, body: object) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.post(f"/api/pets/{pet_id}/turns", json=body, headers=headers)


def open_messages(client: TestClient, auth: str | None, pet_id: object) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.get(f"/api/pets/{pet_id}/messages", headers=headers)


def say(text: str = "Hola, ¿qué tal?", key: str = "m-1") -> dict[str, str]:
    return {"client_message_id": key, "text": text}


@pytest.mark.anyio
async def test_a_turn_answers_with_the_pets_turn_and_the_mode(
    couples: Couples, chat: TestClient
) -> None:
    couple = await couples.create()

    response = talk(chat, token_of(couple, couple.bruno), couple.pet_of_alice.id, say())

    assert response.status_code == 200
    assert response.json() == {
        "emotion": "happy",
        "animation": "happy",
        "text": HELLO.text,
        "proposed_actions": [],
        "mode": "normal",
        "fallback": False,
    }


@pytest.mark.anyio
async def test_the_proposals_come_back_as_buttons_ready_for_the_care_route(
    couples: Couples,
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 40}, updated_at=NOW)
    asks = Turn(
        Emotion.HAPPY,
        Animation.HAPPY,
        "¿Me haces tortilla?",
        (
            ProposedAction(ActionKind.ASK_FOOD, FoodKey.TORTILLA),
            ProposedAction(ActionKind.ASK_BATH),
        ),
    )
    with app_with(lambda _token: public_jwk(), voice=FakePetVoice(asks)) as client:
        auth = token_of(couple, couple.bruno)
        response = talk(client, auth, couple.pet_of_alice.id, say())

        assert response.status_code == 200
        buttons = response.json()["proposed_actions"]
        assert buttons == [
            {"action": "feed", "item_key": "tortilla"},
            {"action": "bathe", "item_key": None},
        ]
        # Each one is the body of the care route, plus the key of the tap.
        tapped = client.post(
            f"/api/pets/{couple.pet_of_alice.id}/care-actions",
            json={**buttons[0], "idempotency_key": "tap-1"},
            headers={"X-Twochi-Auth": auth},
        )
        assert tapped.status_code == 200
        assert tapped.json()["applied"] is True
        assert tapped.json()["reaction"]["item_key"] == "tortilla"


@pytest.mark.anyio
async def test_the_open_conversation_lists_its_messages(
    couples: Couples, chat: TestClient
) -> None:
    couple = await couples.create()
    auth = token_of(couple, couple.bruno)
    talk(chat, auth, couple.pet_of_alice.id, say("  Hola  "))

    response = open_messages(chat, auth, couple.pet_of_alice.id)

    assert response.status_code == 200
    assert response.json()["message_max_length"] == 1000
    listed = response.json()["messages"]
    assert [(m["role"], m["text"], m["status"]) for m in listed] == [
        ("user", "Hola", "done"),
        ("pet", HELLO.text, None),
    ]
    assert listed[1]["animation"] == "happy"
    assert listed[1]["emotion"] == "happy"
    assert set(listed[0]) == {
        "id",
        "role",
        "text",
        "status",
        "emotion",
        "animation",
        "feedback",
        "proposed_actions",
        "created_at",
    }
    assert listed[1]["proposed_actions"] == []


@pytest.mark.anyio
async def test_only_the_people_of_the_pet_have_the_chat_and_the_rest_get_a_404(
    couples: Couples, chat: TestClient
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    pet = ours.pet_of_alice.id

    # Alice has the mirror (TWO-70, apps/api/tests/test_api_mirror.py).
    for auth in (token_of(theirs, theirs.alice), token_of(theirs, theirs.bruno)):
        for response in (talk(chat, auth, pet, say()), open_messages(chat, auth, pet)):
            assert response.status_code == 404
            assert response.json()["code"] == "not_found"


@pytest.mark.anyio
async def test_a_message_still_in_flight_is_a_409_problem(
    couples: Couples, chat: TestClient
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

    response = talk(chat, token_of(couple, couple.bruno), couple.pet_of_alice.id, say())

    assert response.status_code == 409
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "turn_in_progress"


@pytest.mark.anyio
async def test_a_key_reused_for_another_text_is_a_422_problem(
    couples: Couples, chat: TestClient
) -> None:
    couple = await couples.create()
    auth = token_of(couple, couple.bruno)
    talk(chat, auth, couple.pet_of_alice.id, say("Hola"))

    response = talk(chat, auth, couple.pet_of_alice.id, say("Adiós"))

    assert response.status_code == 422
    assert response.json()["code"] == "idempotency_key_reused"


def test_a_message_over_a_thousand_characters_is_its_own_problem(
    chat: TestClient,
) -> None:
    response = talk(chat, token(), USER_ID, say("a" * 1001))

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "message_too_long"


@pytest.mark.parametrize(
    "body",
    [
        say(""),
        say("   "),
        say("Hola\x00"),
        say("Hola\u200b"),
        say("Hola\u202e"),
        say("Hola\x1b"),
        # Inside: at the end, strip() would take it as space before the pattern looks.
        say("Ho\x85la"),
        say(key="no spaces"),
        {"text": "Hola"},
        {"client_message_id": "m-1"},
    ],
    ids=[
        "empty",
        "blank",
        "nul",
        "zero-width",
        "direction",
        "c0",
        "c1",
        "bad-key",
        "no-key",
        "no-text",
    ],
)
def test_an_invalid_turn_is_a_422_problem(chat: TestClient, body: object) -> None:
    response = talk(chat, token(), USER_ID, body)

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def test_without_a_voice_the_chat_is_unavailable(game: TestClient) -> None:
    response = talk(game, token(), USER_ID, say())

    assert response.status_code == 503
    assert response.json()["code"] == "chat_unavailable"


def post_turn(client: TestClient, auth: str | None) -> Any:
    return talk(client, auth, USER_ID, say())


def get_messages(client: TestClient, auth: str | None) -> Any:
    return open_messages(client, auth, USER_ID)


CHAT_ROUTES = pytest.mark.parametrize(
    "call", [post_turn, get_messages], ids=["turns", "messages"]
)


@CHAT_ROUTES
def test_the_chat_needs_a_token(chat: TestClient, call: Callable[..., Any]) -> None:
    response = call(chat, None)

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


@CHAT_ROUTES
def test_the_chat_needs_the_second_factor(
    chat: TestClient, call: Callable[..., Any]
) -> None:
    response = call(chat, token(aal="aal1"))

    assert response.status_code == 403
    assert response.json()["code"] == "mfa_required"


def test_the_turn_contract_names_the_emotions_and_the_clips() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    schemas: dict[str, Any] = app.openapi()["components"]["schemas"]

    assert schemas["Emotion"]["enum"] == [e.value for e in Emotion]
    assert schemas["Animation"]["enum"] == [
        "idle",
        "happy",
        "sad",
        "eat",
        "sleep",
        "angry",
        "surprised",
    ]
    assert schemas["TurnOut"]["required"][:4] == [
        "emotion",
        "animation",
        "text",
        "proposed_actions",
    ]
    assert schemas["TurnIn"]["properties"]["text"] == {
        "$ref": "#/components/schemas/MessageText"
    }
    assert schemas["MessageText"]["maxLength"] == 1000


def test_no_route_returns_the_rendered_ficha() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    document = json.dumps(app.openapi())

    assert "rendered" not in document
    assert "persona_version" not in document


@pytest.mark.anyio
async def test_casa_says_whether_the_chat_answers(
    couples: Couples, chat: TestClient, game: TestClient
) -> None:
    couple = await couples.create()
    auth = token_of(couple, couple.bruno)

    assert home(chat, auth).json()["chat_available"] is True
    assert home(game, auth).json()["chat_available"] is False


@pytest.mark.anyio
async def test_a_message_of_exactly_a_thousand_characters_goes_through(
    couples: Couples, chat: TestClient
) -> None:
    couple = await couples.create()
    # 998 + the line break + "b": exactly 1000 once trimmed.
    text = "  " + "a" * 998 + "\nb  "

    response = talk(
        chat, token_of(couple, couple.bruno), couple.pet_of_alice.id, say(text)
    )

    assert response.status_code == 200


# Style samples (TWO-63): only their author ever sees them; the use cases decide who may
# add and delete (test_persona.py), here the contract and the problems.


def add_sample(
    client: TestClient, auth: str | None, pet_id: object, body: object
) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.post(f"/api/pets/{pet_id}/style-samples", json=body, headers=headers)


def delete_sample(client: TestClient, auth: str | None, sample_id: object) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.delete(f"/api/style-samples/{sample_id}", headers=headers)


def sample_body(
    content: str = "jajaja vale, pero tú pagas", key: str | None = None
) -> dict[str, str]:
    return {"content": content, "idempotency_key": key or str(uuid.uuid4())}


@pytest.mark.anyio
async def test_a_style_sample_shows_only_in_its_authors_ficha(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice, bruno = token_of(couple, couple.alice), token_of(couple, couple.bruno)

    added = add_sample(game, alice, couple.pet_of_alice.id, sample_body("  me muero  "))

    assert added.status_code == 201
    sample = added.json()
    assert set(sample) == {"id", "content", "created_at"}
    assert sample["content"] == "me muero"
    assert sample["created_at"] == "2026-11-22T12:00:00Z"
    assert my_persona(game, alice).json()["style_samples"] == [sample]
    brunos = my_persona(game, bruno).json()
    assert brunos["style_samples"] == []
    assert "me muero" not in json.dumps(brunos)


@pytest.mark.anyio
async def test_a_style_sample_keeps_the_joiners_of_its_emoji(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    shrug = "\U0001f937\u200d\u2640\ufe0f pues vale"

    added = add_sample(
        game, token_of(couple, couple.alice), couple.pet_of_alice.id, sample_body(shrug)
    )

    assert added.status_code == 201
    assert added.json()["content"] == shrug


@pytest.mark.anyio
async def test_the_author_deletes_a_style_sample_and_again_changes_nothing(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice = token_of(couple, couple.alice)
    sample = add_sample(game, alice, couple.pet_of_alice.id, sample_body()).json()

    first = delete_sample(game, alice, sample["id"])
    again = delete_sample(game, alice, sample["id"])

    assert (first.status_code, again.status_code) == (204, 204)
    assert my_persona(game, alice).json()["style_samples"] == []


@pytest.mark.anyio
async def test_samples_on_the_pet_one_cares_for_or_of_someone_else_are_404_problems(
    couples: Couples, game: TestClient
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    alice, bruno = token_of(ours, ours.alice), token_of(ours, ours.bruno)
    sample = add_sample(game, alice, ours.pet_of_alice.id, sample_body()).json()
    stranger = token_of(theirs, theirs.alice)

    responses = [
        add_sample(game, bruno, ours.pet_of_alice.id, sample_body()),
        add_sample(game, stranger, ours.pet_of_alice.id, sample_body()),
        delete_sample(game, bruno, sample["id"]),
        delete_sample(game, stranger, sample["id"]),
    ]

    assert [r.status_code for r in responses] == [404, 404, 404, 404]
    assert {r.json()["code"] for r in responses} == {"not_found"}
    assert my_persona(game, alice).json()["style_samples"] == [sample]


@pytest.mark.anyio
async def test_the_same_key_adds_one_sample_and_other_words_with_it_are_refused(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice = token_of(couple, couple.alice)
    pet = couple.pet_of_alice.id

    first = add_sample(game, alice, pet, sample_body(key="tap-1"))
    retried = add_sample(game, alice, pet, sample_body(key="tap-1"))
    reused = add_sample(game, alice, pet, sample_body("otra cosa", key="tap-1"))

    assert retried.json() == first.json()
    assert reused.status_code == 422
    assert reused.json()["code"] == "idempotency_key_reused"


@pytest.mark.anyio
async def test_a_sample_past_the_cap_is_a_422_problem(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice = token_of(couple, couple.alice)
    pet = couple.pet_of_alice.id
    for n in range(20):
        assert (
            add_sample(game, alice, pet, sample_body(f"mensaje {n}")).status_code == 201
        )

    response = add_sample(game, alice, pet, sample_body("uno más"))

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "style_samples_full"


@pytest.mark.anyio
async def test_a_trait_past_the_cap_is_a_422_problem(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice = token_of(couple, couple.alice)
    pet = couple.pet_of_alice.id
    added = [add_trait(game, alice, pet, trait_body(f"rasgo {n}")) for n in range(50)]
    assert [response.status_code for response in added] == [201] * 50

    response = add_trait(game, alice, pet, trait_body("uno más"))

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "traits_full"
    # Deleting one makes room.
    assert delete_trait(game, alice, added[0].json()["id"]).status_code == 204
    assert add_trait(game, alice, pet, trait_body("uno más")).status_code == 201
    assert add_trait(game, alice, pet, trait_body("otro")).status_code == 422


def test_the_openapi_documents_the_problems_of_adding_a_trait() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    paths: dict[str, Any] = app.openapi()["paths"]

    refused = paths["/api/pets/{pet_id}/persona-traits"]["post"]["responses"]["422"]

    assert list(refused["content"]) == ["application/problem+json"]
    schema = refused["content"]["application/problem+json"]["schema"]
    assert schema["required"] == ["type", "title", "status", "code"]
    assert "traits_full" in schema["properties"]["code"]["enum"]


@pytest.mark.parametrize(
    "body",
    [
        {"content": "", "idempotency_key": "k"},
        {"content": "   ", "idempotency_key": "k"},
        {"content": "x" * 301, "idempotency_key": "k"},
        {"content": "una\nlinea", "idempotency_key": "k"},
        {"content": "nul\u0000", "idempotency_key": "k"},
        {"content": "\u200d", "idempotency_key": "k"},
        {"content": " \u200d \u200d ", "idempotency_key": "k"},
        {"content": "x"},
        {"content": "x", "idempotency_key": "nul\u0000"},
    ],
    ids=[
        "empty",
        "blank",
        "long",
        "newline",
        "nul",
        "only-a-joiner",
        "only-joiners",
        "no-key",
        "bad-key",
    ],
)
def test_an_invalid_style_sample_is_a_422_problem(
    game: TestClient, body: object
) -> None:
    response = add_sample(game, token(), USER_ID, body)

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_request"


@pytest.mark.parametrize(
    "content",
    ["a\u0085b", "\u200b", "a\u200cb", "a\u200fb", "abc\u202e", "a\u2066b", "a\u2028b"],
    ids=[
        "c1-nel",
        "zero-width-space",
        "zero-width-non-joiner",
        "rtl-mark",
        "rtl-override",
        "ltr-isolate",
        "line-separator",
    ],
)
def test_a_style_sample_with_hidden_characters_is_a_422_problem(
    game: TestClient, content: str
) -> None:
    response = add_sample(game, token(), USER_ID, sample_body(content))

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


# Every invisible character, not only the first list (TWO-63's review): format
# characters (Cf) anywhere but the joiner of a sample, and a text with nothing to read,
# for the traits, the chat and the style samples alike.
INVISIBLE = pytest.mark.parametrize(
    "content",
    [
        "a\u2060b",
        "a\ufeffb",
        "a\U000e0041b",
        "a\u00adb",
        "a\u180eb",
        "\ufe0f",
        "\u0301",
        "a" + "\U000e0100" * 50,
        "a\u034fb",
        "a\ufe00b",
        "a\ufe0f\ufe0f",
        "\ufe0fa",
        "a" + "\u0301" * 5,
        "\u3164\u3164",
        "\uffa0",
        "\u115f\u1160",
        "\u2800",
        "\U0001f3f4\U000e0067\U000e0062",
        "a\U000e0067\U000e007f",
        "\u2065",
        "\ufff0\ufff8",
        "a" + "\U000e0080" * 10,
        "a\U000e01f0b",
        "\uffff",
        "a\ufdd0b",
        "a\U0001fffeb",
    ],
    ids=[
        "word-joiner",
        "byte-order-mark",
        "tag",
        "soft-hyphen",
        "mongolian-vowel-separator",
        "only-a-variation-selector",
        "only-a-combining-mark",
        "supplementary-variation-selectors",
        "grapheme-joiner",
        "a-text-variation-selector",
        "two-variation-selectors",
        "a-variation-selector-first",
        "five-combining-marks",
        "hangul-fillers",
        "halfwidth-filler",
        "jamo-fillers",
        "braille-blank",
        "a-flag-cut-short",
        "tags-without-a-flag",
        "unassigned-ignorable",
        "unassigned-specials",
        "unassigned-tags",
        "unassigned-past-the-selectors",
        "noncharacter",
        "noncharacter-in-arabic-forms",
        "noncharacter-of-a-plane",
    ],
)


@INVISIBLE
def test_a_trait_with_any_invisible_character_is_a_422_problem(
    game: TestClient, content: str
) -> None:
    added = add_trait(game, token(), USER_ID, trait_body(content))
    changed = change_trait(game, token(), USER_ID, {"content": content})

    for response in (added, changed):
        assert response.status_code == 422
        assert response.json()["code"] == "invalid_request"


@INVISIBLE
def test_a_turn_with_any_invisible_character_is_a_422_problem(
    chat: TestClient, content: str
) -> None:
    response = talk(chat, token(), USER_ID, say(content))

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


@INVISIBLE
def test_a_style_sample_with_any_invisible_character_is_a_422_problem(
    game: TestClient, content: str
) -> None:
    response = add_sample(game, token(), USER_ID, sample_body(content))

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


@pytest.mark.anyio
async def test_emoji_with_their_variation_selectors_still_pass(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    alice = token_of(couple, couple.alice)
    heart = "Dice «te quiero» con \u2764\ufe0f"

    trait = add_trait(game, alice, couple.pet_of_alice.id, trait_body(heart))
    sample = add_sample(game, alice, couple.pet_of_alice.id, sample_body(heart))

    assert (trait.status_code, sample.status_code) == (201, 201)
    assert trait.json()["content"] == sample.json()["content"] == heart


# What the rule must let through (the orchestrator's verdict on #59): a character newer
# than our Unicode, a subdivision flag, a keycap, a skin tone and decomposed accents.
WRITTEN = pytest.mark.parametrize(
    "content",
    [
        "\U0001f6d8",
        "Vamos \U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f",
        "1\ufe0f\u20e3",
        "\U0001f44d\U0001f3fd vale",
        "Tie\u0302\u0301ng Vie\u0323\u0302t",
    ],
    ids=["newer-than-our-unicode", "england", "keycap", "skin-tone", "decomposed"],
)


@WRITTEN
@pytest.mark.anyio
async def test_what_a_person_really_writes_passes_everywhere(
    couples: Couples, game: TestClient, content: str
) -> None:
    couple = await couples.create()
    alice = token_of(couple, couple.alice)

    trait = add_trait(game, alice, couple.pet_of_alice.id, trait_body(content))
    sample = add_sample(game, alice, couple.pet_of_alice.id, sample_body(content))

    assert (trait.status_code, sample.status_code) == (201, 201)
    assert trait.json()["content"] == sample.json()["content"] == content


# The whole history and «eso no lo diría» (TWO-68).


def history_page(
    client: TestClient, auth: str | None, pet_id: object, before: object = None
) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    query = "" if before is None else f"?before={before}"
    return client.get(f"/api/pets/{pet_id}/messages{query}", headers=headers)


def find_message(client: TestClient, auth: str | None, pet_id: object, key: str) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.get(f"/api/pets/{pet_id}/messages/{key}", headers=headers)


def mark_answer(
    client: TestClient, auth: str | None, message_id: object, body: object
) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.post(
        f"/api/messages/{message_id}/feedback", json=body, headers=headers
    )


def answer_id(client: TestClient, auth: str, pet_id: object) -> int:
    messages = history_page(client, auth, pet_id).json()["messages"]
    return next(m["id"] for m in reversed(messages) if m["role"] == "pet")


@pytest.mark.anyio
async def test_the_history_pages_back_with_a_cursor(
    couples: Couples, chat: TestClient
) -> None:
    couple = await couples.create()
    auth = token_of(couple, couple.bruno)
    pet = couple.pet_of_alice.id
    for n in range(16):
        talk(chat, auth, pet, say(f"mensaje {n}", key=f"m-{n}"))

    newest = history_page(chat, auth, pet).json()
    older = history_page(chat, auth, pet, newest["next_before"]).json()

    assert len(newest["messages"]) == 30
    assert newest["next_before"] == newest["messages"][0]["id"]
    assert newest["message_max_length"] == 1000
    assert [m["text"] for m in older["messages"]] == ["mensaje 0", HELLO.text]
    assert older["next_before"] is None
    ids = [m["id"] for m in [*older["messages"], *newest["messages"]]]
    assert ids == sorted(ids)


@pytest.mark.parametrize("before", ["0", "-3", "abc", "9223372036854775808"])
def test_a_cursor_that_is_not_a_message_id_is_an_invalid_request(
    chat: TestClient, before: str
) -> None:
    response = history_page(chat, token(), USER_ID, before)

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


@pytest.mark.anyio
async def test_an_answer_is_marked_and_marking_again_replaces_the_mark(
    couples: Couples, chat: TestClient
) -> None:
    couple = await couples.create()
    auth = token_of(couple, couple.bruno)
    pet = couple.pet_of_alice.id
    talk(chat, auth, pet, say())
    answer = answer_id(chat, auth, pet)

    first = mark_answer(
        chat, auth, answer, {"verdict": "not_me", "note": "  Ella nunca diría eso  "}
    )
    shown = history_page(chat, auth, pet).json()["messages"]
    second = mark_answer(chat, auth, answer, {"verdict": "love_it"})
    blank = mark_answer(chat, auth, answer, {"verdict": "love_it", "note": "   "})

    assert first.status_code == 200
    assert first.json() == {
        "message_id": answer,
        "verdict": "not_me",
        "note": "Ella nunca diría eso",
    }
    assert [m["feedback"] for m in shown] == [
        None,
        {"verdict": "not_me", "note": "Ella nunca diría eso"},
    ]
    assert second.json() == {"message_id": answer, "verdict": "love_it", "note": None}
    assert blank.json()["note"] is None
    stored = await couples.admin.fetch(
        "select verdict, note from app.feedback where couple_id = $1", couple.id
    )
    assert [(r["verdict"], r["note"]) for r in stored] == [("love_it", None)]


@pytest.mark.anyio
async def test_only_who_talked_marks_an_answer_and_the_rest_get_a_404(
    couples: Couples, chat: TestClient
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    bruno = token_of(ours, ours.bruno)
    pet = ours.pet_of_alice.id
    talk(chat, bruno, pet, say())
    answer = answer_id(chat, bruno, pet)
    own_message = history_page(chat, bruno, pet).json()["messages"][0]["id"]

    for auth, message in (
        (token_of(ours, ours.alice), answer),
        (token_of(theirs, theirs.bruno), answer),
        (bruno, own_message),
        (bruno, answer + 1000),
    ):
        response = mark_answer(chat, auth, message, {"verdict": "not_me"})
        assert response.status_code == 404
        assert response.json()["code"] == "not_found"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"verdict": "meh"},
        {"verdict": "not_me", "note": "x" * 501},
        {"verdict": "not_me", "note": "Mal\x00"},
    ],
    ids=["no-verdict", "unknown-verdict", "long-note", "nul-note"],
)
def test_an_invalid_mark_is_a_422_problem(chat: TestClient, body: object) -> None:
    response = mark_answer(chat, token(), 1, body)

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


@pytest.mark.anyio
async def test_a_message_is_found_by_its_key_with_the_pets_answer(
    couples: Couples, chat: TestClient
) -> None:
    couple = await couples.create()
    auth = token_of(couple, couple.bruno)
    pet = couple.pet_of_alice.id
    talk(chat, auth, pet, say("Hola", key="m-7"))

    response = find_message(chat, auth, pet, "m-7")

    assert response.status_code == 200
    found = response.json()
    assert (found["message"]["role"], found["message"]["text"]) == ("user", "Hola")
    assert found["message"]["status"] == "done"
    assert (found["reply"]["role"], found["reply"]["text"]) == ("pet", HELLO.text)
    assert found["reply"]["animation"] == "happy"
    assert found["reply"]["feedback"] is None


@pytest.mark.anyio
async def test_nobody_else_finds_a_message_by_its_key(
    couples: Couples, chat: TestClient
) -> None:
    ours = await couples.create()
    theirs = await couples.create()
    pet = ours.pet_of_alice.id
    talk(chat, token_of(ours, ours.bruno), pet, say(key="m-7"))

    for auth, key in (
        (token_of(ours, ours.bruno), "m-8"),
        (token_of(ours, ours.alice), "m-7"),
        (token_of(theirs, theirs.bruno), "m-7"),
    ):
        response = find_message(chat, auth, pet, key)
        assert response.status_code == 404
        assert response.json()["code"] == "not_found"


def test_a_key_that_is_not_a_message_key_is_an_invalid_request(
    chat: TestClient,
) -> None:
    response = find_message(chat, token(), USER_ID, "no%20spaces")

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def get_history(client: TestClient, auth: str | None) -> Any:
    return history_page(client, auth, USER_ID)


def get_message_by_key(client: TestClient, auth: str | None) -> Any:
    return find_message(client, auth, USER_ID, "m-1")


def post_feedback(client: TestClient, auth: str | None) -> Any:
    return mark_answer(client, auth, 1, {"verdict": "not_me"})


HISTORY_ROUTES = pytest.mark.parametrize(
    "call",
    [get_history, get_message_by_key, post_feedback],
    ids=["history", "message", "feedback"],
)


@HISTORY_ROUTES
def test_the_history_routes_need_a_token(
    chat: TestClient, call: Callable[..., Any]
) -> None:
    response = call(chat, None)

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


@HISTORY_ROUTES
def test_the_history_routes_need_the_second_factor(
    chat: TestClient, call: Callable[..., Any]
) -> None:
    response = call(chat, token(aal="aal1"))

    assert response.status_code == 403
    assert response.json()["code"] == "mfa_required"


def test_the_history_contract_names_the_routes_the_verdicts_and_the_mark() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    document = app.openapi()
    schemas: dict[str, Any] = document["components"]["schemas"]

    assert {
        "/api/pets/{pet_id}/messages",
        "/api/pets/{pet_id}/messages/{client_message_id}",
        "/api/messages/{message_id}/feedback",
    } <= set(document["paths"])
    assert schemas["FeedbackVerdict"]["enum"] == ["not_me", "love_it"]
    assert "feedback" in schemas["MessageOut"]["required"]
    assert "next_before" in schemas["MessagesOut"]["required"]
    assert schemas["NoteText"]["maxLength"] == 500
    assert set(schemas["FeedbackOut"]["properties"]) == {
        "message_id",
        "verdict",
        "note",
    }


# The streak in Casa: the days in a row on which both people cared. NOW is noon UTC on
# the 22nd, 13:00 in Madrid, the zone of every couple the tests create.


async def cared(
    couples: Couples,
    couple: TestCouple,
    person: uuid.UUID,
    days_ago: int,
    *,
    source: str = "ui",
    action: str = "feed",
) -> None:
    """One event written as the admin, at noon UTC `days_ago` days before NOW."""
    pet = couple.pet_of_alice if person == couple.bruno else couple.pet_of_bruno
    await couples.admin.execute(
        "insert into app.pet_events (couple_id, pet_id, actor_user_id, source, action,"
        " rules_version, idempotency_key, created_at)"
        " values ($1, $2, $3, $4, $5, 'test', $6, $7)",
        couple.id,
        pet.id,
        person,
        source,
        action,
        str(uuid.uuid4()),
        NOW - timedelta(days=days_ago),
    )


def streak_of(client: TestClient, auth: str) -> int:
    response = home(client, auth)
    assert response.status_code == 200
    streak: int = response.json()["streak"]["current"]
    return streak


def today_of(client: TestClient, auth: str) -> str:
    response = home(client, auth)
    assert response.status_code == 200
    today: str = response.json()["streak"]["today"]
    return today


@pytest.mark.anyio
async def test_home_counts_the_days_in_which_both_people_cared(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)
    for days_ago in (1, 2, 3):
        await cared(couples, couple, couple.bruno, days_ago)
        await cared(couples, couple, couple.alice, days_ago)

    assert streak_of(game, token_of(couple, couple.bruno)) == 3
    # The same couple streak for each of them.
    assert streak_of(game, token_of(couple, couple.alice)) == 3


@pytest.mark.anyio
async def test_home_has_the_best_streak_of_the_whole_history(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)
    # A run of five days, a gap on the fourth, then the current run of three.
    for days_ago in (1, 2, 3, 5, 6, 7, 8, 9):
        await cared(couples, couple, couple.bruno, days_ago)
        await cared(couples, couple, couple.alice, days_ago)

    for person in (couple.bruno, couple.alice):
        streak = home(game, token_of(couple, person)).json()["streak"]
        assert (streak["current"], streak["best"]) == (3, 5)


@pytest.mark.anyio
async def test_home_says_the_streak_that_broke_yesterday(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)
    # Both cared three days in a row, ending the day before yesterday: nobody cared
    # yesterday, which broke the streak.
    for days_ago in (2, 3, 4):
        await cared(couples, couple, couple.bruno, days_ago)
        await cared(couples, couple, couple.alice, days_ago)

    for person in (couple.bruno, couple.alice):
        streak = home(game, token_of(couple, person)).json()["streak"]
        assert (streak["current"], streak["ended"]) == (0, 3)


@pytest.mark.anyio
async def test_home_says_the_record_the_current_streak_has_to_beat(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)
    # A run of five days, a gap on the fourth, then the current run of three.
    for days_ago in (1, 2, 3, 5, 6, 7, 8, 9):
        await cared(couples, couple, couple.bruno, days_ago)
        await cared(couples, couple, couple.alice, days_ago)

    for person in (couple.bruno, couple.alice):
        streak = home(game, token_of(couple, person)).json()["streak"]
        assert (streak["current"], streak["to_beat"]) == (3, 5)


@pytest.mark.anyio
async def test_each_person_sees_today_from_their_own_side(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)
    bruno = token_of(couple, couple.bruno)
    alice = token_of(couple, couple.alice)
    assert today_of(game, bruno) == today_of(game, alice) == "both_missing"

    # Only Bruno cared: what is missing for Alice is her partner's for him.
    await cared(couples, couple, couple.bruno, 0)
    assert today_of(game, bruno) == "partner_missing"
    assert today_of(game, alice) == "you_missing"

    await cared(couples, couple, couple.alice, 0)
    assert today_of(game, bruno) == today_of(game, alice) == "counted"


@pytest.mark.anyio
async def test_each_person_sees_it_mirrored_when_only_the_other_one_cared(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)
    await cared(couples, couple, couple.alice, 0)

    assert today_of(game, token_of(couple, couple.bruno)) == "you_missing"
    assert today_of(game, token_of(couple, couple.alice)) == "partner_missing"


@pytest.mark.anyio
async def test_home_adds_today_when_both_have_cared_through_the_app(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(needs_of_alices_pet={Need.HUNGER: 20}, updated_at=NOW)
    await cared(couples, couple, couple.bruno, 1)
    await cared(couples, couple, couple.alice, 1)
    bruno = token_of(couple, couple.bruno)
    alice = token_of(couple, couple.alice)

    care(game, bruno, couple.pet_of_alice.id, feed("tap-bruno"))
    assert streak_of(game, bruno) == 1

    care(game, alice, couple.pet_of_bruno.id, feed("tap-alice"))
    assert streak_of(game, bruno) == 2


@pytest.mark.anyio
async def test_home_starts_at_zero_without_cares(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)

    assert streak_of(game, token_of(couple, couple.bruno)) == 0


@pytest.mark.anyio
async def test_home_has_a_zero_streak_before_both_people_arrive(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(with_pets=False)

    response = home(game, token_of(couple, couple.bruno))

    assert response.json()["streak"] == {
        "current": 0,
        "best": 0,
        "today": "both_missing",
        "ended": 0,
        "to_beat": 0,
    }


@pytest.mark.anyio
async def test_a_refused_care_action_does_not_count(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)
    await cared(couples, couple, couple.bruno, 0)
    # Alice is the person her own pet represents: the engine refuses her and writes no
    # event, so today has only Bruno.
    refused = care(
        game, token_of(couple, couple.alice), couple.pet_of_alice.id, feed("tap-1")
    )

    assert refused.json()["rejection"] == "not_caretaker"
    assert streak_of(game, token_of(couple, couple.bruno)) == 0


@pytest.mark.anyio
async def test_what_the_system_does_does_not_count(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)
    await cared(couples, couple, couple.bruno, 1)
    await cared(couples, couple, couple.alice, 1, source="system")
    await cared(couples, couple, couple.alice, 2, action="fell_sick", source="system")
    # Not even from the interface does an event that is not a care action count.
    await cared(couples, couple, couple.alice, 1, action="birth")

    assert streak_of(game, token_of(couple, couple.bruno)) == 0


@pytest.mark.anyio
async def test_a_care_from_the_chat_counts_as_one_from_the_interface(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(updated_at=NOW)
    await cared(couples, couple, couple.bruno, 1)
    await cared(couples, couple, couple.alice, 1, source="chat")

    assert streak_of(game, token_of(couple, couple.bruno)) == 1


@pytest.mark.anyio
async def test_the_streak_of_another_couple_neither_counts_nor_shows(
    couples: Couples, game: TestClient
) -> None:
    ours = await couples.create(updated_at=NOW)
    theirs = await couples.create(updated_at=NOW)
    for days_ago in (1, 2, 3, 4):
        await cared(couples, theirs, theirs.bruno, days_ago)
        await cared(couples, theirs, theirs.alice, days_ago)
    await cared(couples, ours, ours.bruno, 1)
    await cared(couples, ours, ours.alice, 1)

    assert streak_of(game, token_of(ours, ours.bruno)) == 1
    assert streak_of(game, token_of(theirs, theirs.bruno)) == 4
    # Our caretaker's id with the other couple's claim sees neither couple's streak.
    forged_mix = token(sub=str(ours.bruno), couple_id=str(theirs.id))
    assert streak_of(game, forged_mix) == 0


# Recuerdos (TWO-76): what the pet keeps of what each person told it, and sharing it.


def list_memories(client: TestClient, auth: str | None) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.get("/api/memories", headers=headers)


def share_memory(
    client: TestClient, auth: str | None, memory_id: object, body: object
) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.patch(f"/api/memories/{memory_id}", json=body, headers=headers)


def forget_memory(client: TestClient, auth: str | None, memory_id: object) -> Any:
    headers = {} if auth is None else {"X-Twochi-Auth": auth}
    return client.delete(f"/api/memories/{memory_id}", headers=headers)


async def remember(
    couples: Couples,
    couple: TestCouple,
    speaker: uuid.UUID,
    content: str,
    visibility: str = "speaker",
) -> uuid.UUID:
    """A memory the speaker told the pet they care for."""
    pet = couple.pet_of_alice.id if speaker == couple.bruno else couple.pet_of_bruno.id
    rows = await couples.admin.fetch(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, visibility, "
        "kind, content, content_hash, importance, embedding, embedding_model, "
        "extraction_version) "
        "values ($1, $2, $3, $4, 'fact', $5, md5($5), 5, "
        "array_fill(0.1::real, array[1024])::extensions.vector, 'test-model', 'test') "
        "returning id",
        couple.id,
        pet,
        speaker,
        visibility,
        content,
    )
    return uuid.UUID(str(rows[0]["id"]))


@pytest.mark.anyio
async def test_each_person_lists_what_they_told_and_what_their_partner_shared(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    told = await remember(couples, couple, couple.bruno, "Bruno tiene un perro.")
    shared = await remember(
        couples, couple, couple.alice, "Alice odia el cilantro.", "couple"
    )

    response = list_memories(game, token_of(couple, couple.bruno))

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"mine", "shared_with_my_pet"}
    assert [m["id"] for m in body["mine"]] == [str(told)]
    assert [m["id"] for m in body["shared_with_my_pet"]] == [str(shared)]
    assert body["mine"][0]["content"] == "Bruno tiene un perro."
    assert body["mine"][0]["visibility"] == "speaker"
    assert body["shared_with_my_pet"][0]["visibility"] == "couple"
    # Nothing that names who told it, which pet it is on or its vector.
    assert set(body["mine"][0]) == {"id", "content", "visibility", "created_at"}


@pytest.mark.anyio
async def test_a_person_never_receives_the_private_memories_of_their_partner(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    await remember(couples, couple, couple.bruno, "Secreto de Bruno.")
    await remember(couples, couple, couple.alice, "Secreto de Alice.")

    for person, secret, other in (
        (couple.alice, "Secreto de Alice.", "Secreto de Bruno."),
        (couple.bruno, "Secreto de Bruno.", "Secreto de Alice."),
    ):
        response = list_memories(game, token_of(couple, person))

        assert response.status_code == 200
        assert secret in response.text
        assert other not in response.text
        assert response.json()["shared_with_my_pet"] == []


@pytest.mark.anyio
async def test_the_memories_of_another_couple_are_never_listed(
    couples: Couples, game: TestClient
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    await remember(couples, theirs, theirs.bruno, "Privada ajena.")
    await remember(couples, theirs, theirs.alice, "Compartida ajena.", "couple")

    for person in (ours.alice, ours.bruno):
        response = list_memories(game, token_of(ours, person))

        assert response.json() == {"mine": [], "shared_with_my_pet": []}
    # Our caretaker with the other couple's claim reads neither couple's.
    forged_mix = token(sub=str(ours.bruno), couple_id=str(theirs.id))
    assert list_memories(game, forged_mix).json() == {
        "mine": [],
        "shared_with_my_pet": [],
    }


@pytest.mark.anyio
async def test_the_memories_have_nothing_to_list_until_both_people_arrive(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create(with_pets=False)

    response = list_memories(game, token_of(couple, couple.bruno))

    assert response.status_code == 200
    assert response.json() == {"mine": [], "shared_with_my_pet": []}


@pytest.mark.anyio
async def test_sharing_a_memory_shows_it_to_the_partner_and_taking_it_back_hides_it(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    memory = await remember(couples, couple, couple.bruno, "Plan del sábado.")
    bruno, alice = token_of(couple, couple.bruno), token_of(couple, couple.alice)

    shared = share_memory(game, bruno, memory, {"visibility": "couple"})

    assert shared.status_code == 200
    assert shared.json()["id"] == str(memory)
    assert shared.json()["visibility"] == "couple"
    seen_by_alice = list_memories(game, alice).json()
    assert [m["id"] for m in seen_by_alice["shared_with_my_pet"]] == [str(memory)]
    assert seen_by_alice["mine"] == []

    taken_back = share_memory(game, bruno, memory, {"visibility": "speaker"})

    assert taken_back.status_code == 200
    assert taken_back.json()["visibility"] == "speaker"
    assert list_memories(game, alice).json()["shared_with_my_pet"] == []
    assert list_memories(game, bruno).json()["mine"][0]["visibility"] == "speaker"


@pytest.mark.anyio
@pytest.mark.parametrize("visibility", ["speaker", "couple"])
async def test_the_other_person_cannot_change_a_memory_they_did_not_tell(
    couples: Couples, game: TestClient, visibility: str
) -> None:
    couple = await couples.create()
    memory = await remember(couples, couple, couple.bruno, "De Bruno.", visibility)

    for to in ("speaker", "couple"):
        response = share_memory(
            game, token_of(couple, couple.alice), memory, {"visibility": to}
        )

        assert response.status_code == 404
        assert response.json()["code"] == "not_found"
    mine = list_memories(game, token_of(couple, couple.bruno)).json()["mine"]
    assert mine[0]["visibility"] == visibility


@pytest.mark.anyio
async def test_another_couples_memory_and_an_unknown_one_are_404_problems(
    couples: Couples, game: TestClient
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    memory = await remember(couples, theirs, theirs.bruno, "Suya.")

    for target in (memory, uuid.uuid4()):
        response = share_memory(
            game, token_of(ours, ours.bruno), target, {"visibility": "couple"}
        )

        assert response.status_code == 404
        assert response.json()["code"] == "not_found"


@pytest.mark.anyio
@pytest.mark.parametrize("retirement", ["deleted_at = now()", "superseded_by = $2"])
async def test_a_retired_memory_is_a_404_problem_for_whoever_told_it(
    couples: Couples, game: TestClient, retirement: str
) -> None:
    couple = await couples.create()
    other = await remember(couples, couple, couple.bruno, "Otra.")
    memory = await remember(couples, couple, couple.bruno, "Retirada.")
    args = (memory, other) if "$2" in retirement else (memory,)
    await couples.admin.execute(
        f"update app.memories set {retirement} where id = $1",  # noqa: S608
        *args,
    )

    response = share_memory(
        game, token_of(couple, couple.bruno), memory, {"visibility": "couple"}
    )

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


@pytest.mark.anyio
@pytest.mark.parametrize("visibility", ["speaker", "couple"])
async def test_a_token_mixing_two_couples_changes_no_memory(
    couples: Couples, game: TestClient, visibility: str
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    ours_memory = await remember(couples, ours, ours.bruno, "Nuestra.", visibility)
    theirs_memory = await remember(couples, theirs, theirs.bruno, "Suya.", visibility)
    # Our caretaker's id with the other couple's claim.
    forged_mix = token(sub=str(ours.bruno), couple_id=str(theirs.id))

    for target in (ours_memory, theirs_memory):
        for to in ("speaker", "couple"):
            response = share_memory(game, forged_mix, target, {"visibility": to})

            assert response.status_code == 404
            assert response.json()["code"] == "not_found"
    stored = await couples.admin.fetch(
        "select visibility from app.memories where id = any($1::uuid[])",
        [ours_memory, theirs_memory],
    )
    assert [row["visibility"] for row in stored] == [visibility, visibility]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "body",
    [
        {},
        {"visibility": "private"},
        {"visibility": "COUPLE"},
        {"visibility": None},
        {"content": "otro"},
        [],
    ],
)
async def test_an_invalid_visibility_is_a_422_problem(
    couples: Couples, game: TestClient, body: object
) -> None:
    couple = await couples.create()
    memory = await remember(couples, couple, couple.bruno, "Plan.")
    bruno = token_of(couple, couple.bruno)

    response = share_memory(game, bruno, memory, body)

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"
    assert list_memories(game, bruno).json()["mine"][0]["visibility"] == "speaker"


def test_a_memory_id_that_is_no_uuid_is_a_422_problem(game: TestClient) -> None:
    response = share_memory(game, token(), "no-uuid", {"visibility": "couple"})

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def get_memories_route(client: TestClient, auth: str | None) -> Any:
    return list_memories(client, auth)


def delete_memory_route(client: TestClient, auth: str | None) -> Any:
    return forget_memory(client, auth, USER_ID)


def patch_memory_route(client: TestClient, auth: str | None) -> Any:
    return share_memory(client, auth, USER_ID, {"visibility": "couple"})


MEMORY_ROUTES = pytest.mark.parametrize(
    "call",
    [get_memories_route, patch_memory_route, delete_memory_route],
    ids=["get", "patch", "delete"],
)


@MEMORY_ROUTES
def test_the_memories_need_a_token(game: TestClient, call: Callable[..., Any]) -> None:
    response = call(game, None)

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


@MEMORY_ROUTES
def test_the_memories_need_the_second_factor(
    game: TestClient, call: Callable[..., Any]
) -> None:
    response = call(game, token(aal="aal1"))

    assert response.status_code == 403
    assert response.json()["code"] == "mfa_required"


def test_the_memories_contract_names_the_visibilities_and_both_lists() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    document: dict[str, Any] = app.openapi()
    schemas: dict[str, Any] = document["components"]["schemas"]

    assert schemas["Visibility"]["enum"] == ["speaker", "couple"]
    assert schemas["MemoriesOut"]["required"] == ["mine", "shared_with_my_pet"]
    assert schemas["MemoryOut"]["required"] == [
        "id",
        "content",
        "visibility",
        "created_at",
    ]
    assert "memories" in collections_of(document["paths"])
    assert "patch" in document["paths"]["/api/memories/{memory_id}"]


# «Olvida esto» (TWO-124): who told a memory forgets it, with what it came from.


async def said_to_the_pet(
    couples: Couples, couple: TestCouple, *, person: uuid.UUID, lines: int
) -> tuple[uuid.UUID, list[int]]:
    """A conversation with `lines` messages of the person, each with the pet's answer;
    its id and the ids of everything said, oldest first."""
    pet = couple.pet_of_alice.id if person == couple.bruno else couple.pet_of_bruno.id
    conversation = uuid.uuid4()
    await couples.admin.execute(
        "insert into app.conversations (id, couple_id, pet_id, user_id, mode) "
        "values ($1, $2, $3, $4, 'normal')",
        conversation,
        couple.id,
        pet,
        person,
    )
    ids: list[int] = []
    for number in range(lines):
        asked = await couples.admin.fetch(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, status, client_message_id) "
            "values ($1, $2, $3, 'user', $4, 'done', $5) returning id",
            couple.id,
            conversation,
            person,
            f"Cuento {number}",
            f"m-{uuid.uuid4()}",
        )
        answered = await couples.admin.fetch(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, emotion, animation, reply_to, model) "
            "values ($1, $2, $3, 'pet', $4, 'happy', 'happy', $5, 'test') "
            "returning id",
            couple.id,
            conversation,
            person,
            f"Respuesta {number}",
            asked[0]["id"],
        )
        ids += [cast(int, asked[0]["id"]), cast(int, answered[0]["id"])]
    return conversation, ids


async def cite(
    couples: Couples, memory: uuid.UUID, conversation: uuid.UUID, ids: list[int]
) -> None:
    await couples.admin.execute(
        "update app.memories set source_conversation_id = $2, source_message_ids = $3 "
        "where id = $1",
        memory,
        conversation,
        ids,
    )


async def forgotten_ids(couples: Couples, ids: list[int]) -> list[int]:
    rows = await couples.admin.fetch(
        "select id from app.messages where id = any($1::bigint[]) "
        "and forgotten_at is not null order by id",
        ids,
    )
    return [cast(int, row["id"]) for row in rows]


@pytest.mark.anyio
async def test_forgetting_a_memory_answers_204_and_it_leaves_the_list(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    forgotten = await remember(couples, couple, couple.bruno, "Se olvida.")
    kept = await remember(couples, couple, couple.bruno, "Se queda.")
    bruno = token_of(couple, couple.bruno)

    response = forget_memory(game, bruno, forgotten)

    assert response.status_code == 204
    assert response.content == b""
    assert [m["id"] for m in list_memories(game, bruno).json()["mine"]] == [str(kept)]


@pytest.mark.anyio
async def test_forgetting_marks_the_messages_it_came_from_and_takes_its_siblings(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    conversation, ids = await said_to_the_pet(
        couples, couple, person=couple.bruno, lines=2
    )
    told = await remember(couples, couple, couple.bruno, "Tiene un perro.")
    sibling = await remember(couples, couple, couple.bruno, "El perro es Rex.")
    other = await remember(couples, couple, couple.bruno, "Trabaja en casa.")
    await cite(couples, told, conversation, ids[:1])
    await cite(couples, sibling, conversation, ids[:1])
    await cite(couples, other, conversation, ids[2:3])
    bruno = token_of(couple, couple.bruno)

    assert forget_memory(game, bruno, told).status_code == 204

    # The message and the pet's answer to it; the rest of the conversation stays.
    assert await forgotten_ids(couples, ids) == ids[:2]
    listed = [m["id"] for m in list_memories(game, bruno).json()["mine"]]
    assert listed == [str(other)]


@pytest.mark.anyio
async def test_forgetting_a_shared_memory_takes_it_from_the_partners_list(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    memory = await remember(couples, couple, couple.bruno, "Plan.", "couple")
    alice = token_of(couple, couple.alice)
    assert len(list_memories(game, alice).json()["shared_with_my_pet"]) == 1

    assert (
        forget_memory(game, token_of(couple, couple.bruno), memory).status_code == 204
    )

    assert list_memories(game, alice).json()["shared_with_my_pet"] == []


@pytest.mark.anyio
@pytest.mark.parametrize("visibility", ["speaker", "couple"])
async def test_the_other_person_cannot_forget_a_memory_they_did_not_tell(
    couples: Couples, game: TestClient, visibility: str
) -> None:
    couple = await couples.create()
    conversation, ids = await said_to_the_pet(
        couples, couple, person=couple.bruno, lines=1
    )
    memory = await remember(couples, couple, couple.bruno, "De Bruno.", visibility)
    await cite(couples, memory, conversation, ids)

    response = forget_memory(game, token_of(couple, couple.alice), memory)

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    assert await forgotten_ids(couples, ids) == []
    mine = list_memories(game, token_of(couple, couple.bruno)).json()["mine"]
    assert [m["id"] for m in mine] == [str(memory)]
    assert mine[0]["visibility"] == visibility


@pytest.mark.anyio
async def test_another_couples_memory_and_an_unknown_one_cannot_be_forgotten(
    couples: Couples, game: TestClient
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    conversation, ids = await said_to_the_pet(
        couples, theirs, person=theirs.bruno, lines=1
    )
    memory = await remember(couples, theirs, theirs.bruno, "Suya.")
    await cite(couples, memory, conversation, ids)

    for person in (ours.alice, ours.bruno):
        for target in (memory, uuid.uuid4()):
            response = forget_memory(game, token_of(ours, person), target)

            assert response.status_code == 404
            assert response.json()["code"] == "not_found"

    assert await forgotten_ids(couples, ids) == []
    theirs_list = list_memories(game, token_of(theirs, theirs.bruno)).json()["mine"]
    assert [m["id"] for m in theirs_list] == [str(memory)]


@pytest.mark.anyio
@pytest.mark.parametrize("visibility", ["speaker", "couple"])
async def test_a_token_mixing_two_couples_forgets_no_memory(
    couples: Couples, game: TestClient, visibility: str
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    ours_chat, ours_ids = await said_to_the_pet(
        couples, ours, person=ours.bruno, lines=1
    )
    theirs_chat, theirs_ids = await said_to_the_pet(
        couples, theirs, person=theirs.bruno, lines=1
    )
    ours_memory = await remember(couples, ours, ours.bruno, "Nuestra.", visibility)
    theirs_memory = await remember(couples, theirs, theirs.bruno, "Suya.", visibility)
    await cite(couples, ours_memory, ours_chat, ours_ids)
    await cite(couples, theirs_memory, theirs_chat, theirs_ids)
    # Our caretaker's id with the other couple's claim, and theirs with ours.
    mixes = [
        token(sub=str(ours.bruno), couple_id=str(theirs.id)),
        token(sub=str(theirs.bruno), couple_id=str(ours.id)),
    ]

    for mixed in mixes:
        for target in (ours_memory, theirs_memory):
            response = forget_memory(game, mixed, target)

            assert response.status_code == 404
            assert response.json()["code"] == "not_found"

    assert await forgotten_ids(couples, ours_ids + theirs_ids) == []
    stored = await couples.admin.fetch(
        "select deleted_at is not null as gone from app.memories "
        "where id = any($1::uuid[])",
        [ours_memory, theirs_memory],
    )
    assert [row["gone"] for row in stored] == [False, False]


@pytest.mark.anyio
async def test_forgetting_twice_is_the_same_and_a_replaced_memory_is_a_404_problem(
    couples: Couples, game: TestClient
) -> None:
    couple = await couples.create()
    bruno = token_of(couple, couple.bruno)
    forgotten = await remember(couples, couple, couple.bruno, "Olvidada.")
    newer = await remember(couples, couple, couple.bruno, "Nueva.")
    replaced = await remember(couples, couple, couple.bruno, "Vieja.")
    await couples.admin.execute(
        "update app.memories set superseded_by = $2 where id = $1", replaced, newer
    )
    assert forget_memory(game, bruno, forgotten).status_code == 204

    # A repeated DELETE of whoever forgot it answers as the first (ADR 0017); one that
    # replaced, not forgotten, is nobody's to forget.
    assert forget_memory(game, bruno, forgotten).status_code == 204
    response = forget_memory(game, bruno, replaced)
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    # Not for the partner: it is no more than a memory she cannot read.
    other = forget_memory(game, token_of(couple, couple.alice), forgotten)
    assert other.status_code == 404


def test_a_memory_id_that_is_no_uuid_cannot_be_forgotten(game: TestClient) -> None:
    response = forget_memory(game, token(), "no-uuid")

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def test_the_memories_contract_has_a_delete_that_answers_204_and_404() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, signing_key=lambda _token: public_jwk()
    )
    app = create_app(verifier, db=PostgresDatabase(None), clock=FixedClock(NOW))
    document: dict[str, Any] = app.openapi()
    operation: dict[str, Any] = document["paths"]["/api/memories/{memory_id}"]["delete"]

    assert set(operation["responses"]) >= {"204", "404"}
    assert "content" not in operation["responses"]["204"]
