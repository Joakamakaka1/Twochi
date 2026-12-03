"""The memories of a conversation against local Supabase with real RLS: the sweep takes
the conversations idle for twenty minutes and `extract_memories` follows the seven
steps of «Datos y vectores». The extractor, the embedder, the queue and the clock are
doubles; the worker connects as `twochi_worker`.
"""

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
from conftest import API_URL, WORKER_URL, Couples, TestCouple

from twochi_application.jobs import ExtractMemories
from twochi_application.memories import extract_memories, sweep
from twochi_application.ports import (
    EmbedderError,
    MemoryExtractorError,
    MessageRole,
)
from twochi_application.recollections import ForgetMemory, forget_memory
from twochi_application.testing import (
    FakeEmbedder,
    FakeJobQueue,
    FakeMemoryExtractor,
    FixedClock,
    embedding_of,
)
from twochi_data.database import PostgresDatabase
from twochi_data.sql import Row, int_at, text_at, uuid_at
from twochi_domain.ids import ConversationId, MemoryId
from twochi_domain.memory import (
    EXTRACTION_LINE_OVERHEAD,
    EXTRACTION_TRANSCRIPT_LIMIT,
    MAX_EXTRACTION_FAILURES,
    MemoryAction,
    MemoryCandidate,
    MemoryChoice,
    MemoryKind,
    Subject,
    content_hash,
)

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
EVERYTHING = 100_000  # a sweep that is not cut short by other tests' conversations


@pytest.fixture
async def worker() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(WORKER_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
async def api() -> AsyncIterator[PostgresDatabase]:
    database = PostgresDatabase(API_URL, require_tls=False)
    try:
        yield database
    finally:
        await database.close()


@dataclass(frozen=True, slots=True)
class Talk:
    """A conversation, the ids of what the person said and of what the pet answered."""

    id: ConversationId
    said: list[int]
    answered: list[int]


async def talk(
    couples: Couples,
    couple: TestCouple,
    *lines: str,
    idle: timedelta = timedelta(minutes=21),
    mode: str = "normal",
) -> Talk:
    """Bruno's conversation with Alice's pet (Alice's own, in the mirror) whose last
    message came `idle` before NOW: each line the person says and the pet's answer."""
    conversation = ConversationId(uuid4())
    speaker = couple.bruno if mode == "normal" else couple.alice
    last = NOW - idle
    await couples.admin.execute(
        "insert into app.conversations (id, couple_id, pet_id, user_id, mode, "
        "started_at, last_message_at) values ($1, $2, $3, $4, $5, $6, $7)",
        conversation,
        couple.id,
        couple.pet_of_alice.id,
        speaker,
        mode,
        last - timedelta(minutes=10),
        last,
    )
    said: list[int] = []
    answered: list[int] = []
    for number, line in enumerate(lines):
        at = last - timedelta(minutes=len(lines) - number)
        rows = await couples.admin.fetch(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, status, client_message_id, created_at) "
            "values ($1, $2, $3, 'user', $4, 'done', $5, $6) returning id",
            couple.id,
            conversation,
            speaker,
            line,
            f"m-{uuid4()}",
            at,
        )
        said.append(int_at(rows[0], "id"))
        rows = await couples.admin.fetch(
            "insert into app.messages (couple_id, conversation_id, user_id, role, "
            "content, reply_to, emotion, animation, model, created_at) "
            "values ($1, $2, $3, 'pet', $4, $5, 'happy', 'happy', 'test-model', $6) "
            "returning id",
            couple.id,
            conversation,
            speaker,
            f"Respuesta a: {line}",
            said[-1],
            at + timedelta(seconds=5),
        )
        answered.append(int_at(rows[0], "id"))
    return Talk(conversation, said, answered)


def memory_candidate(
    content: str,
    sources: Sequence[int],
    *,
    kind: MemoryKind = MemoryKind.FACT,
    subject: Subject = Subject.SPEAKER,
    importance: int = 6,
) -> MemoryCandidate:
    return MemoryCandidate(
        content=content,
        kind=kind,
        subject=subject,
        occurred_on=date(2026, 12, 1),
        importance=importance,
        source_message_ids=tuple(sources),
    )


def vector_literal(text: str) -> str:
    return "[" + ",".join(repr(x) for x in embedding_of(text)) + "]"


async def remember(
    couples: Couples,
    couple: TestCouple,
    content: str,
    *,
    speaker: UUID | None = None,
    visibility: str = "speaker",
    superseded: bool = False,
    deleted: bool = False,
) -> MemoryId:
    """A memory already kept on Alice's pet, written by the admin."""
    memory = MemoryId(uuid4())
    rows = await couples.admin.fetch(
        "insert into app.memories (id, couple_id, pet_id, speaker_user_id, "
        "visibility, kind, content, content_hash, importance, embedding, "
        "embedding_model, extraction_version, deleted_at) "
        "values ($1, $2, $3, $4, $5, 'fact', $6, $7, 5, $8, 'fake-embed', 'old', "
        "case when $9 then now() end) returning id",
        memory,
        couple.id,
        couple.pet_of_alice.id,
        speaker or couple.bruno,
        visibility,
        content,
        f"hash-{memory}",
        vector_literal(content),
        deleted,
    )
    assert uuid_at(rows[0], "id") == memory
    if superseded:
        other = await remember(couples, couple, f"{content} (nueva)")
        await couples.admin.execute(
            "update app.memories set superseded_by = $2 where id = $1", memory, other
        )
    return memory


async def kept(couples: Couples, conversation: ConversationId) -> list[Row]:
    return await couples.admin.fetch(
        "select * from app.memories where source_conversation_id = $1 "
        "order by created_at, content",
        conversation,
    )


async def conversation_row(couples: Couples, conversation: ConversationId) -> Row:
    rows = await couples.admin.fetch(
        "select memory_extracted_at, extraction_version from app.conversations "
        "where id = $1",
        conversation,
    )
    return rows[0]


async def run(
    worker: PostgresDatabase,
    conversation: ConversationId,
    extractor: FakeMemoryExtractor,
    embedder: FakeEmbedder | None = None,
    *,
    now: datetime = NOW,
) -> bool:
    return await extract_memories(
        ExtractMemories(conversation),
        db=worker,
        extractor=extractor,
        embedder=embedder or FakeEmbedder(),
        clock=FixedClock(now),
    )


# The sweep (step 1).


async def test_the_sweep_takes_a_conversation_from_21_minutes_ago_and_not_19(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    closed = await talk(couples, couple, "Hola", idle=timedelta(minutes=21))
    open_ = await talk(couples, couple, "Hola", idle=timedelta(minutes=19))
    queue = FakeJobQueue()

    await sweep(db=worker, queue=queue, clock=FixedClock(NOW), limit=EVERYTHING)

    assert ExtractMemories(closed.id) in queue.jobs
    assert ExtractMemories(open_.id) not in queue.jobs


async def test_the_sweep_leaves_a_conversation_open_at_exactly_twenty_minutes(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    edge = await talk(couples, couple, "Hola", idle=timedelta(minutes=20))
    queue = FakeJobQueue()

    await sweep(db=worker, queue=queue, clock=FixedClock(NOW), limit=EVERYTHING)

    assert ExtractMemories(edge.id) not in queue.jobs


async def test_the_sweep_never_takes_a_mirror_conversation(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    mirror = await talk(couples, couple, "Hola", mode="mirror")
    queue = FakeJobQueue()

    await sweep(db=worker, queue=queue, clock=FixedClock(NOW), limit=EVERYTHING)

    assert ExtractMemories(mirror.id) not in queue.jobs


async def test_the_sweep_skips_a_conversation_whose_memories_were_extracted(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    done = await talk(couples, couple, "Hola")
    await run(worker, done.id, FakeMemoryExtractor())
    queue = FakeJobQueue()

    await sweep(db=worker, queue=queue, clock=FixedClock(NOW), limit=EVERYTHING)

    assert ExtractMemories(done.id) not in queue.jobs


async def test_the_sweep_enqueues_the_oldest_first_and_at_most_the_limit(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    await talk(couples, couple, "Hola", idle=timedelta(days=3650))
    recent = await talk(couples, couple, "Hola", idle=timedelta(minutes=21))
    queue = FakeJobQueue()

    taken = await sweep(db=worker, queue=queue, clock=FixedClock(NOW), limit=1)

    # Conversations of other tests may be older still, but never the recent one.
    assert taken == len(queue.jobs) == 1
    assert ExtractMemories(recent.id) not in queue.jobs


# The extraction (steps 2 to 7).


async def test_the_extraction_writes_the_memories_the_person_told(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mañana tengo examen", "Mi perro se llama Rex")
    extractor = FakeMemoryExtractor(
        candidates=[
            memory_candidate(
                "El 1 de diciembre de 2026, Bruno contó que tiene un examen mañana.",
                chat.said[:1],
                kind=MemoryKind.EVENT,
                importance=7,
            ),
            memory_candidate(
                "Bruno tiene un perro que se llama Rex.",
                [chat.said[1], chat.answered[1]],
                subject=Subject.PARTNER,
            ),
        ],
        episode="Bruno habló de su examen y de su perro Rex.",
    )

    stored = await run(worker, chat.id, extractor)

    assert stored
    rows = await kept(couples, chat.id)
    by_content = {text_at(row, "content"): row for row in rows}
    assert set(by_content) == {
        "El 1 de diciembre de 2026, Bruno contó que tiene un examen mañana.",
        "Bruno tiene un perro que se llama Rex.",
        "Bruno habló de su examen y de su perro Rex.",
    }
    exam = by_content[
        "El 1 de diciembre de 2026, Bruno contó que tiene un examen mañana."
    ]
    assert uuid_at(exam, "speaker_user_id") == couple.bruno
    assert uuid_at(exam, "subject_user_id") == couple.bruno
    assert uuid_at(exam, "couple_id") == couple.id
    assert uuid_at(exam, "pet_id") == couple.pet_of_alice.id
    assert text_at(exam, "visibility") == "speaker"
    assert text_at(exam, "kind") == "event"
    assert int_at(exam, "importance") == 7
    assert cast(list[int], exam["source_message_ids"]) == chat.said[:1]
    assert text_at(exam, "embedding_model") == "fake-embed"
    assert text_at(exam, "extraction_version") == extractor.version
    dog = by_content["Bruno tiene un perro que se llama Rex."]
    assert uuid_at(dog, "subject_user_id") == couple.alice  # the pet's person
    assert text_at(dog, "visibility") == "speaker"
    episode = by_content["Bruno habló de su examen y de su perro Rex."]
    assert text_at(episode, "kind") == "episode"
    assert uuid_at(episode, "speaker_user_id") == couple.bruno
    assert text_at(episode, "visibility") == "speaker"
    marked = await conversation_row(couples, chat.id)
    assert marked["memory_extracted_at"] == NOW
    assert text_at(marked, "extraction_version") == extractor.version


async def test_a_memory_about_someone_else_has_no_subject(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi jefa se llama Marta")
    extractor = FakeMemoryExtractor(
        candidates=[
            memory_candidate(
                "La jefa de Bruno se llama Marta.", chat.said, subject=Subject.OTHER
            )
        ]
    )

    await run(worker, chat.id, extractor)

    (row,) = [
        r for r in await kept(couples, chat.id) if text_at(r, "kind") != "episode"
    ]
    assert row["subject_user_id"] is None


async def test_repeating_the_extraction_changes_nothing_and_asks_nothing(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    extractor = FakeMemoryExtractor(
        candidates=[memory_candidate("Bruno tiene un perro, Rex.", chat.said)]
    )
    embedder = FakeEmbedder()
    assert await run(worker, chat.id, extractor, embedder)
    before = await kept(couples, chat.id)

    again = await run(worker, chat.id, extractor, embedder)

    assert not again
    assert await kept(couples, chat.id) == before
    assert len(extractor.extract_requests) == 1
    assert len(embedder.calls) == 1


async def test_two_sweeps_before_the_extraction_store_each_memory_once(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    extractor = FakeMemoryExtractor(
        candidates=[memory_candidate("Bruno tiene un perro, Rex.", chat.said)]
    )
    queue = FakeJobQueue()
    await sweep(db=worker, queue=queue, clock=FixedClock(NOW), limit=EVERYTHING)
    await sweep(db=worker, queue=queue, clock=FixedClock(NOW), limit=EVERYTHING)
    assert queue.jobs.count(ExtractMemories(chat.id)) == 2

    for job in queue.jobs:
        if isinstance(job, ExtractMemories) and job.conversation_id == chat.id:
            await extract_memories(
                job,
                db=worker,
                extractor=extractor,
                embedder=FakeEmbedder(),
                clock=FixedClock(NOW),
            )

    assert len(await kept(couples, chat.id)) == 2  # the memory and the episode


@pytest.mark.parametrize("stage", ["extractor", "embedder", "reconciliation"])
async def test_a_job_that_dies_midway_stores_nothing_and_the_next_one_finishes(
    couples: Couples, worker: PostgresDatabase, stage: str
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    await remember(couples, couple, "Bruno tiene un perro llamado Rex.")
    candidate = memory_candidate("Bruno tiene un perro, Rex.", chat.said)
    extractor = FakeMemoryExtractor(
        candidates=[candidate],
        fail_extract=stage == "extractor",
        fail_reconcile=stage == "reconciliation",
    )
    embedder = FakeEmbedder(fail=stage == "embedder")

    with pytest.raises((MemoryExtractorError, EmbedderError)):
        await run(worker, chat.id, extractor, embedder)

    assert await kept(couples, chat.id) == []
    assert (await conversation_row(couples, chat.id))["memory_extracted_at"] is None
    queue = FakeJobQueue()
    await sweep(db=worker, queue=queue, clock=FixedClock(NOW), limit=EVERYTHING)
    assert ExtractMemories(chat.id) in queue.jobs

    extractor.fail_extract = extractor.fail_reconcile = False
    assert await run(worker, chat.id, extractor, FakeEmbedder())

    assert len(await kept(couples, chat.id)) == 2


async def test_a_conversation_that_moved_on_meanwhile_is_not_marked(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")

    async def person_writes_again() -> None:
        await couples.admin.execute(
            "update app.conversations set last_message_at = $2 where id = $1",
            chat.id,
            NOW,
        )

    extractor = FakeMemoryExtractor(
        candidates=[memory_candidate("Bruno tiene un perro, Rex.", chat.said)],
        during_extract=person_writes_again,
    )

    stored = await run(worker, chat.id, extractor)

    assert not stored
    assert await kept(couples, chat.id) == []
    assert (await conversation_row(couples, chat.id))["memory_extracted_at"] is None


async def test_two_extractions_at_once_write_once(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    second = FakeMemoryExtractor(
        candidates=[memory_candidate("Bruno tiene un perro, Rex.", chat.said)]
    )

    async def another_worker_finishes_first() -> None:
        assert await run(worker, chat.id, second)

    first = FakeMemoryExtractor(
        candidates=[memory_candidate("Bruno tiene un perro llamado Rex.", chat.said)],
        during_extract=another_worker_finishes_first,
    )

    stored = await run(worker, chat.id, first)

    # The one that came second to the write leaves what the first one wrote.
    assert not stored
    contents = {text_at(row, "content") for row in await kept(couples, chat.id)}
    assert "Bruno tiene un perro, Rex." in contents
    assert "Bruno tiene un perro llamado Rex." not in contents


async def test_a_conversation_that_keeps_failing_is_left_alone_after_three_sweeps(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    broken = FakeMemoryExtractor(fail_extract=True)

    for sweep_number in range(MAX_EXTRACTION_FAILURES):
        at = NOW + timedelta(minutes=15 * sweep_number)
        queue = FakeJobQueue()
        await sweep(db=worker, queue=queue, clock=FixedClock(at), limit=EVERYTHING)
        assert ExtractMemories(chat.id) in queue.jobs
        with pytest.raises(MemoryExtractorError):
            await run(worker, chat.id, broken, now=at)

    queue = FakeJobQueue()
    later = NOW + timedelta(minutes=15 * MAX_EXTRACTION_FAILURES)
    await sweep(db=worker, queue=queue, clock=FixedClock(later), limit=EVERYTHING)
    assert ExtractMemories(chat.id) not in queue.jobs
    # It stays unmarked and nothing was written: only the sweep gave up on it.
    assert await kept(couples, chat.id) == []
    assert (await conversation_row(couples, chat.id))["memory_extracted_at"] is None


async def test_the_retries_of_one_job_count_as_one_failure(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    broken = FakeMemoryExtractor(fail_extract=True)

    # The queue delivers a job three times within a minute or two.
    for seconds in (0, 70, 140):
        with pytest.raises(MemoryExtractorError):
            await run(worker, chat.id, broken, now=NOW + timedelta(seconds=seconds))

    queue = FakeJobQueue()
    await sweep(
        db=worker,
        queue=queue,
        clock=FixedClock(NOW + timedelta(minutes=15)),
        limit=EVERYTHING,
    )
    assert ExtractMemories(chat.id) in queue.jobs


async def test_a_failure_leaves_no_text_in_the_conversations_row(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")

    with pytest.raises(EmbedderError):
        await run(
            worker,
            chat.id,
            FakeMemoryExtractor(
                candidates=[memory_candidate("Bruno tiene un perro.", chat.said)]
            ),
            FakeEmbedder(fail=True),
        )

    row = (
        await couples.admin.fetch(
            "select extraction_failures, extraction_failed_at "
            "from app.conversations where id = $1",
            chat.id,
        )
    )[0]
    assert int_at(row, "extraction_failures") == 1
    assert row["extraction_failed_at"] == NOW


async def test_a_conversation_that_failed_waits_behind_those_that_did_not(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    failing = await talk(couples, couple, "Hola", idle=timedelta(days=4000))
    await couples.admin.execute(
        "update app.conversations set extraction_failures = 2, "
        "extraction_failed_at = $2 where id = $1",
        failing.id,
        NOW,
    )
    fine = await talk(couples, couple, "Hola", idle=timedelta(days=3999))
    queue = FakeJobQueue()

    await sweep(db=worker, queue=queue, clock=FixedClock(NOW), limit=EVERYTHING)

    assert queue.jobs.index(ExtractMemories(fine.id)) < queue.jobs.index(
        ExtractMemories(failing.id)
    )


async def test_a_conversation_still_open_is_not_extracted(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Hola", idle=timedelta(minutes=5))
    extractor = FakeMemoryExtractor()

    assert not await run(worker, chat.id, extractor)

    assert extractor.extract_requests == []
    assert (await conversation_row(couples, chat.id))["memory_extracted_at"] is None


async def test_a_mirror_conversation_is_never_extracted(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    mirror = await talk(couples, couple, "Me gusta el mar", mode="mirror")
    extractor = FakeMemoryExtractor()

    assert not await run(worker, mirror.id, extractor)

    assert extractor.extract_requests == []
    assert await kept(couples, mirror.id) == []
    assert (await conversation_row(couples, mirror.id))["memory_extracted_at"] is None


async def test_a_conversation_that_does_not_exist_is_nothing_to_do(
    worker: PostgresDatabase,
) -> None:
    assert not await run(worker, ConversationId(uuid4()), FakeMemoryExtractor())


async def test_a_conversation_without_anything_to_read_is_marked_without_a_call(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    empty = await talk(couples, couple)  # no messages at all
    extractor = FakeMemoryExtractor()

    assert await run(worker, empty.id, extractor)

    assert extractor.extract_requests == []
    assert (await conversation_row(couples, empty.id))["memory_extracted_at"] == NOW


# The filter (step 3).


async def test_a_candidate_that_only_comes_from_the_pets_message_is_not_kept(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Hola")
    extractor = FakeMemoryExtractor(
        candidates=[
            memory_candidate("Bruno tiene un dragón.", chat.answered),
            memory_candidate("Bruno saluda.", chat.said),
        ]
    )
    embedder = FakeEmbedder()

    await run(worker, chat.id, extractor, embedder)

    contents = {text_at(row, "content") for row in await kept(couples, chat.id)}
    assert "Bruno tiene un dragón." not in contents
    assert "Bruno saluda." in contents
    assert all("dragón" not in text for call in embedder.calls for text in call)


async def test_a_candidate_with_the_hash_of_an_existing_memory_is_not_kept_or_embedded(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    await couples.admin.execute(
        "insert into app.memories (couple_id, pet_id, speaker_user_id, kind, "
        "content, content_hash, importance, embedding, embedding_model, "
        "extraction_version, deleted_at) "
        "values ($1, $2, $3, 'fact', 'Bruno tiene un perro, Rex.', $4, 5, $5, "
        "'fake-embed', 'old', now())",
        couple.id,
        couple.pet_of_alice.id,
        couple.bruno,
        content_hash("Bruno tiene un perro, Rex."),
        vector_literal("Bruno tiene un perro, Rex."),
    )
    extractor = FakeMemoryExtractor(
        candidates=[memory_candidate("Bruno tiene un perro, Rex.", chat.said)]
    )
    embedder = FakeEmbedder()

    await run(worker, chat.id, extractor, embedder)

    # A memory the person had forgotten does not come back, and costs no embedding.
    assert [text_at(r, "kind") for r in await kept(couples, chat.id)] == ["episode"]
    assert all("perro" not in text for call in embedder.calls for text in call)


# The reconciliation (steps 5 and 6).


async def test_an_update_writes_a_new_memory_and_marks_the_old_one_superseded(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro ahora se llama Max")
    old = await remember(couples, couple, "Bruno tiene un perro llamado Rex.")
    new = "Bruno tiene un perro llamado Max."
    extractor = FakeMemoryExtractor(
        candidates=[memory_candidate(new, chat.said)],
        choices={new: MemoryChoice(MemoryAction.UPDATE, old)},
    )

    await run(worker, chat.id, extractor)

    (row,) = [r for r in await kept(couples, chat.id) if text_at(r, "content") == new]
    replaced = await couples.admin.fetch(
        "select content, superseded_by, deleted_at from app.memories where id = $1",
        old,
    )
    assert uuid_at(replaced[0], "superseded_by") == uuid_at(row, "id")
    assert text_at(replaced[0], "content") == "Bruno tiene un perro llamado Rex."
    assert replaced[0]["deleted_at"] is None  # nothing is lost
    assert text_at(row, "visibility") == "speaker"


async def test_a_delete_marks_the_old_memory_deleted_and_stores_nothing_new(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro Rex murió")
    old = await remember(couples, couple, "Bruno tiene un perro llamado Rex.")
    text = "Bruno ya no tiene un perro llamado Rex."
    extractor = FakeMemoryExtractor(
        candidates=[memory_candidate(text, chat.said)],
        choices={text: MemoryChoice(MemoryAction.DELETE, old)},
    )

    await run(worker, chat.id, extractor)

    assert text not in {text_at(r, "content") for r in await kept(couples, chat.id)}
    gone = await couples.admin.fetch(
        "select deleted_at, superseded_by from app.memories where id = $1", old
    )
    assert gone[0]["deleted_at"] == NOW
    assert gone[0]["superseded_by"] is None


async def test_doing_nothing_stores_nothing_for_that_candidate(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    await remember(couples, couple, "Bruno tiene un perro llamado Rex.")
    text = "Bruno tiene un perro, Rex."
    extractor = FakeMemoryExtractor(
        candidates=[memory_candidate(text, chat.said)],
        choices={text: MemoryChoice(MemoryAction.NOTHING, None)},
    )

    await run(worker, chat.id, extractor)

    assert text not in {text_at(r, "content") for r in await kept(couples, chat.id)}


async def test_a_candidate_of_a_pet_with_no_memories_is_added_without_asking_the_model(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Me gusta el mar")
    extractor = FakeMemoryExtractor(
        candidates=[memory_candidate("A Bruno le gusta el mar.", chat.said)]
    )

    await run(worker, chat.id, extractor)

    assert extractor.reconcile_requests == []
    assert "A Bruno le gusta el mar." in {
        text_at(r, "content") for r in await kept(couples, chat.id)
    }


async def test_the_model_sees_only_the_five_nearest_memories_the_speaker_can_read(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    own = await remember(couples, couple, "Bruno tiene un perro llamado Rex.")
    shared = await remember(
        couples, couple, "Bruno pasea a su perro Rex.", visibility="couple"
    )
    # What the other person told in private, a memory already replaced and one deleted:
    # none of them reaches the model.
    theirs = await remember(
        couples,
        couple,
        "Alice cree que el perro Rex de Bruno muerde.",
        speaker=couple.alice,
    )
    replaced = await remember(
        couples, couple, "Bruno tuvo un perro Rex.", superseded=True
    )
    deleted = await remember(couples, couple, "Rex es un perro.", deleted=True)
    text = "Bruno tiene un perro, Rex."
    extractor = FakeMemoryExtractor(candidates=[memory_candidate(text, chat.said)])

    await run(worker, chat.id, extractor)

    (request,) = extractor.reconcile_requests
    (case,) = request.cases
    shown = {memory.id for memory in case.similar}
    assert own in shown
    assert shared in shown
    assert theirs not in shown
    assert replaced not in shown
    assert deleted not in shown
    assert len(case.similar) <= 5
    # Nor does the other person's text reach it by any other way.
    assert "Alice cree" not in repr(request)


async def test_the_model_cannot_change_a_memory_it_was_not_shown(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    await remember(couples, couple, "Bruno tiene un perro llamado Rex.")
    theirs = await remember(
        couples, couple, "Alice guarda una sorpresa.", speaker=couple.alice
    )
    update, delete = "Bruno tiene un perro, Rex.", "Bruno tiene un perro Rex vivo."
    extractor = FakeMemoryExtractor(
        candidates=[
            memory_candidate(update, chat.said),
            memory_candidate(delete, chat.said),
        ],
        choices={
            update: MemoryChoice(MemoryAction.UPDATE, theirs),
            delete: MemoryChoice(MemoryAction.DELETE, theirs),
        },
    )

    await run(worker, chat.id, extractor)

    untouched = await couples.admin.fetch(
        "select superseded_by, deleted_at from app.memories where id = $1", theirs
    )
    assert untouched[0]["superseded_by"] is None
    assert untouched[0]["deleted_at"] is None
    contents = {text_at(r, "content") for r in await kept(couples, chat.id)}
    assert update in contents  # an update of nothing shown is an add
    assert delete not in contents  # a delete of nothing shown is nothing


async def test_a_memory_the_speaker_shared_is_shown_but_the_worker_never_retires_it(
    couples: Couples, worker: PostgresDatabase
) -> None:
    # Sharing a memory (TWO-76) takes it out of what the worker may retire
    # (`worker_retire` only retires private ones), so whatever the model chooses about
    # it changes nothing of it.
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex")
    shared = await remember(
        couples, couple, "Bruno tiene un perro llamado Rex.", visibility="couple"
    )
    update, delete = "Bruno tiene un perro, Rex.", "Bruno ya no tiene perro."
    extractor = FakeMemoryExtractor(
        candidates=[
            memory_candidate(update, chat.said),
            memory_candidate(delete, chat.said),
        ],
        choices={
            update: MemoryChoice(MemoryAction.UPDATE, shared),
            delete: MemoryChoice(MemoryAction.DELETE, shared),
        },
    )

    await run(worker, chat.id, extractor)

    # It is shown to the model as context.
    (request,) = extractor.reconcile_requests
    assert shared in {m.id for case in request.cases for m in case.similar}
    # An update leaves the new memory private beside it, a delete does nothing, and the
    # shared memory is as it was: the person unshares or forgets it (TWO-124).
    untouched = await couples.admin.fetch(
        "select superseded_by, deleted_at, visibility from app.memories where id = $1",
        shared,
    )
    assert untouched[0]["superseded_by"] is None
    assert untouched[0]["deleted_at"] is None
    assert untouched[0]["visibility"] == "couple"
    contents = {text_at(r, "content") for r in await kept(couples, chat.id)}
    assert update in contents
    assert delete not in contents


# What the extractor reads.


async def test_the_extractor_never_reads_a_message_that_was_forgotten(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Algo que olvidé", "Algo que recuerdo")
    await couples.admin.execute(
        "update app.messages set forgotten_at = $2 where id = $1", chat.said[0], NOW
    )
    extractor = FakeMemoryExtractor()

    await run(worker, chat.id, extractor)

    (request,) = extractor.extract_requests
    heard = [message.text for message in request.messages]
    assert "Algo que olvidé" not in heard
    assert "Algo que recuerdo" in heard
    # Nor the pet's answer to what was forgotten, which could echo it.
    assert all("olvidé" not in text for text in heard)
    assert "Respuesta a: Algo que recuerdo" in heard


async def test_the_extractor_reads_the_people_and_the_time_of_the_conversation(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Hola", "Adiós")
    extractor = FakeMemoryExtractor()

    await run(worker, chat.id, extractor)

    (request,) = extractor.extract_requests
    assert (request.speaker_name, request.partner_name) == ("Bruno", "Alice")
    assert [m.id for m in request.messages] == [
        chat.said[0],
        chat.answered[0],
        chat.said[1],
        chat.answered[1],
    ]
    assert [m.role for m in request.messages] == [
        MessageRole.USER,
        MessageRole.PET,
        MessageRole.USER,
        MessageRole.PET,
    ]
    assert all(m.sent_at.tzinfo is not None for m in request.messages)
    assert [m.sent_at for m in request.messages] == sorted(
        m.sent_at for m in request.messages
    )


async def test_a_person_that_failed_to_get_an_answer_is_not_read(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Hola")
    await couples.admin.execute(
        "insert into app.messages (couple_id, conversation_id, user_id, role, "
        "content, status, client_message_id) "
        "values ($1, $2, $3, 'user', 'Mensaje perdido', 'failed', 'lost-1')",
        couple.id,
        chat.id,
        couple.bruno,
    )
    extractor = FakeMemoryExtractor()

    await run(worker, chat.id, extractor)

    (request,) = extractor.extract_requests
    assert "Mensaje perdido" not in [m.text for m in request.messages]


async def test_what_the_other_person_shared_is_context_and_is_never_retired(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro Rex ya no está")
    shared = await remember(
        couples,
        couple,
        "Alice cuenta que Bruno tiene un perro llamado Rex.",
        speaker=couple.alice,
        visibility="couple",
    )
    update = "Bruno ya no tiene un perro llamado Rex."
    delete = "Bruno no tiene perro."
    extractor = FakeMemoryExtractor(
        candidates=[
            memory_candidate(update, chat.said),
            memory_candidate(delete, chat.said),
        ],
        choices={
            update: MemoryChoice(MemoryAction.UPDATE, shared),
            delete: MemoryChoice(MemoryAction.DELETE, shared),
        },
    )

    await run(worker, chat.id, extractor)

    (request,) = extractor.reconcile_requests
    assert shared in {m.id for m in request.cases[0].similar}
    untouched = await couples.admin.fetch(
        "select superseded_by, deleted_at from app.memories where id = $1", shared
    )
    assert untouched[0]["superseded_by"] is None
    assert untouched[0]["deleted_at"] is None
    # An update of what is not the speaker's is an add, and a delete of it is nothing.
    contents = {text_at(r, "content") for r in await kept(couples, chat.id)}
    assert update in contents
    assert delete not in contents


# A conversation too long for the prompt.


async def long_talk(
    couples: Couples, couple: TestCouple, pairs: int, size: int = 900
) -> Talk:
    """`pairs` of a message of the person and the pet's answer, each of about `size`
    characters, the first of them a memory worth keeping."""
    lines = [f"{number:03d} " + "y" * size for number in range(pairs)]
    lines[0] = "Mi perro se llama Rex " + "y" * size
    return await talk(couples, couple, *lines)


def line_weight(text: str) -> int:
    return len(text) + EXTRACTION_LINE_OVERHEAD


async def test_a_conversation_over_the_limit_reaches_the_extractor_without_its_oldest(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await long_talk(couples, couple, pairs=30)
    extractor = FakeMemoryExtractor()

    assert await run(worker, chat.id, extractor)

    (request,) = extractor.extract_requests
    read = [m.id for m in request.messages]
    everything = [
        i for pair in zip(chat.said, chat.answered, strict=True) for i in pair
    ]
    assert 0 < len(read) < len(everything)
    # What it reads is the end of the conversation, whole, in order, and it fits.
    assert read == everything[-len(read) :]
    assert sum(line_weight(m.text) for m in request.messages) <= (
        EXTRACTION_TRANSCRIPT_LIMIT
    )


async def test_a_conversation_under_the_limit_reaches_the_extractor_whole(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await long_talk(couples, couple, pairs=3)
    extractor = FakeMemoryExtractor()

    await run(worker, chat.id, extractor)

    (request,) = extractor.extract_requests
    assert len(request.messages) == 6


async def test_a_long_conversation_is_extracted_and_marked_not_failed(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await long_talk(couples, couple, pairs=30)
    recent = chat.said[-1]
    extractor = FakeMemoryExtractor(
        candidates=[
            memory_candidate("Bruno tiene un perro, Rex.", [chat.said[0]]),
            memory_candidate("Bruno contó algo reciente.", [recent]),
        ]
    )

    assert await run(worker, chat.id, extractor)

    # The memory that came only from the cut part is not kept; the recent one is.
    contents = [text_at(row, "content") for row in await kept(couples, chat.id)]
    assert "Bruno contó algo reciente." in contents
    assert "Bruno tiene un perro, Rex." not in contents
    assert (await conversation_row(couples, chat.id))["memory_extracted_at"]
    failures = await couples.admin.fetch(
        "select extraction_failures from app.conversations where id = $1", chat.id
    )
    assert int_at(failures[0], "extraction_failures") == 0


async def test_repeating_the_extraction_of_a_long_conversation_duplicates_nothing(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await long_talk(couples, couple, pairs=30)
    extractor = FakeMemoryExtractor(
        candidates=[memory_candidate("Bruno contó algo reciente.", [chat.said[-1]])]
    )
    assert await run(worker, chat.id, extractor)
    before = await kept(couples, chat.id)

    assert not await run(worker, chat.id, extractor)

    assert await kept(couples, chat.id) == before
    assert len(before) == 2  # the memory and the episode


# What the person forgot (TWO-124): the extraction never reads it, a forgotten message
# that was being read does not end up in a memory, and the sweep deletes for good what
# was forgotten more than thirty days ago.


async def kept_with_source(
    couples: Couples,
    couple: TestCouple,
    chat: Talk,
    content: str,
    sources: Sequence[int],
) -> MemoryId:
    """A memory an earlier extraction of this conversation wrote, which is now extracted
    again (the version of the extraction changed): Bruno's, citing these messages."""
    memory = await remember(couples, couple, content)
    await couples.admin.execute(
        "update app.memories set source_conversation_id = $2, "
        "source_message_ids = $3 where id = $1",
        memory,
        chat.id,
        list(sources),
    )
    return memory


async def forget_as_bruno(
    api: PostgresDatabase, couple: TestCouple, memory: MemoryId
) -> None:
    await forget_memory(
        ForgetMemory(actor=couple.actor(couple.bruno), memory_id=memory), db=api
    )


async def sources_of_kept(couples: Couples, chat: Talk) -> set[int]:
    """The messages the conversation's memories that are still kept cite."""
    return {
        source
        for row in await kept(couples, chat.id)
        if row["deleted_at"] is None
        for source in cast(list[int], row["source_message_ids"])
    }


async def test_a_message_forgotten_while_the_model_thinks_ends_up_in_no_memory(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex", "Mañana tengo examen")

    async def person_forgets() -> None:
        await couples.admin.execute(
            "update app.messages set forgotten_at = now() where id = $1", chat.said[0]
        )

    extractor = FakeMemoryExtractor(
        candidates=[
            memory_candidate("Bruno tiene un perro, Rex.", chat.said[:1]),
            memory_candidate("Bruno tiene un examen.", chat.said[1:]),
        ],
        during_extract=person_forgets,
    )

    stored = await run(worker, chat.id, extractor)

    # The conversation is as it was not when it was read: nothing is written, and the
    # next sweep reads it again, without the message.
    assert not stored
    assert await kept(couples, chat.id) == []
    assert (await conversation_row(couples, chat.id))["memory_extracted_at"] is None

    again = FakeMemoryExtractor(
        candidates=[
            memory_candidate("Bruno tiene un perro, Rex.", chat.said[:1]),
            memory_candidate("Bruno tiene un examen.", chat.said[1:]),
        ]
    )
    assert await run(worker, chat.id, again)

    (request,) = again.extract_requests
    assert chat.said[0] not in [m.id for m in request.messages]
    contents = {text_at(row, "content") for row in await kept(couples, chat.id)}
    assert "Bruno tiene un perro, Rex." not in contents
    assert "Bruno tiene un examen." in contents
    assert chat.said[0] not in await sources_of_kept(couples, chat)


async def test_a_memory_forgotten_while_its_conversation_is_extracted_again(
    couples: Couples, worker: PostgresDatabase, api: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex", "Mañana tengo examen")
    dog = await kept_with_source(
        couples, couple, chat, "Bruno tiene un perro, Rex.", chat.said[:1]
    )

    async def person_forgets_it() -> None:
        await forget_as_bruno(api, couple, dog)

    extractor = FakeMemoryExtractor(
        candidates=[
            memory_candidate("Bruno tiene un perro llamado Rex.", chat.said[:1]),
            memory_candidate("Bruno tiene un examen mañana.", chat.said[1:]),
        ],
        during_extract=person_forgets_it,
    )

    stored = await run(worker, chat.id, extractor)

    assert not stored
    # Only the memory that was already there, now forgotten: nothing new was written.
    assert [uuid_at(row, "id") for row in await kept(couples, chat.id)] == [dog]
    live = await couples.admin.fetch(
        "select content from app.memories where couple_id = $1 "
        "and deleted_at is null and superseded_by is null",
        couple.id,
    )
    assert live == []


async def test_a_re_extraction_does_not_recover_what_was_forgotten(
    couples: Couples, worker: PostgresDatabase, api: PostgresDatabase
) -> None:
    couple = await couples.create()
    chat = await talk(couples, couple, "Mi perro se llama Rex", "Mañana tengo examen")
    dog = await kept_with_source(
        couples, couple, chat, "Bruno tiene un perro, Rex.", chat.said[:1]
    )
    await forget_as_bruno(api, couple, dog)
    # The extraction of the conversation runs again, as when its version changes.
    extractor = FakeMemoryExtractor(
        candidates=[
            memory_candidate("Bruno tiene un perro, Rex.", chat.said[:1]),
            memory_candidate("Bruno tiene un perro llamado Rex.", chat.said[:1]),
            memory_candidate("Bruno tiene un examen mañana.", chat.said[1:]),
        ],
        # The extractor read what is left, so its episode says nothing of the dog.
        episode="Bruno habló de su examen.",
    )

    assert await run(worker, chat.id, extractor)

    (request,) = extractor.extract_requests
    heard = [message.text for message in request.messages]
    assert "Mi perro se llama Rex" not in heard
    assert "Respuesta a: Mi perro se llama Rex" not in heard
    assert "Mañana tengo examen" in heard
    # Besides the forgotten memory, which stays retired, only what is still told is new.
    contents = {
        text_at(row, "content")
        for row in await kept(couples, chat.id)
        if row["deleted_at"] is None
    }
    assert contents == {
        "Bruno tiene un examen mañana.",
        "Bruno habló de su examen.",
    }
    assert chat.said[0] not in await sources_of_kept(couples, chat)


async def test_the_sweep_purges_what_was_forgotten_31_days_ago_and_not_29(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    old = await remember(couples, couple, "Olvidada hace 31 días.")
    recent = await remember(couples, couple, "Olvidada hace 29 días.")
    edge = await remember(couples, couple, "Olvidada hace 30 días.")
    kept_memory = await remember(couples, couple, "Sigue.")
    replaced = await remember(couples, couple, "Cambiada.", superseded=True)
    for memory, age in ((old, 31), (recent, 29), (edge, 30)):
        await couples.admin.execute(
            "update app.memories set deleted_at = $2 where id = $1",
            memory,
            NOW - timedelta(days=age),
        )

    await sweep(
        db=worker, queue=FakeJobQueue(), clock=FixedClock(NOW), limit=EVERYTHING
    )

    left = await couples.admin.fetch(
        "select id from app.memories where couple_id = $1", couple.id
    )
    ids = {uuid_at(row, "id") for row in left}
    assert old not in ids
    # More than thirty days, not thirty: the memory forgotten exactly 30 days ago waits.
    assert {recent, edge, kept_memory, replaced} <= ids


async def test_purging_a_memory_deletes_its_embedding_and_the_ones_it_replaced(
    couples: Couples, worker: PostgresDatabase
) -> None:
    couple = await couples.create()
    old = await remember(couples, couple, "Primera versión.")
    current = await remember(couples, couple, "Segunda versión.")
    await couples.admin.execute(
        "update app.memories set superseded_by = $2 where id = $1", old, current
    )
    await couples.admin.execute(
        "update app.memories set deleted_at = $2 where id = $1",
        current,
        NOW - timedelta(days=31),
    )

    await sweep(
        db=worker, queue=FakeJobQueue(), clock=FixedClock(NOW), limit=EVERYTHING
    )

    # Nothing is left that says what was forgotten, and the first version does not come
    # back to life as an active memory.
    left = await couples.admin.fetch(
        "select id from app.memories where id = any($1::uuid[])", [old, current]
    )
    assert left == []


async def test_the_sweep_purges_the_memories_of_every_couple_and_enqueues_as_before(
    couples: Couples, worker: PostgresDatabase
) -> None:
    ours, theirs = await couples.create(), await couples.create()
    mine = await remember(couples, ours, "Mía.")
    other = await remember(couples, theirs, "Suya.")
    for memory in (mine, other):
        await couples.admin.execute(
            "update app.memories set deleted_at = $2 where id = $1",
            memory,
            NOW - timedelta(days=40),
        )
    chat = await talk(couples, ours, "Hola")
    queue = FakeJobQueue()

    enqueued = await sweep(
        db=worker, queue=queue, clock=FixedClock(NOW), limit=EVERYTHING
    )

    assert ExtractMemories(chat.id) in queue.jobs
    assert enqueued >= 1
    left = await couples.admin.fetch(
        "select id from app.memories where id = any($1::uuid[])", [mine, other]
    )
    assert left == []
