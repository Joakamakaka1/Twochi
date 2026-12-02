"""The Recuerdos screen (GLOSSARY.md, «Recuerdos»): what the pet a person cares for
keeps of what they told it, what their partner shared with the pet that represents
them, and sharing a memory or taking it back.

Only the person who told a memory decides who reads it. Forgetting one is a later
ticket's (TWO-124) and goes in this module too.
"""

from dataclasses import dataclass

from twochi_application.actors import UserActor
from twochi_application.ports import Database
from twochi_domain.errors import TwochiError
from twochi_domain.ids import MemoryId
from twochi_domain.memory import (
    KeptMemory,
    Recollections,
    Visibility,
    may_change_visibility,
    recollections_of,
)


class MemoryNotFoundError(TwochiError):
    """The memory is unknown, retired or not the actor's to change: they cannot tell
    which, nor whether it exists at all."""


@dataclass(frozen=True, slots=True)
class ChangeMemoryVisibility:
    """Share a memory with the couple (`couple`) or take it back (`speaker`)."""

    actor: UserActor
    memory_id: MemoryId
    visibility: Visibility


async def list_recollections(actor: UserActor, *, db: Database) -> Recollections:
    """What the actor told the pet they care for, and what their partner shared with the
    pet that represents them. Until both people are in, there are no pets and no
    memories."""
    async with db.transaction(actor) as tx:
        cared = await tx.pets.cared_by(actor.user_id)
        represented = await tx.pets.representing(actor.user_id)
        cares_for = cared.id if cared else None
        pets = [pet for pet in (cares_for, represented) if pet is not None]
        found = await tx.recollections.active_on(pets)
    return recollections_of(
        actor.user_id,
        cares_for=cares_for,
        represented_by=represented,
        memories=found,
    )


async def change_memory_visibility(
    cmd: ChangeMemoryVisibility, *, db: Database
) -> KeptMemory:
    """Set who reads the memory, and return it as stored. Setting what it already is
    changes nothing and does not fail.

    Only who told a memory, while it is active, may change it: any other case is
    MemoryNotFoundError, as if it did not exist. The database says the same through its
    policy; this is the rule the policy must also meet.
    """
    async with db.transaction(cmd.actor) as tx:
        memory = await tx.recollections.get(cmd.memory_id)
        if memory is None or not may_change_visibility(memory, cmd.actor.user_id):
            raise MemoryNotFoundError
        changed = await tx.recollections.set_visibility(
            cmd.memory_id, cmd.actor.user_id, cmd.visibility
        )
    if changed is None:
        raise MemoryNotFoundError
    return changed
