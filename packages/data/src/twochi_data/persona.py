"""The Ficha's traits: hand-written SQL that returns domain types.

RLS decides what each person reads and writes (migration 20261128000100): a partner's
sensitive topic never comes back, and a trigger keeps each person to their own columns.
"""

from collections.abc import Sequence
from datetime import datetime

from twochi_application.ports import NewPersonaTrait
from twochi_data.sql import (
    Connection,
    Row,
    bool_at,
    moment_at,
    optional_moment_at,
    text_at,
    uuid_at,
)
from twochi_domain.ids import PetId, TraitId, UserId
from twochi_domain.persona import PersonaTrait, Perspective, TraitCategory

# Each query reads the person a trait is about from its pet: the one it represents.
_ABOUT = """
select t.id, t.pet_id, p.represents_user_id, t.author_user_id, t.perspective,
       t.category, t.content, t.is_active, t.created_at, t.deleted_at
from app.persona_traits t
join app.pets p on p.id = t.pet_id
where t.pet_id = $1 and t.deleted_at is null
order by t.created_at, t.id
"""

_GET = """
select t.id, t.pet_id, p.represents_user_id, t.author_user_id, t.perspective,
       t.category, t.content, t.is_active, t.created_at, t.deleted_at
from app.persona_traits t
join app.pets p on p.id = t.pet_id
where t.id = $1
"""

_BY_KEY = """
select t.id, t.pet_id, p.represents_user_id, t.author_user_id, t.perspective,
       t.category, t.content, t.is_active, t.created_at, t.deleted_at
from app.persona_traits t
join app.pets p on p.id = t.pet_id
where t.author_user_id = $1 and t.idempotency_key = $2
"""

# The couple comes from the pet, so the caller never names it. A second insert with the
# same key waits for the first to commit and then adds nothing.
_ADD = """
with added as (
  insert into app.persona_traits
    (couple_id, pet_id, author_user_id, perspective, category, content,
     idempotency_key, created_at)
  select p.couple_id, p.id, $2, $3, $4, $5, $6, $7
  from app.pets p
  where p.id = $1
  on conflict (author_user_id, idempotency_key) do nothing
  returning id, pet_id, author_user_id, perspective, category, content, is_active,
            created_at, deleted_at
)
select t.id, t.pet_id, p.represents_user_id, t.author_user_id, t.perspective,
       t.category, t.content, t.is_active, t.created_at, t.deleted_at
from added t
join app.pets p on p.id = t.pet_id
"""

# Through the function scoped to the caretaker and the render (ADR 0018): the only
# query that sees a partner's sensitive topics, and only to render the Ficha.
_FOR_TURN = """
select id, pet_id, represents_user_id, author_user_id, perspective, category, content,
       is_active, created_at, deleted_at
from app.persona_traits_for_turn($1)
"""

_EDIT = """
update app.persona_traits set content = $2
where id = $1 and deleted_at is null
"""

_SWITCH = """
update app.persona_traits set is_active = $2
where id = $1 and deleted_at is null
"""

_DELETE = """
update app.persona_traits set deleted_at = $2
where id = $1 and deleted_at is null
"""

# The policy of the worker's role says the same, with the database's own clock.
_PURGE = """
delete from app.persona_traits
where deleted_at < $1
returning id
"""


class PostgresPersonaTraitRepository:
    """The Ficha's traits the transaction's actor may see under RLS."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def about(self, pet_id: PetId) -> Sequence[PersonaTrait]:
        """The traits on the pet that are not deleted, in the order written."""
        rows = await self._connection.fetch(_ABOUT, pet_id)
        return tuple(_to_trait(row) for row in rows)

    async def get(self, trait_id: TraitId) -> PersonaTrait | None:
        """A trait by its id, deleted or not; None if hidden."""
        rows = await self._connection.fetch(_GET, trait_id)
        return _to_trait(rows[0]) if rows else None

    async def purge(self, *, deleted_before: datetime) -> int:
        """Delete for good the traits deleted before `deleted_before`; how many."""
        rows = await self._connection.fetch(_PURGE, deleted_before)
        return len(rows)

    async def add(
        self, trait: NewPersonaTrait, *, at: datetime, idempotency_key: str
    ) -> PersonaTrait | None:
        """Store a new trait; None if its author already used the key."""
        rows = await self._connection.fetch(
            _ADD,
            trait.pet_id,
            trait.author_user_id,
            trait.perspective.value,
            trait.category.value,
            trait.content,
            idempotency_key,
            at,
        )
        return _to_trait(rows[0]) if rows else None

    async def by_key(self, author: UserId, idempotency_key: str) -> PersonaTrait | None:
        """The trait the author added with this key, if any."""
        rows = await self._connection.fetch(_BY_KEY, author, idempotency_key)
        return _to_trait(rows[0]) if rows else None

    async def edit(self, trait_id: TraitId, content: str) -> bool:
        """Replace the content of a trait not deleted; False if none changed."""
        return _changed(await self._connection.execute(_EDIT, trait_id, content))

    async def switch(self, trait_id: TraitId, *, active: bool) -> bool:
        """Switch a trait not deleted off or on; False if none changed."""
        return _changed(await self._connection.execute(_SWITCH, trait_id, active))

    async def delete(self, trait_id: TraitId, *, at: datetime) -> bool:
        """Mark a trait not deleted as deleted; False if none changed."""
        return _changed(await self._connection.execute(_DELETE, trait_id, at))

    async def for_turn(self, pet_id: PetId) -> Sequence[PersonaTrait]:
        """Every active trait of the pet, sensitive topics included, only for its
        caretaker and only to render the Ficha for the voice (ADR 0018)."""
        rows = await self._connection.fetch(_FOR_TURN, pet_id)
        return tuple(_to_trait(row) for row in rows)


def _changed(status: str) -> bool:
    # asyncpg returns the command tag, such as `UPDATE 1`.
    return status != "UPDATE 0"


def _to_trait(row: Row) -> PersonaTrait:
    return PersonaTrait(
        id=TraitId(uuid_at(row, "id")),
        pet_id=PetId(uuid_at(row, "pet_id")),
        represents_user_id=UserId(uuid_at(row, "represents_user_id")),
        author_user_id=UserId(uuid_at(row, "author_user_id")),
        perspective=Perspective(text_at(row, "perspective")),
        category=TraitCategory(text_at(row, "category")),
        content=text_at(row, "content"),
        is_active=bool_at(row, "is_active"),
        created_at=moment_at(row, "created_at"),
        deleted_at=optional_moment_at(row, "deleted_at"),
    )
