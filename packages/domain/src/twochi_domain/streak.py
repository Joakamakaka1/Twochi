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
    the whole history, never less than `current`; `today` says who still has to care;
    `ended` is the length of the streak that broke yesterday, 0 when none did; `to_beat`
    is the record the current streak has to pass: the longest of the streaks that ended
    before it, 0 when there is none."""

    current: int
    best: int
    today: TodayState
    ended: int
    to_beat: int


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

    `ended` is the streak that has just broken: the run that ended the day before
    yesterday, when yesterday did not count. It does not wait for today, so it is the
    same whether or not today counts yet.

    `to_beat` is the longest streak among those that ended before the current one (all
    of them when there is no current one). The current streak is not part of it, even
    when it is already the longest, and it does not move when today starts to count.
    """
    both = {day for day in person & partner if day <= today}
    yesterday = today - timedelta(days=1)
    last = today if today in both else yesterday
    current = _run_ending(both, last)
    ended = 0 if yesterday in both else _run_ending(both, yesterday - timedelta(days=1))
    # The day before the current run is not in `both`, or the run would be longer.
    current_start = last - timedelta(days=current - 1)
    earlier = {day for day in both if day < current_start}
    return Streak(
        current=current,
        best=_longest_run(both),
        today=_today_state(person, partner, today),
        ended=ended,
        to_beat=_longest_run(earlier),
    )


def _longest_run(days: AbstractSet[date]) -> int:
    """The most days in a row in `days`; 0 when it is empty."""
    longest = 0
    run = 0
    previous: date | None = None
    for day in sorted(days):
        run = run + 1 if previous == day - timedelta(days=1) else 1
        longest = max(longest, run)
        previous = day
    return longest


def _run_ending(days: AbstractSet[date], last: date) -> int:
    """The days in a row in `days` that end on `last`; 0 when `last` is not in it."""
    run = 0
    while last in days:
        run += 1
        last -= timedelta(days=1)
    return run


def _today_state(
    person: AbstractSet[date], partner: AbstractSet[date], today: date
) -> TodayState:
    if today in person:
        return TodayState.COUNTED if today in partner else TodayState.PARTNER_MISSING
    return TodayState.YOU_MISSING if today in partner else TodayState.BOTH_MISSING
