"""Casa at the HTTP edge: the response schema and its mapping from the domain."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from twochi_api.catalogue import AffinityByItem
from twochi_application.home import Home
from twochi_domain.needs import Need
from twochi_domain.pet import Mood, NeedReading, PetReading
from twochi_domain.streak import TodayState


class NeedOut(BaseModel):
    """A need at `updated_at` and its hourly change; the front interpolates."""

    value: float
    updated_at: datetime
    rate_per_hour: float


class NeedsOut(BaseModel):
    hunger: NeedOut
    energy: NeedOut
    hygiene: NeedOut
    fun: NeedOut
    affection: NeedOut


class PetOut(BaseModel):
    id: UUID
    name: str
    model_key: str
    asleep: bool
    mood: Mood
    needs: NeedsOut


class HomePetOut(PetOut):
    """The pet the caller cares for, with the tastes they discovered: for each item they
    gave, the affinity seen the last time. Never the pet's tastes (ADR 0015)."""

    discovered: AffinityByItem


class StreakOut(BaseModel):
    """The couple's streak: the days in a row on which both people cared for their
    pet. Today does not break it while it has not ended.

    `best` is the longest streak the couple ever had, and `today` says, from the side
    of the caller, whether today already counts or who still has to care. `ended` is
    the length of the streak that broke yesterday (it ended the day before and
    yesterday did not count), 0 when none did. `to_beat` is the record the current
    streak has to pass: the longest of the streaks that ended before it, 0 when there
    is none."""

    current: int
    best: int
    today: TodayState
    ended: int
    to_beat: int


class HomeOut(BaseModel):
    """The pet the caller cares for, or null until both people have arrived, and the
    couple's streak, zero until they have cared."""

    pet: HomePetOut | None
    streak: StreakOut
    # Whether the chat answers: false while the API runs without a voice, as in
    # production before the real one (TWO-65). Casa shows no way into it then.
    chat_available: bool = False


def home_out(home: Home, *, chat_available: bool) -> HomeOut:
    """Map the use case's result to the response."""
    streak = StreakOut(
        current=home.streak.current,
        best=home.streak.best,
        today=home.streak.today,
        ended=home.streak.ended,
        to_beat=home.streak.to_beat,
    )
    if home.pet is None:
        return HomeOut(pet=None, streak=streak, chat_available=chat_available)
    pet = pet_out(home.pet)
    return HomeOut(
        pet=HomePetOut(**dict(pet), discovered=dict(home.discovered)),
        streak=streak,
        chat_available=chat_available,
    )


def pet_out(reading: PetReading) -> PetOut:
    """Map a pet as read at a moment to its response, the same in Casa and care."""

    def need(which: Need) -> NeedOut:
        return _need_out(reading.needs[which])

    return PetOut(
        id=reading.pet.id,
        name=reading.pet.name,
        model_key=reading.pet.model_key,
        asleep=reading.asleep,
        mood=reading.mood,
        needs=NeedsOut(
            hunger=need(Need.HUNGER),
            energy=need(Need.ENERGY),
            hygiene=need(Need.HYGIENE),
            fun=need(Need.FUN),
            affection=need(Need.AFFECTION),
        ),
    )


def _need_out(reading: NeedReading) -> NeedOut:
    return NeedOut(
        value=reading.value,
        updated_at=reading.updated_at,
        rate_per_hour=reading.rate_per_hour,
    )
