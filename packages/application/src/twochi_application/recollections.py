"""The Recuerdos screen (GLOSSARY.md, «Recuerdos»): what the pet a person cares for
keeps of what they told it, what their partner shared with the pet that represents
them, and sharing a memory or taking it back.

Only the person who told a memory decides who reads it and whether it is forgotten.
Forgetting one retires it with what it came from and what cites it (ADR 0030); the
worker deletes it for good thirty days later (`twochi_application.memories.sweep`).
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
    may_forget,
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


@dataclass(frozen=True, slots=True)
class ForgetMemory:
    """Ask the pet to forget a memory the actor told."""

    actor: UserActor
    memory_id: MemoryId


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


async def forget_memory(cmd: ForgetMemory, *, db: Database) -> None:
    """Forget the memory: it is retired, the messages it came from are marked forgotten
    (they stay in the history of whoever wrote them, and nothing else reads them), the
    memories that cite those messages are retired with it and the rolling summary of the
    conversation is dropped, so that it is rebuilt from what is left. One transaction.

    Only who told a memory, while it is active, may forget it, and also after the
    extraction dropped it (`dropped`): it is retired but what it came from is still
    there, so the rest is done all the same, without touching its own `deleted_at`. Any
    other case is MemoryNotFoundError, as if it did not exist, and nothing changes. The
    database says the same through its policies; this is the rule they must also meet.
    Forgetting a memory the same person already forgot (`forgotten`: retired and what
    it came from forgotten) changes nothing and does not fail: a repeated `DELETE`
    answers as the first (ADR 0017). A memory replaced meanwhile, by another
    conversation, is not found either (ADR 0030).
    """
    async with db.transaction(cmd.actor) as tx:
        memory = await tx.recollections.get(cmd.memory_id)
        if (
            memory is not None
            and memory.forgotten
            and memory.speaker == cmd.actor.user_id
        ):
            return
        if memory is None or not may_forget(memory, cmd.actor.user_id):
            raise MemoryNotFoundError
        if not await tx.recollections.forget(cmd.memory_id, cmd.actor.user_id):
            raise MemoryNotFoundError
