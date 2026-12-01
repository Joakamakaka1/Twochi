"""The couple's streak: the days in a row on which both people cared for their pets."""

from collections.abc import Iterable
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from enum import StrEnum


class TodayState(StrEnum):
    """Whether today counts for the streak, said from the side of the person looking."""

    COUNTED = "counted"
    YOU_MISSING = "you_missing"
    PARTNER_MISSING = "partner_missing"
    BOTH_MISSING = "both_missing"


@dataclass(frozen=True, slots=True)
class Streak:
    """How the couple's streak stands. `current` is the days in a row that both cared,
    ending yesterday or, once both have cared, today; `best` is the longest such run in
    the whole history, never less than `current`; `today` says who still has to care."""

    current: int
    best: int
    today: TodayState


def local_day(instant: datetime, zone: tzinfo) -> date:
    """The day of `zone` on which the instant falls; it must carry its own offset.

    A day runs from one local midnight to the next, so the changes of hour only make
    it last 23 or 25 hours, never split it nor repeat it.
    """
    return instant.astimezone(zone).date()


def local_days(instants: Iterable[datetime], zone: tzinfo) -> frozenset[date]:
    """The days of `zone` on which any of the instants fall."""
    return frozenset(local_day(instant, zone) for instant in instants)


def couple_streak(
    person: AbstractSet[date], partner: AbstractSet[date], *, today: date
) -> Streak:
    """The streak of the days on which the two cared, as of `today` in their zone.

    `person` is whoever looks and `partner` the other one. Today never breaks the
    streak, as it has not ended: it counts only once both have cared. There is no day
    of grace: a day already over on which either did not care ends it. Days after
    `today` are ignored.
    """
    both = {day for day in person & partner if day <= today}
    day = today if today in both else today - timedelta(days=1)
    current = 0
    while day in both:
        current += 1
        day -= timedelta(days=1)
    best = 0
    run = 0
    previous: date | None = None
    for day in sorted(both):
        run = run + 1 if previous == day - timedelta(days=1) else 1
        best = max(best, run)
        previous = day
    return Streak(
        current=current, best=best, today=_today_state(person, partner, today)
    )


def _today_state(
    person: AbstractSet[date], partner: AbstractSet[date], today: date
) -> TodayState:
    if today in person:
        return TodayState.COUNTED if today in partner else TodayState.PARTNER_MISSING
    return TodayState.YOU_MISSING if today in partner else TodayState.BOTH_MISSING
