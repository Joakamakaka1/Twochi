"""The retuned numbers (ADR 0024) keep their intent: care that is attentive shows.

A week with the engine alone, no mocks: a caretaker who visits three times a day, puts
the pet to bed at night and fills what is low. The pet should not greet them sad in the
morning and should be sad (or sick) only a small part of the time.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from twochi_domain.care import PETTING_WINDOW, Applied, CareAction, Rejected, apply_care
from twochi_domain.catalog import ActivityKey, Affinity, FoodKey, ItemKey
from twochi_domain.ids import CoupleId, PetId, UserId
from twochi_domain.needs import Need, NeedState
from twochi_domain.pet import BIRTH_NEED_VALUE, Mood, Pet, read_pet

ALICE = UserId(UUID("00000000-0000-4000-8000-00000000000a"))
BRUNO = UserId(UUID("00000000-0000-4000-8000-00000000000b"))

# A Monday, with the local time treated as UTC.
MONDAY = datetime(2026, 12, 7, tzinfo=UTC)
DAYS = 7
SAMPLE_EVERY = timedelta(minutes=15)
# Between two taps the caretaker reads the answer.
TAP_EVERY = timedelta(seconds=4)
# What the caretaker fills a need up to, when it is below.
FILL_TO = 75.0
PLAYS_PER_VISIT = 6
PETTINGS_PER_VISIT = 3


@dataclass(frozen=True, slots=True)
class Visit:
    """When the caretaker opens the app in a day, and what they do at the end."""

    at: timedelta
    morning: bool = False
    puts_to_bed: bool = False


# 8:00 and 14:00, and at 22:30 they put the pet to bed.
VISITS = (
    Visit(timedelta(hours=8), morning=True),
    Visit(timedelta(hours=14)),
    Visit(timedelta(hours=22, minutes=30), puts_to_bed=True),
)
SAD_MOODS = {Mood.SAD, Mood.SICK}
MAX_SAD_SHARE = 0.10


def asleep_with_the_routine_running() -> Pet:
    """A pet at the birth value in every need, in bed since the Sunday night before.

    This is the normal state of a caretaker who puts the pet to bed every night; the
    ADR also gives the figures when the first night is spent awake.
    """
    return Pet(
        id=PetId(UUID("00000000-0000-4000-8000-0000000000f1")),
        couple_id=CoupleId(UUID("00000000-0000-4000-8000-0000000000c1")),
        represents_user_id=ALICE,
        caretaker_user_id=BRUNO,
        name="Ali",
        model_key="ali",
        needs={n: NeedState(value=BIRTH_NEED_VALUE, updated_at=MONDAY) for n in Need},
        asleep=True,
        sick_since=None,
    )


class Caretaker:
    """Fills what is low and pets three times, tap by tap, through the real engine."""

    def __init__(self, pet: Pet) -> None:
        self.pet = pet
        self._pettings: list[datetime] = []

    def _value(self, need: Need, now: datetime) -> float:
        return read_pet(self.pet, now=now).needs[need].value

    def _do(self, action: CareAction, now: datetime, item: ItemKey | None) -> bool:
        recent = sum(1 for t in self._pettings if now - PETTING_WINDOW < t <= now)
        outcome = apply_care(
            self.pet,
            action,
            item=item,
            affinity=Affinity.NEUTRAL,
            actor=BRUNO,
            now=now,
            recent_effective_pets=recent,
        )
        if isinstance(outcome, Rejected):
            return False
        assert isinstance(outcome, Applied)
        self.pet = outcome.pet
        if action is CareAction.PET and outcome.effective:
            self._pettings.append(now)
        return True

    def visit(self, now: datetime, *, put_to_bed: bool) -> None:
        if self.pet.asleep:
            self._do(CareAction.WAKE, now, None)
            now += TAP_EVERY
        while self._value(Need.HUNGER, now) < FILL_TO:
            self._do(CareAction.FEED, now, FoodKey.TORTILLA)
            now += TAP_EVERY
        if self._value(Need.HYGIENE, now) < FILL_TO:
            self._do(CareAction.BATHE, now, None)
            now += TAP_EVERY
        for _ in range(PLAYS_PER_VISIT):
            if self._value(Need.FUN, now) >= FILL_TO:
                break
            if not self._do(CareAction.PLAY, now, ActivityKey.BALL):
                break
            now += TAP_EVERY
        for _ in range(PETTINGS_PER_VISIT):
            self._do(CareAction.PET, now, None)
            now += TAP_EVERY
        if put_to_bed:
            self._do(CareAction.SLEEP, now, None)


def attentive_week() -> tuple[list[Mood], list[Mood]]:
    """The mood every quarter hour of the week, and the one met each morning."""
    visits = [
        (MONDAY + timedelta(days=day) + visit.at, visit)
        for day in range(DAYS)
        for visit in VISITS
    ]
    caretaker = Caretaker(asleep_with_the_routine_running())
    sampled: list[Mood] = []
    greeted: list[Mood] = []
    moment = MONDAY
    while moment < MONDAY + timedelta(days=DAYS):
        while visits and visits[0][0] <= moment:
            visit_at, visit = visits.pop(0)
            if visit.morning:
                greeted.append(read_pet(caretaker.pet, now=visit_at).mood)
            caretaker.visit(visit_at, put_to_bed=visit.puts_to_bed)
        sampled.append(read_pet(caretaker.pet, now=moment).mood)
        moment += SAMPLE_EVERY
    return sampled, greeted


def share(moods: list[Mood], among: Callable[[Mood], bool]) -> float:
    return sum(1 for mood in moods if among(mood)) / len(moods)


def test_the_attentive_caretaker_is_never_greeted_by_a_sad_pet_in_the_morning() -> None:
    _, greeted = attentive_week()

    assert len(greeted) == DAYS
    assert not [mood for mood in greeted if mood in SAD_MOODS]


def test_the_attentive_caretaker_finds_the_pet_sad_only_a_small_part_of_the_week() -> (
    None
):
    sampled, _ = attentive_week()

    assert share(sampled, lambda mood: mood in SAD_MOODS) <= MAX_SAD_SHARE
