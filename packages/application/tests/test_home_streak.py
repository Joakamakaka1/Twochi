"""The streak in `get_home` against local Supabase with real RLS: its days are the
couple's own, in its time zone; the clock is the only double."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from conftest import API_URL, Couples, TestCouple

from twochi_application.care import ApplyCareAction, apply_care_action
from twochi_application.home import get_home
from twochi_application.testing import FixedClock
from twochi_data.database import PostgresDatabase
from twochi_domain.care import CareAction
from twochi_domain.ids import UserId
from twochi_domain.streak import Streak, TodayState

pytestmark = pytest.mark.anyio


@pytest.fixture
async def db() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


async def in_zone(couples: Couples, couple: TestCouple, zone: str) -> None:
    await couples.admin.execute(
        "update app.couples set timezone = $1 where id = $2", zone, couple.id
    )


async def pets(
    db: PostgresDatabase, couple: TestCouple, person: UserId, at: datetime
) -> None:
    """The person pets the pet they care for, at `at`."""
    pet = couple.pet_of_alice if person == couple.bruno else couple.pet_of_bruno
    command = ApplyCareAction(
        actor=couple.actor(person),
        pet_id=pet.id,
        action=CareAction.PET,
        idempotency_key=str(uuid4()),
    )
    await apply_care_action(command, db=db, clock=FixedClock(at))


async def streak_at(db: PostgresDatabase, couple: TestCouple, now: datetime) -> int:
    home = await get_home(couple.actor(couple.bruno), db=db, clock=FixedClock(now))
    return home.streak.current


async def test_the_days_are_those_of_the_couples_zone(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(updated_at=datetime(2026, 11, 21, tzinfo=UTC))
    await in_zone(couples, couple, "Pacific/Auckland")  # UTC+13 in November
    # Both cared on the 22nd of Auckland, though in UTC one did so on the 21st and
    # the other on the 22nd.
    await pets(db, couple, couple.alice, datetime(2026, 11, 21, 20, 0, tzinfo=UTC))
    await pets(db, couple, couple.bruno, datetime(2026, 11, 22, 10, 0, tzinfo=UTC))

    # The 23rd of Auckland, 14:00: yesterday counts and today has not begun to.
    assert await streak_at(db, couple, datetime(2026, 11, 23, 1, 0, tzinfo=UTC)) == 1


async def test_a_new_day_of_the_couples_zone_does_not_break_the_streak(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(updated_at=datetime(2026, 11, 21, tzinfo=UTC))
    await pets(db, couple, couple.alice, datetime(2026, 11, 22, 10, 0, tzinfo=UTC))
    await pets(db, couple, couple.bruno, datetime(2026, 11, 22, 18, 0, tzinfo=UTC))

    # 00:30 of the 23rd in Madrid: still the 22nd in UTC, already a new day for them.
    assert await streak_at(db, couple, datetime(2026, 11, 22, 23, 30, tzinfo=UTC)) == 1
    # The day after, with nobody having cared on the 23rd, it is over.
    assert await streak_at(db, couple, datetime(2026, 11, 24, 8, 0, tzinfo=UTC)) == 0


async def test_the_streak_that_ended_the_day_before_yesterday_is_in_the_home(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(updated_at=datetime(2026, 11, 17, tzinfo=UTC))
    # Both cared on the 18th, 19th and 20th; nobody on the 21st, which broke it.
    for day in (18, 19, 20):
        await pets(db, couple, couple.alice, datetime(2026, 11, day, 10, 0, tzinfo=UTC))
        await pets(db, couple, couple.bruno, datetime(2026, 11, day, 11, 0, tzinfo=UTC))

    day_after = FixedClock(datetime(2026, 11, 22, 12, 0, tzinfo=UTC))
    later = FixedClock(datetime(2026, 11, 23, 12, 0, tzinfo=UTC))
    broke_yesterday = await get_home(couple.actor(couple.bruno), db=db, clock=day_after)
    broke_before = await get_home(couple.actor(couple.bruno), db=db, clock=later)

    assert broke_yesterday.streak.ended == 3
    assert broke_before.streak.ended == 0


async def test_the_record_to_beat_is_the_longest_streak_before_the_current_one(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(updated_at=datetime(2026, 11, 10, tzinfo=UTC))
    # Both cared on the 12th to the 15th, nobody on the 16th; then the 17th to the 21st.
    for day in (12, 13, 14, 15, 17, 18, 19, 20, 21):
        await pets(db, couple, couple.alice, datetime(2026, 11, day, 10, 0, tzinfo=UTC))
        await pets(db, couple, couple.bruno, datetime(2026, 11, day, 11, 0, tzinfo=UTC))
    now = FixedClock(datetime(2026, 11, 22, 12, 0, tzinfo=UTC))

    home = await get_home(couple.actor(couple.bruno), db=db, clock=now)

    assert (home.streak.current, home.streak.best, home.streak.to_beat) == (5, 5, 4)


async def test_today_and_the_best_streak_are_said_from_the_callers_side(
    couples: Couples, db: PostgresDatabase
) -> None:
    couple = await couples.create(updated_at=datetime(2026, 11, 19, tzinfo=UTC))
    # Both cared on the 20th and the 21st; on the 22nd only Alice did.
    for day in (20, 21):
        await pets(db, couple, couple.alice, datetime(2026, 11, day, 10, 0, tzinfo=UTC))
        await pets(db, couple, couple.bruno, datetime(2026, 11, day, 11, 0, tzinfo=UTC))
    await pets(db, couple, couple.alice, datetime(2026, 11, 22, 10, 0, tzinfo=UTC))
    now = FixedClock(datetime(2026, 11, 22, 12, 0, tzinfo=UTC))

    bruno = await get_home(couple.actor(couple.bruno), db=db, clock=now)
    alice = await get_home(couple.actor(couple.alice), db=db, clock=now)

    assert bruno.streak == Streak(
        current=2, best=2, today=TodayState.YOU_MISSING, ended=0, to_beat=0
    )
    assert alice.streak == Streak(
        current=2, best=2, today=TodayState.PARTNER_MISSING, ended=0, to_beat=0
    )
