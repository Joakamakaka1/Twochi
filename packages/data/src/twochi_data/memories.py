"""The pets' memories, for the worker's jobs: hand-written SQL that returns application
types. The worker's role (migrations 20261201170200 and 20261201190100) reads every
couple's memories and conversations and the messages that were not forgotten, and
writes only private memories of the person who talked, through the policies of
`app.memories`. Its queries still name whose memories they want, so what reaches a
prompt is only what that person may read.
"""

import json
from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from typing import cast

from twochi_application.ports import (
    MemoryTalk,
    MemoryWrite,
    MessageRole,
    NewMemory,
    TalkMessage,
)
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
from twochi_domain.chat import ChatMode
from twochi_domain.ids import (
    ConversationId,
    CoupleId,
    MemoryId,
    PetId,
    UserId,
)
from twochi_domain.memory import StoredMemory, content_hash

# Those that never failed come first: a conversation that keeps failing cannot starve
# the newer ones, and past `$3` failures it is not taken at all.
_DUE = """
select id
from app.conversations
where mode = 'normal'
  and memory_extracted_at is null
  and last_message_at < $1
  and extraction_failures < $3
order by extraction_failures, last_message_at, id
limit $2
"""

_FAILED = """
update app.conversations
set extraction_failures = extraction_failures + 1, extraction_failed_at = $2
where id = $1
  and memory_extracted_at is null
  and (
    extraction_failed_at is null
    or extraction_failed_at < $2::timestamptz - $3::interval
  )
"""

# Whose conversation the job is extracting: the policies of the worker's role let it
# retire only that person's own private memories.
_SPEAKER = "select set_config('twochi.speaker', $1, true)"

_TALK = """
select c.id, c.couple_id, c.pet_id, c.mode, c.user_id, c.last_message_at,
       c.last_forgotten_at,
       c.memory_extracted_at is not null as extracted,
       speaker.display_name as speaker_name,
       pet.represents_user_id as partner_id,
       partner.display_name as partner_name,
       couple.timezone
from app.conversations c
join app.profiles speaker on speaker.user_id = c.user_id
join app.pets pet on pet.id = c.pet_id
join app.profiles partner on partner.user_id = pet.represents_user_id
join app.couples couple on couple.id = c.couple_id
where c.id = $1
"""

# What the speaker said and the pet answered to it, in the order it was said. A message
# the speaker asked to forget is out, and so is the pet's answer to it, which could say
# what was forgotten: the worker's role cannot see the forgotten message, and the answer
# is read only if the message it answers is. A failed message and the fixed phrase that
# answered it were never heard by the pet's voice.
_MESSAGES = """
select m.id, m.role, m.content, m.created_at
from app.messages m
where m.conversation_id = $1
  and m.forgotten_at is null
  and ((m.role = 'user' and m.status = 'done')
       or (m.role = 'pet' and m.model is not null
           and exists (select 1 from app.messages q
                       where q.id = m.reply_to and q.forgotten_at is null)))
order by m.id
"""

_KNOWN = """
select content_hash
from app.memories
where pet_id = $1 and content_hash = any($2::text[])
"""

# The speaker's own and the shared ones, active. The vector comes as text, `[0.1,...]`,
# which is also JSON.
_READABLE = """
select id, content, embedding::text as embedding, speaker_user_id = $2 as own
from app.memories
where pet_id = $1
  and superseded_by is null and deleted_at is null
  and (visibility = 'couple' or speaker_user_id = $2)
order by created_at, id
"""

# The conversation is read locked and written only if it is as the extraction read it
# and still unmarked: a person who spoke again meanwhile, a message they forgot, or
# another worker that finished first, leaves nothing to write. The forgetting locks the
# conversation first as well, so a memory cannot slip in between its marks and its sweep
# of the memories that cite them.
_LOCK = """
select last_message_at, last_forgotten_at, memory_extracted_at
from app.conversations
where id = $1
for update
"""

_INSERT = """
insert into app.memories (
  couple_id, pet_id, subject_user_id, speaker_user_id, visibility, kind, content,
  content_hash, importance, occurred_at, source_conversation_id, source_message_ids,
  embedding, embedding_model, extraction_version, created_at
)
values ($1, $2, $3, $4, 'speaker', $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15)
on conflict (pet_id, content_hash) do nothing
returning id
"""

# A retired memory is one the speaker told, in this pet, that nobody retired first.
# What the speaker reads but did not tell (a memory shared with the couple) is context
# for the model and is never changed from their chat.
_SUPERSEDE = """
update app.memories
set superseded_by = $2
where id = $1 and pet_id = $3 and speaker_user_id = $4
  and superseded_by is null and deleted_at is null
"""

_DELETE = """
update app.memories
set deleted_at = $2
where id = $1 and pet_id = $3 and speaker_user_id = $4
  and superseded_by is null and deleted_at is null
"""

# Only the memories retired by `deleted_at`, forgotten by a person or dropped by the
# extraction, and nothing else: the policy of the role says the same. The memories a
# purged one replaced go with it (their foreign key cascades).
_PURGE = """
delete from app.memories
where deleted_at is not null and deleted_at < $1
returning id
"""

_MARK = """
update app.conversations
set memory_extracted_at = $2, extraction_version = $3
where id = $1
"""


class PostgresMemoryRepository:
    """The memories as the worker's role may reach them."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def due(
        self, *, idle_before: datetime, limit: int, max_failures: int
    ) -> Sequence[ConversationId]:
        """The conversations to extract: those that never failed first, the oldest
        first, and none that failed `max_failures` times."""
        rows = await self._connection.fetch(_DUE, idle_before, limit, max_failures)
        return [ConversationId(uuid_at(row, "id")) for row in rows]

    async def record_failure(
        self, conversation_id: ConversationId, *, at: datetime, window: timedelta
    ) -> None:
        """Count a failed extraction, once per `window`."""
        await self._connection.execute(_FAILED, conversation_id, at, window)

    async def talk(self, conversation_id: ConversationId) -> MemoryTalk | None:
        """The conversation with the messages the extraction may read; None if it does
        not exist."""
        found = await self._connection.fetch(_TALK, conversation_id)
        if not found:
            return None
        row = found[0]
        messages = await self._connection.fetch(_MESSAGES, conversation_id)
        return MemoryTalk(
            conversation_id=conversation_id,
            couple_id=CoupleId(uuid_at(row, "couple_id")),
            pet_id=PetId(uuid_at(row, "pet_id")),
            mode=ChatMode(text_at(row, "mode")),
            speaker=UserId(uuid_at(row, "user_id")),
            speaker_name=text_at(row, "speaker_name"),
            partner=UserId(uuid_at(row, "partner_id")),
            partner_name=text_at(row, "partner_name"),
            timezone=text_at(row, "timezone"),
            last_message_at=moment_at(row, "last_message_at"),
            last_forgotten_at=optional_moment_at(row, "last_forgotten_at"),
            extracted=bool_at(row, "extracted"),
            messages=tuple(_message(message) for message in messages),
        )

    async def known_hashes(
        self, pet_id: PetId, hashes: Collection[str]
    ) -> frozenset[str]:
        """Which of these content hashes the pet already has, whatever became of the
        memory."""
        rows = await self._connection.fetch(_KNOWN, pet_id, list(hashes))
        return frozenset(text_at(row, "content_hash") for row in rows)

    async def readable(self, pet_id: PetId, speaker: UserId) -> Sequence[StoredMemory]:
        """The pet's active memories that `speaker` may read."""
        rows = await self._connection.fetch(_READABLE, pet_id, speaker)
        return [
            StoredMemory(
                id=MemoryId(uuid_at(row, "id")),
                content=text_at(row, "content"),
                embedding=_vector(text_at(row, "embedding")),
                own=bool_at(row, "own"),
            )
            for row in rows
        ]

    async def store(self, write: MemoryWrite) -> bool:
        """Write everything of the extraction, or nothing if the conversation is no
        longer as it was read; whether it wrote."""
        await self._connection.execute(_SPEAKER, str(write.speaker))
        locked = await self._connection.fetch(_LOCK, write.conversation_id)
        if not locked:
            return False
        if (
            locked[0]["memory_extracted_at"] is not None
            or moment_at(locked[0], "last_message_at") != write.last_message_at
            or optional_moment_at(locked[0], "last_forgotten_at")
            != write.last_forgotten_at
        ):
            return False
        for memory in write.memories:
            await self._insert(write, memory)
        for deleted in write.deletions:
            await self._connection.execute(
                _DELETE, deleted, write.at, write.pet_id, write.speaker
            )
        await self._connection.execute(
            _MARK, write.conversation_id, write.at, write.extraction_version
        )
        return True

    async def purge(self, *, forgotten_before: datetime) -> int:
        """Delete for good what was retired before `forgotten_before`; how many
        memories it deleted directly (the ones they replaced go with them)."""
        rows = await self._connection.fetch(_PURGE, forgotten_before)
        return len(rows)

    async def _insert(self, write: MemoryWrite, memory: NewMemory) -> None:
        candidate = memory.candidate
        inserted = await self._connection.fetch(
            _INSERT,
            write.couple_id,
            write.pet_id,
            memory.subject,
            write.speaker,
            candidate.kind.value,
            candidate.content,
            content_hash(candidate.content),
            candidate.importance,
            memory.occurred_at,
            write.conversation_id,
            list(candidate.source_message_ids),
            _literal(memory.embedding),
            write.embedding_model,
            write.extraction_version,
            write.at,
        )
        if inserted and memory.supersedes is not None:
            await self._connection.execute(
                _SUPERSEDE,
                memory.supersedes,
                uuid_at(inserted[0], "id"),
                write.pet_id,
                write.speaker,
            )


def _message(row: Row) -> TalkMessage:
    return TalkMessage(
        id=int_at(row, "id"),
        role=MessageRole(text_at(row, "role")),
        text=text_at(row, "content"),
        created_at=moment_at(row, "created_at"),
    )


def _literal(vector: Sequence[float]) -> str:
    """The text form pgvector reads: asyncpg has no codec for the type, and the worker's
    role cannot name it to cast."""
    return "[" + ",".join(repr(x) for x in vector) + "]"


def _vector(text: str) -> tuple[float, ...]:
    return tuple(float(x) for x in cast(list[float], json.loads(text)))
