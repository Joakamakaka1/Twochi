"""What the Ficha's owner deleted is deleted for good thirty days later (TWO-81): the
sweep of the worker removes the traits and the style samples deleted more than thirty
days ago, and clears the rendered text of the Fichas that another one replaced that
long ago. Local Supabase with real RLS; the worker connects as `twochi_worker`.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from conftest import API_URL, WORKER_URL, Couples, TestCouple

from twochi_application.memories import sweep
from twochi_application.testing import FakeJobQueue, FixedClock
from twochi_data.database import PostgresDatabase
from twochi_data.sql import Row, int_at, text_at, uuid_at
from twochi_domain.persona import RenderedPersona

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
EVERYTHING = 100_000  # a sweep that is not cut short by other tests' conversations


@pytest.fixture
async def worker() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(WORKER_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
async def api() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


def rendered(text: str) -> RenderedPersona:
    return RenderedPersona(
        text=text, content_hash=sha256(text.encode()).hexdigest(), avoided=()
    )


async def run_sweep(worker: PostgresDatabase) -> None:
    await sweep(
        db=worker, queue=FakeJobQueue(), clock=FixedClock(NOW), limit=EVERYTHING
    )


def days_ago(days: int | None) -> datetime | None:
    return None if days is None else NOW - timedelta(days=days)


async def add_trait(
    couples: Couples,
    couple: TestCouple,
    *,
    deleted: int | None = None,
    category: str = "likes",
    perspective: str = "self",
) -> UUID:
    """A trait of the Ficha of Alice's pet, deleted `deleted` days before `NOW`."""
    author = couple.alice if perspective == "self" else couple.bruno
    rows = await couples.admin.fetch(
        "insert into app.persona_traits (couple_id, pet_id, author_user_id, "
        "perspective, category, content, idempotency_key, deleted_at) "
        "values ($1, $2, $3, $4, $5, 'Odia el cilantro', $6, $7) returning id",
        couple.id,
        couple.pet_of_alice.id,
        author,
        perspective,
        category,
        f"k-{uuid4()}",
        days_ago(deleted),
    )
    return UUID(str(rows[0]["id"]))


async def traits_left(couples: Couples, couple: TestCouple) -> set[UUID]:
    rows = await couples.admin.fetch(
        "select id from app.persona_traits where couple_id = $1", couple.id
    )
    return {UUID(str(row["id"])) for row in rows}


async def test_the_sweep_deletes_the_traits_deleted_31_days_ago_and_not_29(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_trait(couples, couple, deleted=31)
    recent = await add_trait(couples, couple, deleted=29)
    edge = await add_trait(couples, couple, deleted=30)
    active = await add_trait(couples, couple)

    await run_sweep(worker)

    # More than thirty days, not thirty: the one deleted exactly 30 days ago waits.
    assert await traits_left(couples, couple) == {recent, edge, active}


async def test_the_sweep_deletes_a_sensitive_topic_and_a_partners_trait_as_well(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_trait(couples, couple, deleted=45, category="sensitive")
    await add_trait(couples, couple, deleted=45, perspective="partner")
    kept_sensitive = await add_trait(couples, couple, category="sensitive")

    await run_sweep(worker)

    assert await traits_left(couples, couple) == {kept_sensitive}


async def test_the_sweep_deletes_the_traits_of_every_couple(
    couples: Couples, worker: PostgresDatabase
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    await add_trait(couples, ours, deleted=40)
    await add_trait(couples, theirs, deleted=40)
    still = await add_trait(couples, theirs)

    await run_sweep(worker)

    assert await traits_left(couples, ours) == set()
    assert await traits_left(couples, theirs) == {still}


async def test_the_sweep_can_be_repeated(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_trait(couples, couple, deleted=31)
    recent = await add_trait(couples, couple, deleted=29)
    active = await add_trait(couples, couple)

    await run_sweep(worker)
    await run_sweep(worker)

    assert await traits_left(couples, couple) == {recent, active}


async def add_sample(
    couples: Couples, couple: TestCouple, *, deleted: int | None = None
) -> UUID:
    """A style sample of Alice's, deleted `deleted` days before `NOW`."""
    rows = await couples.admin.fetch(
        "insert into app.style_samples (couple_id, pet_id, author_user_id, content, "
        "idempotency_key, deleted_at) values ($1, $2, $3, 'jajaja vale', $4, $5) "
        "returning id",
        couple.id,
        couple.pet_of_alice.id,
        couple.alice,
        f"k-{uuid4()}",
        days_ago(deleted),
    )
    return UUID(str(rows[0]["id"]))


async def samples_left(couples: Couples, couple: TestCouple) -> set[UUID]:
    rows = await couples.admin.fetch(
        "select id from app.style_samples where couple_id = $1", couple.id
    )
    return {UUID(str(row["id"])) for row in rows}


async def test_the_sweep_deletes_the_samples_deleted_31_days_ago_and_not_29(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    await add_sample(couples, couple, deleted=31)
    recent = await add_sample(couples, couple, deleted=29)
    edge = await add_sample(couples, couple, deleted=30)
    active = await add_sample(couples, couple)

    await run_sweep(worker)

    assert await samples_left(couples, couple) == {recent, edge, active}


async def test_the_sweep_deletes_the_samples_of_every_couple_and_can_be_repeated(
    couples: Couples, worker: PostgresDatabase
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    await add_sample(couples, ours, deleted=40)
    await add_sample(couples, theirs, deleted=40)
    still = await add_sample(couples, theirs)

    await run_sweep(worker)
    await run_sweep(worker)

    assert await samples_left(couples, ours) == set()
    assert await samples_left(couples, theirs) == {still}


async def add_version(
    couples: Couples, pet: UUID, number: int, *, born: int, tokens: int | None = 120
) -> UUID:
    """The `number`th rendered Ficha of the pet, which came `born` days before `NOW`."""
    text = f"Ficha {number}: odia el cilantro. Evita: su despido."
    rows = await couples.admin.fetch(
        "insert into app.persona_versions (couple_id, pet_id, version, rendered, "
        "content_hash, token_count, created_at) "
        "select p.couple_id, p.id, $2, $3, $4, $5, $6 from app.pets p where p.id = $1 "
        "returning id",
        pet,
        number,
        text,
        sha256(f"{pet}-{number}".encode()).hexdigest(),
        tokens,
        days_ago(born),
    )
    return UUID(str(rows[0]["id"]))


async def versions_of(couples: Couples, pet: UUID) -> dict[int, Row]:
    rows = await couples.admin.fetch(
        "select version, rendered, content_hash, token_count "
        "from app.persona_versions where pet_id = $1",
        pet,
    )
    return {int_at(row, "version"): row for row in rows}


async def answer_with(couples: Couples, couple: TestCouple, version: UUID) -> int:
    """A pet's answer in a conversation of Bruno with Alice's pet, which heard the
    Ficha `version`; the id of the answer."""
    conversation = uuid4()
    await couples.admin.execute(
        "insert into app.conversations (id, couple_id, pet_id, user_id, mode) "
        "values ($1, $2, $3, $4, 'normal')",
        conversation,
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
    )
    asked = await couples.admin.fetch(
        "insert into app.messages (couple_id, conversation_id, user_id, role, "
        "content, status, client_message_id) "
        "values ($1, $2, $3, 'user', 'Hola', 'done', $4) returning id",
        couple.id,
        conversation,
        couple.bruno,
        f"m-{uuid4()}",
    )
    answered = await couples.admin.fetch(
        "insert into app.messages (couple_id, conversation_id, user_id, role, "
        "content, reply_to, emotion, animation, persona_version_id) "
        "values ($1, $2, $3, 'pet', '¡Hola!', $4, 'happy', 'happy', $5) returning id",
        couple.id,
        conversation,
        couple.bruno,
        int_at(asked[0], "id"),
        version,
    )
    return int_at(answered[0], "id")


async def test_the_sweep_clears_the_text_of_a_ficha_replaced_31_days_ago_and_not_29(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    # Each one is replaced when the next one is born.
    await add_version(couples, pet, 1, born=60)
    await add_version(couples, pet, 2, born=31)
    await add_version(couples, pet, 3, born=29)

    await run_sweep(worker)

    versions = await versions_of(couples, pet)
    assert versions[1]["rendered"] is None
    assert versions[2]["rendered"] is not None
    assert versions[3]["rendered"] is not None


async def test_a_ficha_replaced_exactly_30_days_ago_waits(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    await add_version(couples, pet, 1, born=50)
    await add_version(couples, pet, 2, born=30)

    await run_sweep(worker)

    assert (await versions_of(couples, pet))[1]["rendered"] is not None


async def test_the_ficha_in_use_keeps_its_text_however_old_it_is(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    only = couple.pet_of_alice.id
    replaced = couple.pet_of_bruno.id
    await add_version(couples, only, 1, born=200)
    await add_version(couples, replaced, 1, born=200)
    await add_version(couples, replaced, 2, born=100)

    await run_sweep(worker)

    assert (await versions_of(couples, only))[1]["rendered"] is not None
    cleared = await versions_of(couples, replaced)
    assert cleared[1]["rendered"] is None
    assert cleared[2]["rendered"] is not None


async def test_a_cleared_ficha_keeps_its_hash_and_its_tokens_and_its_messages(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    old = await add_version(couples, pet, 1, born=60, tokens=345)
    await add_version(couples, pet, 2, born=40)
    before = (await versions_of(couples, pet))[1]
    answer = await answer_with(couples, couple, old)

    await run_sweep(worker)

    after = (await versions_of(couples, pet))[1]
    assert after["rendered"] is None
    assert after["content_hash"] == before["content_hash"]
    assert after["token_count"] == 345
    cited = await couples.admin.fetch(
        "select content, persona_version_id from app.messages where id = $1", answer
    )
    assert text_at(cited[0], "content") == "¡Hola!"
    assert uuid_at(cited[0], "persona_version_id") == old


async def test_clearing_a_ficha_can_be_repeated(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    await add_version(couples, pet, 1, born=60)
    await add_version(couples, pet, 2, born=40)

    await run_sweep(worker)
    await run_sweep(worker)

    versions = await versions_of(couples, pet)
    assert versions[1]["rendered"] is None
    assert versions[2]["rendered"] is not None


async def test_going_back_to_an_older_ficha_is_a_new_version_not_the_old_row(
    couples: Couples, api: PostgresDatabase
) -> None:
    couple = await couples.create()
    pet = couple.pet_of_alice.id
    bruno = couple.actor(couple.bruno)
    first, second = rendered("primera"), rendered("segunda")

    async def resolve(text: RenderedPersona) -> UUID:
        async with api.transaction(bruno) as tx:
            return UUID(str(await tx.persona_versions.resolve(pet, text, at=NOW)))

    one = await resolve(first)
    two = await resolve(second)
    back = await resolve(first)
    again = await resolve(first)

    # The row of the Ficha in use is the pet's last: the one that replaced the first
    # is not the current any more, so a purge of replaced texts can never take it.
    assert len({one, two, back}) == 3
    assert again == back
    # The mirror (ADR 0031) finds the latest row with that content, never the old one.
    async with api.transaction(bruno) as tx:
        assert await tx.persona_versions.find(pet, first) == back
        assert await tx.persona_versions.find(pet, rendered("otra")) is None
    numbers = await versions_of(couples, pet)
    assert sorted(numbers) == [1, 2, 3]
