"""Casa: the pet a person cares for, as it is now."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from twochi_application.actors import UserActor
from twochi_application.ports import Clock, Database
from twochi_domain.catalog import Affinity, ItemKey
from twochi_domain.pet import PetReading, read_pet
from twochi_domain.streak import (
    Streak,
    TodayState,
    couple_streak,
    local_day,
    local_days,
)


@dataclass(frozen=True, slots=True)
class Home:
    """What Casa shows: the pet the person cares for, or None until it is born.

    `discovered` holds the tastes the caretaker discovered (GLOSSARY.md, «Gusto
    descubierto»): for each item they gave, the affinity seen the last time. It comes
    from the pet's events, never from its tastes, so a taste changed since shows only
    once that item is given again. No use case shows the caretaker the tastes themselves
    (ADR 0015).

    `streak` is the couple's (GLOSSARY.md, «Racha»); zero until there is a pet. Its
    `today` is said from the caretaker's side, who is the one looking.
    """

    pet: PetReading | None
    discovered: Mapping[ItemKey, Affinity] = field(
        default_factory=dict[ItemKey, Affinity]
    )
    streak: Streak = field(
        default_factory=lambda: Streak(
            current=0,
            best=0,
            today=TodayState.BOTH_MISSING,
            ended=0,
            to_beat=0,
        )
    )


async def get_home(actor: UserActor, *, db: Database, clock: Clock) -> Home:
    """Read the pet the actor cares for at the current moment."""
    async with db.transaction(actor) as tx:
        pet = await tx.pets.cared_by(actor.user_id)
        if pet is None:
            return Home(pet=None)
        discovered = await tx.events.last_reactions(pet.id)
        timezone = await tx.pets.timezone_of(pet.couple_id)
        care = await tx.events.care_instants(pet.couple_id)
    now = clock.now()
    # The days are the couple's own, so the streak is read in its zone.
    zone = ZoneInfo(timezone)
    streak = couple_streak(
        local_days(care.get(pet.caretaker_user_id, ()), zone),
        local_days(care.get(pet.represents_user_id, ()), zone),
        today=local_day(now, zone),
    )
    return Home(pet=read_pet(pet, now=now), discovered=discovered, streak=streak)
