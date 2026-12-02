"""The memories as the Recuerdos screen shows them: hand-written SQL that returns domain
types. A person's token reads what it may under RLS (`speaker_read`) and changes only
`visibility` of the memories it told (migration 20261202170100). The vector, the hash
and the sources are never selected.
"""

from collections.abc import Sequence

from twochi_data.sql import (
    Connection,
    Row,
    bool_at,
    moment_at,
    optional_moment_at,
    text_at,
    uuid_at,
)
from twochi_domain.ids import MemoryId, PetId, UserId
from twochi_domain.memory import KeptMemory, MemoryKind, Visibility

_COLUMNS = """
  id, pet_id, speaker_user_id, visibility, kind, content, occurred_at, created_at,
  superseded_by is not null or deleted_at is not null as retired
"""

# Active ones, of these pets. The couple's and the person's policies narrow them to what
# the person may read; nothing here relies on them being the only guard.
_ACTIVE_ON = f"""
select {_COLUMNS}
from app.memories
where pet_id = any($1::uuid[])
  and superseded_by is null and deleted_at is null
order by created_at desc, id desc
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
    )
