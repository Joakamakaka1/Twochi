"""What the Ficha's owner deleted is deleted for good thirty days later (TWO-81): the
sweep of the worker removes the traits and the style samples deleted more than thirty
days ago, and clears the rendered text of the Fichas that another one replaced that
long ago. Local Supabase with real RLS; the worker connects as `twochi_worker`.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from conftest import WORKER_URL, Couples, TestCouple

from twochi_application.memories import sweep
from twochi_application.testing import FakeJobQueue, FixedClock
from twochi_data.database import PostgresDatabase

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
