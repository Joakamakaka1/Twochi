"""The memories as the Recuerdos screen shows them: hand-written SQL that returns domain
types. A person's token reads what it may under RLS (`speaker_read`) and changes only
`visibility` of the memories it told (migration 20261202170100). The vector, the hash
and the sources are never selected.
"""

from collections.abc import Sequence
from typing import cast
from uuid import UUID

from twochi_data.sql import (
    Connection,
    Row,
    bool_at,
    int_at,
    moment_at,
    optional_moment_at,
    text_at,
    uuid_at,
)
from twochi_domain.ids import MemoryId, PetId, UserId
from twochi_domain.memory import KeptMemory, MemoryKind, Visibility

_COLUMNS = """
  id, pet_id, speaker_user_id, visibility, kind, content, occurred_at, created_at,
  superseded_by is not null or deleted_at is not null as retired,
  deleted_at is not null as forgotten
"""

# Active ones, of these pets. The couple's and the person's policies narrow them to what
# the person may read; nothing here relies on them being the only guard.
_ACTIVE_ON = f"""
select {_COLUMNS}
from app.memories
where pet_id = any($1::uuid[])
  and superseded_by is null and deleted_at is null
"""  # noqa: S608 - fixed column list

_GET = f"""
select {_COLUMNS}
from app.memories
where id = $1
"""  # noqa: S608 - fixed column list

# Only the speaker's and only while active: the policy `speaker_share` says the same,
# and a statement that finds no row changes nothing.
_SET_VISIBILITY = f"""
update app.memories
set visibility = $3
where id = $1 and speaker_user_id = $2
  and superseded_by is null and deleted_at is null
returning {_COLUMNS}
"""  # noqa: S608 - fixed column list

# Forgetting is one transaction, in this order. The conversations are locked first, as
# the extraction does, so that a memory the extraction stores meanwhile is seen by the
# sweep below (or the extraction sees the message forgotten). `$1` is the memory, `$2`
# the speaker; every statement runs as the person under RLS, so it reaches only what is
# theirs.
# The memory and the older versions it replaced, back along `superseded_by`: forgetting
# a memory is forgetting what it said before it was corrected too.
_CHAIN = """
with recursive chain as (
  select id, source_conversation_id, source_message_ids
  from app.memories
  where id = $1 and speaker_user_id = $2 and deleted_at is null
  union
  select m.id, m.source_conversation_id, m.source_message_ids
  from app.memories m join chain c on m.superseded_by = c.id
  where m.speaker_user_id = $2 and m.deleted_at is null
)
select id, source_conversation_id, source_message_ids from chain
"""

_LOCK_CONVERSATIONS = """
select id from app.conversations where id = any($1::uuid[]) order by id for update
"""

# What the memory came from, with the pet's answer to each of those messages and the
# message each pet's answer replies to: a sentence the person said may be in the answer
# and the other way round.
_FORGOTTEN_MESSAGES = """
select m.id
from app.messages m
where m.user_id = $2
  and (m.id = any($1::bigint[])
       or m.reply_to = any($1::bigint[])
       or m.id in (select reply_to from app.messages
                   where id = any($1::bigint[]) and reply_to is not null))
"""

# The memory and its older versions, and every other one of the person that cites one
# of those messages, replaced or not: what was forgotten is in none of them. A shared
# one goes private in the same statement (the table says a forgotten memory is private),
# so the partner reads none of them.
_RETIRE_MEMORIES = """
update app.memories
set deleted_at = now(), visibility = 'speaker'
where speaker_user_id = $2 and deleted_at is null
  and (id = any($1::uuid[]) or source_message_ids && $3::bigint[])
"""

# The trigger of the table drops the summary of each conversation and marks it.
_MARK_FORGOTTEN = """
update app.messages
set forgotten_at = now()
where id = any($1::bigint[]) and forgotten_at is null
"""


class PostgresRecollectionRepository:
    """Memories as the transaction's actor may read and share them under RLS."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def active_on(self, pet_ids: Sequence[PetId]) -> Sequence[KeptMemory]:
        """The active memories of these pets that the person may read."""
        if not pet_ids:
            return ()
        rows = await self._connection.fetch(_ACTIVE_ON, list(pet_ids))
        return tuple(_to_memory(row) for row in rows)

    async def get(self, memory_id: MemoryId) -> KeptMemory | None:
        """A memory the person may read, retired or not; None if unknown or hidden."""
        rows = await self._connection.fetch(_GET, memory_id)
        return _to_memory(rows[0]) if rows else None

    async def set_visibility(
        self, memory_id: MemoryId, speaker: UserId, visibility: Visibility
    ) -> KeptMemory | None:
        """Change who reads a memory that `speaker` told and that is still active;
        None if there is none."""
        rows = await self._connection.fetch(
            _SET_VISIBILITY, memory_id, speaker, visibility.value
        )
        return _to_memory(rows[0]) if rows else None

    async def forget(self, memory_id: MemoryId, speaker: UserId) -> bool:
        """Forget a memory `speaker` told, with the messages it came from and every
        memory of theirs that cites them; False, and nothing changed, if there is none.
        The caller's transaction makes it all or nothing."""
        chain = await self._connection.fetch(_CHAIN, memory_id, speaker)
        memories = [uuid_at(row, "id") for row in chain]
        if memory_id not in memories:
            return False
        conversations = {
            cast(UUID, row["source_conversation_id"])
            for row in chain
            if row["source_conversation_id"] is not None
        }
        if conversations:
            await self._connection.fetch(_LOCK_CONVERSATIONS, sorted(conversations))
        sources = [
            source
            for row in chain
            for source in cast(list[int], row["source_message_ids"])
        ]
        messages = await self._connection.fetch(_FORGOTTEN_MESSAGES, sources, speaker)
        ids = [int_at(row, "id") for row in messages]
        await self._connection.execute(_RETIRE_MEMORIES, memories, speaker, ids)
        await self._connection.execute(_MARK_FORGOTTEN, ids)
        return True


def _to_memory(row: Row) -> KeptMemory:
    speaker = row["speaker_user_id"]
    return KeptMemory(
        id=MemoryId(uuid_at(row, "id")),
        pet_id=PetId(uuid_at(row, "pet_id")),
        speaker=None if speaker is None else UserId(uuid_at(row, "speaker_user_id")),
        visibility=Visibility(text_at(row, "visibility")),
        kind=MemoryKind(text_at(row, "kind")),
        content=text_at(row, "content"),
        occurred_at=optional_moment_at(row, "occurred_at"),
        created_at=moment_at(row, "created_at"),
        retired=bool_at(row, "retired"),
        forgotten=bool_at(row, "forgotten"),
    )
