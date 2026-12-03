"""The pet's memories (GLOSSARY.md, «Memoria»), a job of the worker: a sweep finds the
conversations left alone for twenty minutes and enqueues their extraction, and the
extraction follows the seven steps of «Datos y vectores»: close, extract with the model,
filter in code, embed, reconcile with what is remembered, write without destroying and
mark. Every step can be repeated: all that is written goes in one transaction, so a job
that dies before it leaves nothing, and the next sweep takes the conversation again.
"""

import logging
from collections.abc import Sequence
from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from twochi_application.actors import SystemActor
from twochi_application.ficha_purge import purge_ficha
from twochi_application.jobs import ExtractMemories
from twochi_application.ports import (
    Clock,
    Database,
    Embedder,
    EmbeddingReply,
    ExtractionMessage,
    ExtractionReply,
    ExtractionRequest,
    JobQueue,
    MemoryExtractor,
    MemoryTalk,
    MemoryWrite,
    MessageRole,
    NewMemory,
    ReconcileCase,
    ReconcileReply,
    ReconcileRequest,
    ShownMemory,
)
from twochi_domain.chat import CONVERSATION_IDLE, ChatMode
from twochi_domain.ids import MemoryId
from twochi_domain.memory import (
    FAILURE_WINDOW,
    MAX_EXTRACTION_FAILURES,
    MemoryAction,
    MemoryCandidate,
    MemoryChoice,
    MemoryKind,
    StoredMemory,
    Subject,
    content_hash,
    conversation_closed,
    first_message_within,
    keep_candidates,
    nearest,
    purge_cutoff,
    settle,
    usable_episode,
)

_log = logging.getLogger(__name__)

# How many conversations one sweep enqueues; what is left waits for the next one.
SWEEP_LIMIT = 50
# What the episode weighs next to the memories it summarizes.
_EPISODE_IMPORTANCE = 5
_ADD = MemoryChoice(MemoryAction.ADD, None)
_ACTOR = SystemActor("extract_memories")


async def sweep(
    *, db: Database, queue: JobQueue, clock: Clock, limit: int = SWEEP_LIMIT
) -> int:
    """Enqueue the extraction of the normal conversations left alone for longer than
    the chat keeps them open and not yet extracted, the oldest first; how many.

    A conversation the queue still holds from the last sweep is enqueued again: the
    extraction of one already done does nothing. One that failed three sweeps is left
    alone, and the ones that failed before wait behind those that never did, so none
    starves the newer.

    The same sweep deletes for good the memories a person forgot more than thirty days
    ago (ADR 0030), after it has enqueued: a purge that fails does not hold the
    extractions back. Then, in a transaction of its own, what was deleted from the
    Ficha (ADR 0034).
    """
    now = clock.now()
    async with db.transaction(SystemActor("sweep")) as tx:
        due = await tx.memories.due(
            idle_before=now - CONVERSATION_IDLE,
            limit=limit,
            max_failures=MAX_EXTRACTION_FAILURES,
        )
    for conversation in due:
        await queue.enqueue(ExtractMemories(conversation))
    async with db.transaction(SystemActor("sweep")) as tx:
        purged = await tx.memories.purge(forgotten_before=purge_cutoff(now))
    _log.info("memory sweep: conversations=%d purged=%d", len(due), purged)
    await purge_ficha(db=db, now=now)
    return len(due)


async def extract_memories(
    job: ExtractMemories,
    *,
    db: Database,
    extractor: MemoryExtractor,
    embedder: Embedder,
    clock: Clock,
) -> bool:
    """Extract the memories of a conversation and mark it done; whether it wrote.

    It writes nothing and asks nothing of the models for a conversation that does not
    exist, is a mirror's, is still open or was already extracted. The models answer with
    no transaction open. If the conversation moved on meanwhile, nothing is written and
    the sweep takes it again. A memory is born private to the person who talked, and
    the model sees only the memories that person may read. A message the person
    forgets while the models work is in no memory: the conversation is then no longer
    as it was read, and the sweep takes it again without the message.
    """
    now = clock.now()
    async with db.transaction(_ACTOR) as tx:
        talk = await tx.memories.talk(job.conversation_id)
    if (
        talk is None
        or talk.mode is ChatMode.MIRROR
        or talk.extracted
        or not conversation_closed(talk.last_message_at, now)
    ):
        return False
    try:
        return await _extract(talk, db, extractor, embedder, now)
    except Exception:
        await _record_failure(db, talk, now)
        raise


async def _record_failure(db: Database, talk: MemoryTalk, now: datetime) -> None:
    """Count the failure on the conversation; if even that cannot be done, the job's own
    error is the one that matters."""
    try:
        async with db.transaction(_ACTOR) as tx:
            await tx.memories.record_failure(
                talk.conversation_id, at=now, window=FAILURE_WINDOW
            )
    except Exception as error:
        _log.warning("extraction failure not counted: %s", type(error).__name__)


async def _extract(
    talk: MemoryTalk,
    db: Database,
    extractor: MemoryExtractor,
    embedder: Embedder,
    now: datetime,
) -> bool:
    # Only the end of a conversation too long for the prompt is read: the oldest
    # messages go, whole, so that the answer fits the model's `max_tokens`.
    start = first_message_within([m.text for m in talk.messages])
    if start:
        _log.info(
            "extraction transcript cut: dropped=%d read=%d",
            start,
            len(talk.messages) - start,
        )
    messages = [
        ExtractionMessage(m.id, m.role, m.text, m.created_at.astimezone(_zone(talk)))
        for m in talk.messages[start:]
    ]
    person = {m.id for m in messages if m.role is MessageRole.USER}
    pet = {m.id for m in messages if m.role is MessageRole.PET}
    if not person:
        # Nothing the person said: done, without asking anything of the models.
        return await _store(db, talk, [], [], "", extractor.version, now)

    extracted = await extractor.extract(
        ExtractionRequest(talk.speaker_name, talk.partner_name, tuple(messages))
    )
    kept = keep_candidates(
        extracted.candidates,
        person_messages=person,
        pet_messages=pet,
        known_hashes=(),
    )
    episode = usable_episode(extracted.episode)
    async with db.transaction(_ACTOR) as tx:
        known = await tx.memories.known_hashes(
            talk.pet_id,
            [content_hash(c.content) for c in kept]
            + ([content_hash(episode)] if episode else []),
        )
    kept = keep_candidates(
        kept, person_messages=person, pet_messages=pet, known_hashes=known
    )
    if episode is not None and content_hash(episode) in known:
        episode = None

    texts = [c.content for c in kept] + ([episode] if episode else [])
    embedded = await _embed(embedder, texts)
    vectors = embedded.vectors

    async with db.transaction(_ACTOR) as tx:
        readable = await tx.memories.readable(talk.pet_id, talk.speaker)
    near = [nearest(vector, readable) for vector in vectors[: len(kept)]]
    reconciled = await _reconcile(extractor, talk, kept, near)

    additions: list[NewMemory] = []
    deletions: list[MemoryId] = []
    choices = iter(reconciled.choices if reconciled else ())
    for candidate, vector, similar in zip(
        kept, vectors[: len(kept)], near, strict=True
    ):
        proposed = next(choices, _ADD) if similar else _ADD
        choice = settle(proposed, [memory.id for memory in similar if memory.own])
        if choice.action in {MemoryAction.ADD, MemoryAction.UPDATE}:
            additions.append(_new_memory(candidate, vector, talk, choice.target))
        elif choice.action is MemoryAction.DELETE and choice.target is not None:
            deletions.append(choice.target)
    if episode is not None:
        additions.append(_episode(episode, vectors[-1], talk, person))

    stored = await _store(
        db,
        talk,
        additions,
        deletions,
        embedded.model,
        extractor.version,
        now,
    )
    _log_figures(stored, extracted, kept, additions, deletions, reconciled, embedded)
    return stored


def _zone(talk: MemoryTalk) -> ZoneInfo:
    return ZoneInfo(talk.timezone)


async def _embed(embedder: Embedder, texts: Sequence[str]) -> EmbeddingReply:
    if not texts:
        return EmbeddingReply((), "", 0, Decimal(0))
    return await embedder.embed_documents(texts)


async def _reconcile(
    extractor: MemoryExtractor,
    talk: MemoryTalk,
    kept: Sequence[MemoryCandidate],
    near: Sequence[tuple[StoredMemory, ...]],
) -> ReconcileReply | None:
    """The model's choice for each candidate that has memories like it; with none, the
    candidate is simply added and nothing is asked."""
    cases = tuple(
        ReconcileCase(
            candidate.content,
            tuple(ShownMemory(memory.id, memory.content) for memory in similar),
        )
        for candidate, similar in zip(kept, near, strict=True)
        if similar
    )
    if not cases:
        return None
    return await extractor.reconcile(
        ReconcileRequest(talk.speaker_name, talk.partner_name, cases)
    )


def _new_memory(
    candidate: MemoryCandidate,
    vector: tuple[float, ...],
    talk: MemoryTalk,
    supersedes: MemoryId | None,
) -> NewMemory:
    subject = {
        Subject.SPEAKER: talk.speaker,
        Subject.PARTNER: talk.partner,
        Subject.OTHER: None,
    }[candidate.subject]
    day = candidate.occurred_on
    return NewMemory(
        candidate=candidate,
        subject=subject,
        occurred_at=datetime.combine(day, time(), tzinfo=_zone(talk)) if day else None,
        embedding=vector,
        supersedes=supersedes,
    )


def _episode(
    text: str, vector: tuple[float, ...], talk: MemoryTalk, person: set[int]
) -> NewMemory:
    candidate = MemoryCandidate(
        content=text,
        kind=MemoryKind.EPISODE,
        subject=Subject.SPEAKER,
        occurred_on=None,
        importance=_EPISODE_IMPORTANCE,
        source_message_ids=tuple(sorted(person)),
    )
    return NewMemory(candidate, talk.speaker, None, vector)


async def _store(
    db: Database,
    talk: MemoryTalk,
    additions: list[NewMemory],
    deletions: list[MemoryId],
    embedding_model: str,
    version: str,
    now: datetime,
) -> bool:
    async with db.transaction(_ACTOR) as tx:
        return await tx.memories.store(
            MemoryWrite(
                conversation_id=talk.conversation_id,
                couple_id=talk.couple_id,
                pet_id=talk.pet_id,
                speaker=talk.speaker,
                last_message_at=talk.last_message_at,
                last_forgotten_at=talk.last_forgotten_at,
                memories=tuple(additions),
                deletions=tuple(deletions),
                embedding_model=embedding_model,
                extraction_version=version,
                at=now,
            )
        )


def _log_figures(
    stored: bool,
    extracted: ExtractionReply,
    kept: Sequence[MemoryCandidate],
    additions: Sequence[NewMemory],
    deletions: Sequence[MemoryId],
    reconciled: ReconcileReply | None,
    embedded: EmbeddingReply,
) -> None:
    """Only the figures: what was said and what was kept never go to a log."""
    cost = extracted.usage.cost_usd
    cost += reconciled.usage.cost_usd if reconciled else Decimal(0)
    cost += embedded.cost_usd
    _log.info(
        "memories extracted: stored=%s proposed=%d kept=%d written=%d deleted=%d "
        "embedding_tokens=%d cost_usd=%s",
        stored,
        len(extracted.candidates),
        len(kept),
        len(additions),
        len(deletions),
        embedded.tokens,
        cost,
    )
