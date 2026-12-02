from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from twochi_domain.streak import Streak, TodayState, couple_streak, local_days

MADRID = ZoneInfo("Europe/Madrid")
TODAY = date(2026, 11, 22)


def days_back(*offsets: int) -> frozenset[date]:
    """The days `offsets` before today: 0 is today, 1 is yesterday."""
    return frozenset(TODAY - timedelta(days=offset) for offset in offsets)


def streak(person: frozenset[date], partner: frozenset[date]) -> int:
    return couple_streak(person, partner, today=TODAY).current


# The streak: consecutive days on which both cared.


def test_a_couple_that_never_cared_has_no_streak() -> None:
    assert couple_streak(frozenset(), frozenset(), today=TODAY) == Streak(
        current=0, best=0, today=TodayState.BOTH_MISSING, ended=0
    )


def test_consecutive_days_of_both_make_the_streak() -> None:
    both = days_back(0, 1, 2, 3)

    assert streak(both, both) == 4


def test_a_closed_day_on_which_one_did_not_care_breaks_the_streak() -> None:
    # Alice cared every day; Bruno missed two days ago, so only yesterday and today
    # count.
    alice = days_back(0, 1, 2, 3, 4)
    bruno = days_back(0, 1, 3, 4)

    assert streak(alice, bruno) == 2


def test_a_closed_day_on_which_neither_cared_breaks_the_streak() -> None:
    both = days_back(0, 1, 3, 4)

    assert streak(both, both) == 2


def test_a_day_on_which_only_one_cared_does_not_count() -> None:
    assert streak(days_back(0, 1, 2), days_back(2)) == 0


def test_the_days_do_not_have_to_be_the_same_ones_for_each_person_to_count() -> None:
    # Only the days both cared on count, not the days each one cared on.
    assert streak(days_back(1, 3, 5), days_back(2, 4, 6)) == 0


# Today does not break the streak while it has not ended.


def test_today_without_care_does_not_break_the_streak() -> None:
    both = days_back(1, 2, 3)

    assert streak(both, both) == 3


def test_today_with_only_one_of_the_two_does_not_break_the_streak() -> None:
    both = days_back(1, 2, 3)

    assert streak(both | days_back(0), both) == 3
    assert streak(both, both | days_back(0)) == 3


def test_when_both_care_today_today_adds_to_the_streak() -> None:
    both = days_back(1, 2, 3)

    assert streak(both | days_back(0), both | days_back(0)) == 4


def test_a_couple_that_only_cared_today_has_a_streak_of_one() -> None:
    assert streak(days_back(0), days_back(0)) == 1


def test_a_couple_in_which_only_one_cared_today_has_no_streak() -> None:
    assert streak(days_back(0), frozenset()) == 0


def test_days_after_today_are_ignored() -> None:
    tomorrow = frozenset({TODAY + timedelta(days=1)})
    both = days_back(1, 2)

    assert streak(both | tomorrow, both | tomorrow) == 2


def test_a_streak_goes_back_as_far_as_the_days_go() -> None:
    both = frozenset(TODAY - timedelta(days=offset) for offset in range(1, 400))

    assert streak(both, both) == 399


# The best streak: the longest run of days both cared on, over the whole history.


def best(person: frozenset[date], partner: frozenset[date]) -> int:
    return couple_streak(person, partner, today=TODAY).best


def test_a_couple_that_never_cared_has_no_best_streak() -> None:
    assert best(frozenset(), frozenset()) == 0


def test_the_best_streak_is_a_longer_run_that_broke_in_the_past() -> None:
    # A run of five days, a gap, then the current run of two.
    both = days_back(0, 1, 3, 4, 5, 6, 7)

    assert streak(both, both) == 2
    assert best(both, both) == 5


def test_the_best_streak_is_the_current_one_when_it_is_the_longest() -> None:
    both = days_back(0, 1, 2, 3, 5, 6)

    assert streak(both, both) == 4
    assert best(both, both) == 4


def test_the_best_streak_survives_a_broken_current_one() -> None:
    # The run of three ended days ago and nothing since.
    both = days_back(5, 6, 7)

    assert streak(both, both) == 0
    assert best(both, both) == 3


def test_the_best_streak_counts_only_the_days_both_cared_on() -> None:
    assert best(days_back(1, 2, 3, 4), days_back(2, 3)) == 2


def test_the_best_streak_does_not_count_today_until_both_have_cared() -> None:
    both = days_back(1, 2)

    assert best(both | days_back(0), both) == 2
    assert best(both | days_back(0), both | days_back(0)) == 3


def test_the_best_streak_ignores_days_after_today_state() -> None:
    tomorrow = frozenset({TODAY + timedelta(days=1), TODAY + timedelta(days=2)})
    both = days_back(1)

    assert best(both | tomorrow, both | tomorrow) == 1


# The streak that just ended: the one that broke yesterday, by ending the day before.


def ended(person: frozenset[date], partner: frozenset[date]) -> int:
    return couple_streak(person, partner, today=TODAY).ended


def test_a_couple_that_never_cared_has_no_ended_streak() -> None:
    assert ended(frozenset(), frozenset()) == 0


def test_the_streak_that_ended_the_day_before_yesterday_broke_yesterday() -> None:
    both = days_back(2, 3, 4, 5, 6, 7, 8)

    assert streak(both, both) == 0
    assert ended(both, both) == 7


def test_a_streak_that_broke_before_yesterday_is_no_longer_the_one_that_ended() -> None:
    assert ended(days_back(3, 4, 5), days_back(3, 4, 5)) == 0


def test_a_streak_still_going_has_not_ended() -> None:
    both = days_back(1, 2, 3)

    assert ended(both, both) == 0


def test_the_ended_streak_counts_only_the_days_both_cared_on() -> None:
    assert ended(days_back(2, 3, 4), days_back(2, 3)) == 2


def test_the_ended_streak_is_said_whether_or_not_today_counts_yet() -> None:
    both = days_back(2, 3, 4)

    assert ended(both, both) == 3
    assert ended(both | days_back(0), both) == 3
    assert ended(both | days_back(0), both | days_back(0)) == 3


def test_the_ended_streak_ignores_days_after_today() -> None:
    tomorrow = frozenset({TODAY + timedelta(days=1), TODAY + timedelta(days=2)})
    both = days_back(2, 3)

    assert ended(both | tomorrow, both | tomorrow) == 2


def test_the_ended_streak_is_the_run_that_ended_not_the_best_one() -> None:
    both = days_back(2, 3, 5, 6, 7, 8)

    assert ended(both, both) == 2
    assert best(both, both) == 4


# The record to beat: the longest streak among those that ended before the current one.


def to_beat(person: frozenset[date], partner: frozenset[date]) -> int:
    return couple_streak(person, partner, today=TODAY).to_beat


def test_a_couple_that_never_cared_has_no_record_to_beat() -> None:
    assert to_beat(frozenset(), frozenset()) == 0


def test_the_first_streak_has_no_record_to_beat() -> None:
    both = days_back(1, 2, 3, 4)

    assert streak(both, both) == 4
    assert to_beat(both, both) == 0


def test_a_streak_that_has_only_just_begun_has_no_record_to_beat() -> None:
    both = days_back(0)

    assert to_beat(both, both) == 0


def test_the_record_to_beat_is_the_streak_that_came_before_the_current_one() -> None:
    # A run of five days, a gap, then the current run of two.
    both = days_back(0, 1, 3, 4, 5, 6, 7)

    assert streak(both, both) == 2
    assert to_beat(both, both) == 5


def test_the_record_to_beat_is_the_longest_of_the_earlier_streaks() -> None:
    # Runs of two, four and three days, oldest first, and the current run of one.
    both = days_back(1, 3, 4, 5, 6, 8, 9, 10, 12, 13)

    assert streak(both, both) == 1
    assert to_beat(both, both) == 4


def test_the_record_to_beat_stays_the_earlier_streak_once_the_current_one_passes_it() -> (
    None
):
    # The earlier run of three, and a current one of five that is already the best.
    both = days_back(0, 1, 2, 3, 4, 6, 7, 8)

    assert streak(both, both) == 5
    assert best(both, both) == 5
    assert to_beat(both, both) == 3


def test_the_record_to_beat_is_the_best_when_the_current_streak_is_broken() -> None:
    both = days_back(4, 5, 6, 7)

    assert streak(both, both) == 0
    assert to_beat(both, both) == 4


def test_the_record_to_beat_is_the_same_whether_or_not_today_counts_yet() -> None:
    both = days_back(1, 2, 4, 5, 6)

    assert to_beat(both, both) == 3
    assert to_beat(both | days_back(0), both) == 3
    assert to_beat(both | days_back(0), both | days_back(0)) == 3


def test_the_record_to_beat_is_the_same_when_today_starts_a_new_streak() -> None:
    both = days_back(3, 4, 5, 6)

    assert to_beat(both, both) == 4
    assert to_beat(both | days_back(0), both | days_back(0)) == 4


def test_the_record_to_beat_counts_only_the_days_both_cared_on() -> None:
    assert to_beat(days_back(1, 4, 5, 6), days_back(1, 4, 5)) == 2


def test_the_record_to_beat_ignores_days_after_today() -> None:
    tomorrow = frozenset({TODAY + timedelta(days=1), TODAY + timedelta(days=2)})
    both = days_back(1, 2, 4, 5, 6)

    assert to_beat(both | tomorrow, both | tomorrow) == 3


# Today, said from the side of whoever looks: it counts, they miss it, their partner
# misses it or both do.


def today_of(person: frozenset[date], partner: frozenset[date]) -> TodayState:
    return couple_streak(person, partner, today=TODAY).today


def test_today_counts_once_both_have_cared() -> None:
    assert today_of(days_back(0), days_back(0)) == TodayState.COUNTED


def test_today_is_missing_for_the_person_when_only_the_partner_cared() -> None:
    assert today_of(days_back(1), days_back(0, 1)) == TodayState.YOU_MISSING


def test_today_is_missing_for_the_partner_when_only_the_person_cared() -> None:
    assert today_of(days_back(0, 1), days_back(1)) == TodayState.PARTNER_MISSING


def test_today_is_missing_for_both_when_neither_has_cared() -> None:
    assert today_of(days_back(1), days_back(1)) == TodayState.BOTH_MISSING


def test_the_two_sides_of_the_same_couple_see_the_opposite_missing() -> None:
    alice = days_back(0)
    bruno = frozenset[date]()

    assert today_of(alice, bruno) == TodayState.PARTNER_MISSING
    assert today_of(bruno, alice) == TodayState.YOU_MISSING


def test_the_days_before_today_do_not_say_who_misses_it() -> None:
    assert today_of(days_back(1, 2, 3), frozenset()) == TodayState.BOTH_MISSING


# From instants to the days of the couple's zone.


def test_an_instant_is_the_day_of_the_couples_zone() -> None:
    # 23:30 UTC on the 21st is already 00:30 of the 22nd in Madrid, in winter.
    instant = datetime(2026, 11, 21, 23, 30, tzinfo=UTC)

    assert local_days([instant], MADRID) == {date(2026, 11, 22)}
    assert local_days([instant], UTC) == {date(2026, 11, 21)}


def test_the_day_changes_at_the_local_midnight() -> None:
    last_second = datetime(2026, 11, 22, 22, 59, 59, tzinfo=UTC)
    first_second = datetime(2026, 11, 22, 23, 0, 0, tzinfo=UTC)

    assert local_days([last_second], MADRID) == {date(2026, 11, 22)}
    assert local_days([first_second], MADRID) == {date(2026, 11, 23)}


def test_several_instants_of_a_day_are_one_day() -> None:
    morning = datetime(2026, 11, 22, 8, 0, tzinfo=UTC)
    evening = datetime(2026, 11, 22, 21, 0, tzinfo=UTC)

    assert local_days([morning, evening], MADRID) == {date(2026, 11, 22)}


def test_a_summer_day_runs_two_hours_off_utc() -> None:
    # In July Madrid is UTC+2: 22:00 UTC is already the next day.
    before = datetime(2026, 7, 14, 21, 59, tzinfo=UTC)
    after = datetime(2026, 7, 14, 22, 0, tzinfo=UTC)

    assert local_days([before], MADRID) == {date(2026, 7, 14)}
    assert local_days([after], MADRID) == {date(2026, 7, 15)}


def test_the_spring_change_of_hour_keeps_a_day_of_23_hours_whole() -> None:
    # 29 March 2026: at 02:00 the clocks went to 03:00, so the day lasted 23 hours,
    # from 23:00 UTC on the 28th to 22:00 UTC on the 29th.
    start = datetime(2026, 3, 28, 23, 0, tzinfo=UTC)
    end = datetime(2026, 3, 29, 21, 59, tzinfo=UTC)
    next_day = datetime(2026, 3, 29, 22, 0, tzinfo=UTC)

    assert local_days([start, end], MADRID) == {date(2026, 3, 29)}
    assert local_days([next_day], MADRID) == {date(2026, 3, 30)}


def test_the_autumn_change_of_hour_keeps_a_day_of_25_hours_whole() -> None:
    # 25 October 2026: at 03:00 the clocks went back to 02:00, so the day lasted 25
    # hours, from 22:00 UTC on the 24th to 23:00 UTC on the 25th.
    start = datetime(2026, 10, 24, 22, 0, tzinfo=UTC)
    end = datetime(2026, 10, 25, 22, 59, tzinfo=UTC)
    before = datetime(2026, 10, 24, 21, 59, tzinfo=UTC)
    after = datetime(2026, 10, 25, 23, 0, tzinfo=UTC)

    assert local_days([start, end], MADRID) == {date(2026, 10, 25)}
    assert local_days([before], MADRID) == {date(2026, 10, 24)}
    assert local_days([after], MADRID) == {date(2026, 10, 26)}


def test_a_streak_runs_through_the_changes_of_hour_without_breaking_or_doubling() -> (
    None
):
    # One care at noon each day, from the 27th of March to the 1st of April, across the
    # spring change: six days, six days of streak.
    noon = datetime(2026, 3, 27, 11, 0, tzinfo=UTC)
    instants = [noon + timedelta(days=offset) for offset in range(6)]
    days = local_days(instants, MADRID)

    assert couple_streak(days, days, today=date(2026, 4, 1)).current == 6
