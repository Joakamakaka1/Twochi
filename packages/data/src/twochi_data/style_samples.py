"""The Ficha's style samples: hand-written SQL that returns domain types.

RLS decides what each person reads and writes (migration 20261129000100): a sample only
ever comes back to its author, except through the turn's scoped function.
"""

from collections.abc import Sequence
from datetime import datetime

from twochi_application.ports import NewStyleSample
from twochi_data.sql import (
    Connection,
    Row,
    moment_at,
    optional_moment_at,
    text_at,
    uuid_at,
)
from twochi_domain.ids import PetId, StyleSampleId, UserId
from twochi_domain.persona import StyleSample

_COLUMNS = "id, pet_id, author_user_id, content, created_at, deleted_at"

_OF = f"""
select {_COLUMNS}
from app.style_samples
where pet_id = $1 and deleted_at is null
order by created_at, id
"""  # noqa: S608 - fixed column list

_GET = f"select {_COLUMNS} from app.style_samples where id = $1"  # noqa: S608

_BY_KEY = f"""
select {_COLUMNS}
from app.style_samples
where author_user_id = $1 and idempotency_key = $2
"""  # noqa: S608 - fixed column list

# The couple comes from the pet, so the caller never names it. A second insert with the
# same key waits for the first to commit and then adds nothing.
_ADD = f"""
insert into app.style_samples
  (couple_id, pet_id, author_user_id, content, idempotency_key, created_at)
select p.couple_id, p.id, $2, $3, $4, $5
from app.pets p
where p.id = $1
on conflict (author_user_id, idempotency_key) do nothing
returning {_COLUMNS}
"""  # noqa: S608 - fixed column list

_DELETE = """
update app.style_samples set deleted_at = $2
where id = $1 and deleted_at is null
"""

# The policy of the worker's role says the same, with the database's own clock.
_PURGE = """
delete from app.style_samples
where deleted_at < $1
returning id
"""

# Through the function scoped to the caretaker and the render (ADR 0018): the only
# query that sees the samples of someone else, and only to render the Ficha.
_FOR_TURN = f"select {_COLUMNS} from app.style_samples_for_turn($1)"  # noqa: S608


class PostgresStyleSampleRepository:
    """The style samples the transaction's actor may see under RLS: their own."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def of(self, pet_id: PetId) -> Sequence[StyleSample]:
        """The samples on the pet that are not deleted, in the order pasted."""
        rows = await self._connection.fetch(_OF, pet_id)
        return tuple(_to_sample(row) for row in rows)

    async def get(self, sample_id: StyleSampleId) -> StyleSample | None:
        """A sample by its id, deleted or not; None if hidden."""
        rows = await self._connection.fetch(_GET, sample_id)
        return _to_sample(rows[0]) if rows else None

    async def add(
        self, sample: NewStyleSample, *, at: datetime, idempotency_key: str
    ) -> StyleSample | None:
        """Store a new sample; None if its author already used the key."""
        rows = await self._connection.fetch(
            _ADD,
            sample.pet_id,
            sample.author_user_id,
            sample.content,
            idempotency_key,
            at,
        )
        return _to_sample(rows[0]) if rows else None

    async def by_key(self, author: UserId, idempotency_key: str) -> StyleSample | None:
        """The sample the author added with this key, if any."""
        rows = await self._connection.fetch(_BY_KEY, author, idempotency_key)
        return _to_sample(rows[0]) if rows else None

    async def delete(self, sample_id: StyleSampleId, *, at: datetime) -> bool:
        """Mark a sample not deleted as deleted; False if none changed."""
        status = await self._connection.execute(_DELETE, sample_id, at)
        # asyncpg returns the command tag, such as `UPDATE 1`.
        return status != "UPDATE 0"

    async def purge(self, *, deleted_before: datetime) -> int:
        """Delete for good the samples deleted before `deleted_before`; how many."""
        rows = await self._connection.fetch(_PURGE, deleted_before)
        return len(rows)

    async def for_turn(self, pet_id: PetId) -> Sequence[StyleSample]:
        """The pet's samples, only for its caretaker and only to render the Ficha for
        the voice (ADR 0018)."""
        rows = await self._connection.fetch(_FOR_TURN, pet_id)
        return tuple(_to_sample(row) for row in rows)


def _to_sample(row: Row) -> StyleSample:
    return StyleSample(
        id=StyleSampleId(uuid_at(row, "id")),
        pet_id=PetId(uuid_at(row, "pet_id")),
        author_user_id=UserId(uuid_at(row, "author_user_id")),
        content=text_at(row, "content"),
        created_at=moment_at(row, "created_at"),
        deleted_at=optional_moment_at(row, "deleted_at"),
    )
