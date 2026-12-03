"""The memories at the HTTP edge (the Recuerdos screen): the caller's own and what their
partner shared with their pet, nothing else.

No schema here carries who told a memory, the pet it is on, its vector or its sources:
only the sentence, who may read it and when it was kept.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from twochi_application.actors import UserActor
from twochi_application.recollections import (
    ChangeMemoryVisibility,
    ForgetMemory,
)
from twochi_domain.ids import MemoryId
from twochi_domain.memory import KeptMemory, Recollections, Visibility


class MemoryOut(BaseModel):
    """A memory as the caller reads it."""

    id: UUID
    content: str
    visibility: Visibility
    created_at: datetime


class MemoriesOut(BaseModel):
    """What the caller told the pet they care for (`mine`, shared or not) and, in read
    only, what their partner shared with the pet that represents them. Both newest
    first; the partner's private memories are in neither."""

    mine: list[MemoryOut]
    shared_with_my_pet: list[MemoryOut]


class VisibilityIn(BaseModel):
    """Who reads the memory from now on: `couple` shares it, `speaker` takes it back."""

    visibility: Visibility


def memory_out(memory: KeptMemory) -> MemoryOut:
    """Map a memory to the response."""
    return MemoryOut(
        id=memory.id,
        content=memory.content,
        visibility=memory.visibility,
        created_at=memory.created_at,
    )


def memories_out(recollections: Recollections) -> MemoriesOut:
    """Map the use case's result to the response."""
    return MemoriesOut(
        mine=[memory_out(memory) for memory in recollections.mine],
        shared_with_my_pet=[
            memory_out(memory) for memory in recollections.shared_with_my_pet
        ],
    )


def visibility_command(
    actor: UserActor, memory_id: UUID, body: VisibilityIn
) -> ChangeMemoryVisibility:
    """Map the request to the use case's command."""
    return ChangeMemoryVisibility(
        actor=actor, memory_id=MemoryId(memory_id), visibility=body.visibility
    )


def forget_command(actor: UserActor, memory_id: UUID) -> ForgetMemory:
    """Map the request to the use case's command."""
    return ForgetMemory(actor=actor, memory_id=MemoryId(memory_id))
