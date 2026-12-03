"""The memories a turn recalls: hand-written SQL as the person's token reaches it (the
policies of `app.memories`, migration 20261201190100) and the record of what the pet was
given (`app.memory_retrievals`, migration 20261203210100).

The nearest memories are found with pgvector's cosine distance, `<=>`, in the
`extensions` schema, which the role the API uses may reach (the worker's cannot, ADR
0026: it computes the similarity in code). There is no vector index: an exact search
filtered by pet is exact and fast with a few thousand memories per pet.
"""

from collections.abc import Sequence
from datetime import datetime

from twochi_data.sql import (
    Connection,
    Row,
    bool_at,
    float_at,
    int_at,
    moment_at,
    text_at,
    uuid_at,
    vector_literal,
)
from twochi_domain.ids import MemoryId, PetId, UserId
from twochi_domain.memory import RecallCandidate, Recalled, Visibility

# The speaker's own memories and those shared with the couple, active and of the pet:
# what the policies say, said again, since this is what reaches a prompt. The query
# comes as text, `[0.1,...]`, which asyncpg sends as is and pgvector reads. When a
# memory happened is what its date says, or when it was told if it says none. `retired`
# is selected though the filter leaves out what it marks: the code checks it again.
_NEAREST = """
select id, pet_id, speaker_user_id, visibility, content, importance,
       (deleted_at is not null or superseded_by is not null) as retired,
       coalesce(occurred_at, created_at) as remembered_at,
       1 - (embedding operator(extensions.<=>) $3::text::extensions.vector)
         as similarity
from app.memories
where pet_id = $1
  and superseded_by is null and deleted_at is null
  and (visibility = 'couple' or speaker_user_id = $2)
order by embedding operator(extensions.<=>) $3::text::extensions.vector,
         created_at desc, id
limit $4
"""

# The pet's answer to the person's message, and the memories it was given, in the order
# of their ids so that two turns marking the same memory never wait for each other the
# wrong way round. What is no longer there to read (forgotten or replaced while the pet
# was answering) is left out, as is what the policy would refuse; and an answer
# recorded again records nothing. The insert marks the memories accessed (a trigger).
_RECORD = """
insert into app.memory_retrievals
  (couple_id, message_id, memory_id, user_id, rank, score, similarity, created_at)
select answer.couple_id, answer.id, given.memory_id, $2, given.rank, given.score,
       given.similarity, $7
from app.messages answer
join app.conversations conversation on conversation.id = answer.conversation_id
cross join unnest($3::uuid[], $4::smallint[], $5::real[], $6::real[])
  as given(memory_id, rank, score, similarity)
join app.memories memory on memory.id = given.memory_id
where answer.reply_to = $1
  and answer.role = 'pet'
  and answer.user_id = $2
  and conversation.mode = 'normal'
  and memory.couple_id = answer.couple_id
  and memory.pet_id = conversation.pet_id
  and memory.superseded_by is null and memory.deleted_at is null
  and (memory.visibility = 'couple' or memory.speaker_user_id = $2)
order by given.memory_id
on conflict do nothing
"""


class PostgresRecallRepository:
    """The memories a turn recalls, as the transaction's actor reads them."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def nearest(
        self, pet_id: PetId, speaker: UserId, query: Sequence[float], *, limit: int
    ) -> Sequence[RecallCandidate]:
        """The `limit` active memories nearest to `query` that `speaker` may read."""
        rows = await self._connection.fetch(
            _NEAREST, pet_id, speaker, vector_literal(query), limit
        )
        return [_candidate(row) for row in rows]

    async def record(
        self,
        asked: int,
        user: UserId,
        recalled: Sequence[Recalled],
        *,
        at: datetime,
    ) -> None:
        """Record the memories the answer to the message `asked` was given."""
        if not recalled:
            return
        await self._connection.execute(
            _RECORD,
            asked,
            user,
            [memory.id for memory in recalled],
            [memory.rank for memory in recalled],
            [memory.score for memory in recalled],
            [memory.similarity for memory in recalled],
            at,
        )


def _candidate(row: Row) -> RecallCandidate:
    return RecallCandidate(
        id=MemoryId(uuid_at(row, "id")),
        pet_id=PetId(uuid_at(row, "pet_id")),
        speaker=(
            None
            if row["speaker_user_id"] is None
            else UserId(uuid_at(row, "speaker_user_id"))
        ),
        visibility=Visibility(text_at(row, "visibility")),
        content=text_at(row, "content"),
        similarity=float_at(row, "similarity"),
        importance=int_at(row, "importance"),
        remembered_at=moment_at(row, "remembered_at"),
        retired=bool_at(row, "retired"),
    )
