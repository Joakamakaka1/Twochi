"""Fixtures shared by every test that needs the local Supabase database.

Use-case, data and API tests run against real local Postgres with RLS (Arquitectura y
convenciones, «Tests»). Each test creates its own couple and never cleans tables, so the
couple that isolates people also isolates tests and lets them run in parallel.
"""

import asyncio
import functools
import json
import os
import tomllib
from collections.abc import AsyncIterator, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from emulator import clean_environment, emulator_port
from migration_drift import migration_drift
from slot import require_own_config

from twochi_application.actors import UserActor
from twochi_data.sql import CONNECT_ERRORS, Connection, connect
from twochi_domain.ids import CoupleId, PetId, UserId
from twochi_domain.needs import Need
from twochi_messaging.sqs import SqsClient, sqs_client


@dataclass(frozen=True, slots=True)
class DatabaseUrls:
    admin: str
    api: str
    backup: str  # the dumps' read-only role (ADR 0012)
    worker: str  # the worker's login role (TWO-69)


_VARIABLES = (
    "TWOCHI_TEST_ADMIN_URL",
    "TWOCHI_TEST_DATABASE_URL",
    "TWOCHI_TEST_BACKUP_URL",
    "TWOCHI_TEST_WORKER_URL",
)


def database_urls(checkout: Path, config: str, env: Mapping[str, str]) -> DatabaseUrls:
    """Local Supabase's Postgres on the port `config`, a supabase/config.toml, gives it.

    The config is the one of the checkout the tests run in: in a slot (`just slot`) it
    names the slot's own instance, so its tests never write to the main folder's. Each
    variable overrides its URL. The passwords are the local stack's and the seed's.

    A slot whose config went back to the main folder's is refused here, before any
    test writes to the main folder's database; not when the three variables say
    where to go.
    """
    if not all(variable in env for variable in _VARIABLES):
        require_own_config(checkout, config)
    port = tomllib.loads(config)["db"]["port"]

    def url(variable: str, login: str) -> str:
        return env.get(variable, f"postgresql://{login}@127.0.0.1:{port}/postgres")

    return DatabaseUrls(
        admin=url("TWOCHI_TEST_ADMIN_URL", "postgres:postgres"),
        api=url("TWOCHI_TEST_DATABASE_URL", "twochi_api:twochi-api-local"),
        backup=url("TWOCHI_TEST_BACKUP_URL", "twochi_backup:twochi-backup-local"),
        worker=url("TWOCHI_TEST_WORKER_URL", "twochi_worker:twochi-worker-local"),
    )


_CHECKOUT = Path(__file__).resolve().parent
_URLS = database_urls(
    _CHECKOUT,
    (_CHECKOUT / "supabase" / "config.toml").read_text(encoding="utf-8"),
    os.environ,
)
ADMIN_URL = _URLS.admin
API_URL = _URLS.api
BACKUP_URL = _URLS.backup
WORKER_URL = _URLS.worker


def _uses_database(item: pytest.Item) -> bool:
    """A test that takes `couples` or whose module imports one of the URLs above."""
    if "couples" in getattr(item, "fixturenames", ()):
        return True
    module = getattr(item, "module", None)
    names = vars(module) if module is not None else {}
    return any(
        url in names for url in ("ADMIN_URL", "API_URL", "BACKUP_URL", "WORKER_URL")
    )


async def _applied_migrations() -> list[str]:
    admin = await connect(ADMIN_URL)
    try:
        rows = await admin.fetch(
            "select version, name from supabase_migrations.schema_migrations"
        )
    finally:
        await admin.close()
    # An empty name matches by version alone (see migration_drift).
    return [
        f"{row['version']}_{row['name']}" if row["name"] else str(row["version"])
        for row in rows
    ]


@functools.cache
def _database_drift() -> str | None:
    """Why the database is not the repo's (TWO-59), asked once per session.

    None too when the database cannot answer, whatever the reason (down, still
    starting, no CLI migrations table): the check is a shortcut, and without it the
    tests report what they find, as before. Returning instead of raising also lets
    the cache keep the answer, so a failure is not repeated before every test.
    """
    try:
        applied = asyncio.run(
            _applied_migrations(), loop_factory=asyncio.SelectorEventLoop
        )
    except Exception:
        return None
    files = (path.name for path in (_CHECKOUT / "supabase" / "migrations").iterdir())
    drift = migration_drift(files, applied)
    return drift.message() if drift else None


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    # Before the first test that uses the database, not at collection: the tests that
    # do not touch it keep running without local Supabase.
    if _uses_database(item) and (drift := _database_drift()):
        pytest.exit(drift, returncode=pytest.ExitCode.TESTS_FAILED)


@pytest.fixture
def anyio_backend() -> tuple[str, dict[str, object]]:
    # The selector loop, as on the Lambda (Linux). Windows defaults to the proactor
    # loop, whose transport raises from a callback when the server resets a socket.
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


@dataclass(frozen=True, slots=True)
class TestPet:
    id: PetId
    name: str


@dataclass(frozen=True, slots=True)
class TestCouple:
    """Two people and two pets: each pet represents one; the other cares for it."""

    __test__ = False  # Not a test class, despite the name pytest collects by.

    id: CoupleId
    alice: UserId
    bruno: UserId
    pet_of_alice: TestPet  # represents Alice, cared for by Bruno
    pet_of_bruno: TestPet  # represents Bruno, cared for by Alice

    def actor(self, user: UserId, *, aal: str = "aal2") -> UserActor:
        """The claims Supabase would put in this person's token."""
        claims: Mapping[str, object] = {
            "sub": str(user),
            "role": "authenticated",
            "aal": aal,
            "couple_id": str(self.id),
        }
        return UserActor(user_id=user, claims=claims)


@dataclass(frozen=True, slots=True)
class Couples:
    """Creates couples straight in the database, as the admin, bypassing the API."""

    admin: Connection

    async def create(
        self,
        *,
        needs_of_alices_pet: Mapping[Need, float] | None = None,
        updated_at: datetime | None = None,
        with_pets: bool = True,
    ) -> TestCouple:
        couple = CoupleId(uuid4())
        alice, bruno = UserId(uuid4()), UserId(uuid4())
        pet_a, pet_b = PetId(uuid4()), PetId(uuid4())
        # One statement, one round trip: foreign keys are checked at its end, so the
        # order of the CTEs does not matter.
        await self.admin.execute(
            _CREATE_COUPLE,
            couple,
            alice,
            bruno,
            pet_a,
            pet_b,
            with_pets,
            json.dumps({n.value: v for n, v in (needs_of_alices_pet or {}).items()}),
            updated_at,
        )
        return TestCouple(
            id=couple,
            alice=alice,
            bruno=bruno,
            pet_of_alice=TestPet(pet_a, "Ali"),
            pet_of_bruno=TestPet(pet_b, "Bru"),
        )


# $1 couple, $2 Alice, $3 Bruno, $4 Alice's pet (Bruno cares), $5 Bruno's pet (Alice
# cares), $6 with pets, $7 needs of Alice's pet as JSON (80 if absent), $8 updated_at.
_CREATE_COUPLE = """
with
  users as (
    insert into auth.users (id, email, aud, role)
    select id, id::text || '@twochi.test', 'authenticated', 'authenticated'
    from unnest(array[$2::uuid, $3::uuid]) as id
  ),
  couple as (insert into app.couples (id) values ($1::uuid)),
  profiles as (
    insert into app.profiles (user_id, couple_id, display_name)
    values ($2::uuid, $1::uuid, 'Alice'), ($3::uuid, $1::uuid, 'Bruno')
  ),
  pets as (
    insert into app.pets
      (id, couple_id, represents_user_id, caretaker_user_id, name, model_key)
    select * from (values
      ($4::uuid, $1::uuid, $2::uuid, $3::uuid, 'Ali', 'placeholder'),
      ($5::uuid, $1::uuid, $3::uuid, $2::uuid, 'Bru', 'placeholder')
    ) as pet
    where $6::boolean
  )
insert into app.pet_needs (pet_id, couple_id, need, value, updated_at)
select pet, $1::uuid, need,
       coalesce(case when pet = $4::uuid then ($7::jsonb ->> need)::float8 end, 80),
       coalesce($8::timestamptz, now())
from unnest(array[$4::uuid, $5::uuid]) as pet
cross join unnest(array['hunger', 'energy', 'hygiene', 'fun', 'affection']) as need
where $6::boolean
"""


@pytest.fixture
async def couples() -> AsyncIterator[Couples]:
    try:
        admin = await connect(ADMIN_URL)
    except CONNECT_ERRORS as error:
        pytest.fail(
            f"Local Supabase is not reachable ({error}); start it with `just up`."
        )
    try:
        yield Couples(admin)
    finally:
        await admin.close()


@dataclass(frozen=True, slots=True)
class TestQueue:
    """A queue of the AWS emulator that only this test uses."""

    __test__ = False  # Not a test class, despite the name pytest collects by.

    client: SqsClient
    url: str


@pytest.fixture
def queue(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestQueue]:
    """A queue in the emulator `just up` starts, as the worker's own, with its messages
    hidden for one second once read. Each test gets its own: nothing to clean up."""
    port = emulator_port(_CHECKOUT)
    cleaned = clean_environment(os.environ, port, Path.home())
    # Nothing of AWS's but the emulator's, so no real account can sign these requests.
    for name in [name for name in os.environ if name.upper().startswith("AWS_")]:
        monkeypatch.delenv(name)
    for name, value in cleaned.items():
        if name.upper().startswith("AWS_") or name == "TWOCHI_JOBS_QUEUE_URL":
            monkeypatch.setenv(name, value)
    client = sqs_client()
    try:
        url = client.create_queue(
            QueueName=f"test-{uuid4().hex}", Attributes={"VisibilityTimeout": "1"}
        )["QueueUrl"]
    except Exception as error:
        pytest.fail(
            f"The AWS emulator is not reachable ({type(error).__name__}); start it "
            "with `just up`."
        )
    try:
        yield TestQueue(client, url)
    finally:
        client.delete_queue(QueueUrl=url)
