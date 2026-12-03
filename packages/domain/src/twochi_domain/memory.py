"""What the pet keeps as a memory (GLOSSARY.md, «Memoria»): the rules the code applies
to what the model proposes, because the model proposes and the code decides. The filter
that follows the extraction, the memories nearest to a candidate and the choices the
model may make about them live here as pure functions; the prompts only ask."""

import hashlib
import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from enum import StrEnum

from twochi_domain.chat import CONVERSATION_IDLE
from twochi_domain.ids import MemoryId, PetId, UserId
from twochi_domain.persona import neutralize

# One sentence of what a person told, and the summary of the episode (two to four).
MEMORY_MAX_LENGTH = 500
EPISODE_MAX_LENGTH = 1200
# The memories the model sees next to each candidate to choose what to do with it.
SIMILAR_LIMIT = 5
# What `voyage-4-large` returns by default, and the column's size.
EMBEDDING_DIMENSIONS = 1024
IMPORTANCE_RANGE = (1, 10)
# A conversation whose extraction failed this many sweeps is not taken again: what fails
# every time would pay the models every time. The failures of one job, which the queue
# delivers up to three times within a minute or two, count as one.
MAX_EXTRACTION_FAILURES = 3
FAILURE_WINDOW = timedelta(minutes=10)
# What of a conversation the extraction prompt may carry, in characters of its lines.
# The extractor answers inside 8000 tokens, thinking included, and the model writes a
# memory of about 110 tokens for every 300 characters or so of what a person told: 20000
# characters (about 7000 tokens in) leave the answer well inside, and are some 130
# messages, far more than a chat of twenty minutes. Estimated, not measured: the figures
# the extraction logs tell if it must change.
EXTRACTION_TRANSCRIPT_LIMIT = 20_000
# What a line of the prompt adds to its text: `[id] date (weekday) hour Persona: ` with
# an id of 19 digits, the largest there is, and the line break. A test in `twochi_agent`
# renders the real line and keeps this from falling behind the prompt's format.
EXTRACTION_LINE_OVERHEAD = 64
# How long a memory the person forgot is kept, retired and unread, before the
# worker deletes it for good.
FORGET_GRACE = timedelta(days=30)
# What the pet recalls in a turn (Datos y vectores, «Recuperación»): the nearest
# memories the database hands over, the weights of the score (a starting point, to be
# tuned with the evals), the half-life of recency, the similarity under which a memory
# is not recalled at all, and how many reach the prompt. Better none than a wrong one.
RECALL_CANDIDATES = 30
RECALL_LIMIT = 8
RECALL_MIN_SIMILARITY = 0.3
SIMILARITY_WEIGHT = 0.6
RECENCY_WEIGHT = 0.25
IMPORTANCE_WEIGHT = 0.15
RECENCY_HALF_LIFE_DAYS = 30
# What the query asks the embedder: the message and, before it, the end of the pet's
# previous turn, which is what makes sense of a reply such as «sí, ese». No more than
# this many characters of the pet's words, so that its voice never drowns the message.
RECALL_PET_TURN_LIMIT = 300
# The embedder has this long to give the query's vector; past it the turn goes on with
# no memories, since the pet answers within 25 seconds and nothing here may hold it.
RECALL_QUERY_TIMEOUT = timedelta(seconds=2)


class MemoryKind(StrEnum):
    """What a memory is: the `episode` is the summary of a whole conversation."""

    FACT = "fact"
    PREFERENCE = "preference"
    EVENT = "event"
    PLAN = "plan"
    JOKE = "joke"
    EPISODE = "episode"


class Subject(StrEnum):
    """Who a memory is about, from the point of view of who told it: themselves, the
    person their pet represents or somebody else."""

    SPEAKER = "speaker"
    PARTNER = "partner"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class MemoryCandidate:
    """A memory as the model proposes it, before the code filters it."""

    content: str
    kind: MemoryKind
    subject: Subject
    occurred_on: date | None
    importance: int
    source_message_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class StoredMemory:
    """A memory already kept, with the vector its meaning is compared by."""

    id: MemoryId
    content: str
    embedding: tuple[float, ...]
    # Told by the person who is talking, and not shared by their partner: only these are
    # theirs to replace or retire.
    own: bool = True


class MemoryAction(StrEnum):
    """What to do with a candidate next to what is remembered: keep it as new, replace
    a memory with it, drop a memory it contradicts, or nothing."""

    ADD = "add"
    UPDATE = "update"
    DELETE = "delete"
    NOTHING = "nothing"


@dataclass(frozen=True, slots=True)
class MemoryChoice:
    """An action and, for an update or a delete, the memory it acts on."""

    action: MemoryAction
    target: MemoryId | None


def conversation_closed(last_message_at: datetime, now: datetime) -> bool:
    """Whether a conversation has been left alone longer than the chat keeps it open:
    from then on it takes no more messages and its memories can be extracted."""
    return last_message_at < now - CONVERSATION_IDLE


def first_message_within(
    texts: Sequence[str], limit: int = EXTRACTION_TRANSCRIPT_LIMIT
) -> int:
    """Where the transcript the extraction reads starts: the index of the oldest message
    of the longest end of `texts` (oldest first) whose lines weigh `limit` characters at
    most, as the prompt writes them. The oldest messages go whole, never shortened; if
    not even the newest fits, the index is past the end and nothing is read.
    """
    total = 0
    start = len(texts)
    while start > 0:
        total += len(neutralize(texts[start - 1])) + EXTRACTION_LINE_OVERHEAD
        if total > limit:
            break
        start -= 1
    return start


def _normalized(content: str) -> str:
    return " ".join(content.split())


def content_hash(content: str) -> str:
    """The SHA-256 that tells a sentence already kept: the same words in any case and
    spacing are the same memory."""
    return hashlib.sha256(_normalized(content).casefold().encode("utf-8")).hexdigest()


def keep_candidates(
    candidates: Sequence[MemoryCandidate],
    *,
    person_messages: Collection[int],
    pet_messages: Collection[int],
    known_hashes: Collection[str],
) -> tuple[MemoryCandidate, ...]:
    """The candidates that may become memories, with their sentence in one line.

    Out go the empty and the too long, the episode (which is not proposed but written
    from the conversation), those that no message of the person backs, so what only the
    pet said is never remembered, and those whose hash is already kept or repeats an
    earlier candidate's. The sources keep only the messages of the conversation.
    """
    kept: list[MemoryCandidate] = []
    seen = set(known_hashes)
    allowed = set(person_messages) | set(pet_messages)
    for candidate in candidates:
        content = _normalized(candidate.content)
        sources = tuple(sorted(set(candidate.source_message_ids) & allowed))
        digest = content_hash(content)
        if (
            not content
            or len(content) > MEMORY_MAX_LENGTH
            or candidate.kind is MemoryKind.EPISODE
            or not set(sources) & set(person_messages)
            or digest in seen
        ):
            continue
        seen.add(digest)
        low, high = IMPORTANCE_RANGE
        kept.append(
            replace(
                candidate,
                content=content,
                importance=min(max(candidate.importance, low), high),
                source_message_ids=sources,
            )
        )
    return tuple(kept)


def usable_episode(episode: str) -> str | None:
    """The summary of the episode if it says something and is not too long."""
    text = _normalized(episode)
    if not text or len(text) > EPISODE_MAX_LENGTH:
        return None
    return text


def _similarity(query: Sequence[float], other: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(query, other, strict=True))
    norm = math.hypot(*query) * math.hypot(*other)
    # A vector of zeros is near nothing: below every real cosine.
    return dot / norm if norm else -1.0


def nearest(
    query: Sequence[float],
    memories: Sequence[StoredMemory],
    limit: int = SIMILAR_LIMIT,
) -> tuple[StoredMemory, ...]:
    """The `limit` memories with the highest cosine similarity to `query`, nearest
    first; the earlier of two equally near comes first."""
    ranked = sorted(
        memories, key=lambda memory: _similarity(query, memory.embedding), reverse=True
    )
    return tuple(ranked[:limit])


def settle(choice: MemoryChoice, shown: Collection[MemoryId]) -> MemoryChoice:
    """The model's choice, kept to what it was shown: a memory it did not see is never
    changed. An update of one it did not see adds the candidate; a delete of one does
    nothing; adding or doing nothing names no memory."""
    match choice.action:
        case MemoryAction.UPDATE if choice.target in shown:
            return choice
        case MemoryAction.UPDATE:
            return MemoryChoice(MemoryAction.ADD, None)
        case MemoryAction.DELETE if choice.target in shown:
            return choice
        case MemoryAction.DELETE:
            return MemoryChoice(MemoryAction.NOTHING, None)
        case action:
            return MemoryChoice(action, None)


class Visibility(StrEnum):
    """Who may read a memory: only who told it, or both people of the couple."""

    SPEAKER = "speaker"
    COUPLE = "couple"


@dataclass(frozen=True, slots=True)
class KeptMemory:
    """A memory as a person sees it on Recuerdos: the sentence, who told it and who may
    read it. `retired` is set when it was replaced by another, dropped by the extraction
    or forgotten; `forgotten` when the person forgot it, and `dropped` when the
    extraction retired it (action «delete») without the person having forgotten what
    it came from."""

    id: MemoryId
    pet_id: PetId
    speaker: UserId | None
    visibility: Visibility
    kind: MemoryKind
    content: str
    occurred_at: datetime | None
    created_at: datetime
    retired: bool
    # Retired and what it came from forgotten: the person forgot it, not a newer one
    # that replaced it or the extraction that dropped it.
    forgotten: bool = False
    # Retired by the extraction, not replaced, and what it came from is not forgotten:
    # the person may still forget it, with the messages and memories that cite them.
    dropped: bool = False


@dataclass(frozen=True, slots=True)
class Recollections:
    """What the Recuerdos screen lists: what the person told the pet they care for, and
    apart from it what their partner shared with the pet that represents them."""

    mine: tuple[KeptMemory, ...]
    shared_with_my_pet: tuple[KeptMemory, ...]


def _newest_first(memories: Sequence[KeptMemory]) -> tuple[KeptMemory, ...]:
    return tuple(
        sorted(memories, key=lambda m: (m.created_at, str(m.id)), reverse=True)
    )


def recollections_of(
    person: UserId,
    *,
    cares_for: PetId | None,
    represented_by: PetId | None,
    memories: Sequence[KeptMemory],
) -> Recollections:
    """The memories `person` is shown: their own on the pet they care for (shared or
    not) and, apart, those their partner shared with the pet that represents them. A
    memory the partner kept private is never in either list, whatever `memories` holds:
    the query that fetched them narrows them to what the person may read, and this is
    the rule it must also meet. Retired memories are not listed; the newest come
    first."""
    active = [memory for memory in memories if not memory.retired]
    mine = [
        memory
        for memory in active
        if memory.pet_id == cares_for and memory.speaker == person
    ]
    shared = [
        memory
        for memory in active
        if memory.pet_id == represented_by
        and memory.visibility is Visibility.COUPLE
        and memory.speaker is not None
        and memory.speaker != person
    ]
    return Recollections(
        mine=_newest_first(mine), shared_with_my_pet=_newest_first(shared)
    )


def may_change_visibility(memory: KeptMemory, person: UserId) -> bool:
    """Whether `person` may share the memory or stop sharing it: only who told it, and
    only while it is active."""
    return memory.speaker == person and not memory.retired


def may_forget(memory: KeptMemory, person: UserId) -> bool:
    """Whether `person` may forget the memory: only who told it, and only while it is
    active or the extraction dropped it (what it came from is still to forget). The
    partner who reads a memory shared with them did not tell it."""
    return memory.speaker == person and (not memory.retired or memory.dropped)


def purge_cutoff(now: datetime) -> datetime:
    """The moment before which a forgotten memory is deleted for good: only those
    forgotten more than `FORGET_GRACE` ago."""
    return now - FORGET_GRACE


@dataclass(frozen=True, slots=True)
class RecallCandidate:
    """A memory near what was asked, as the database hands it over: the cosine
    similarity to the query comes already computed. `remembered_at` is when the memory
    happened, or when it was told if it says no date. `retired` is set when it was
    replaced or forgotten."""

    id: MemoryId
    pet_id: PetId
    speaker: UserId | None
    visibility: Visibility
    content: str
    similarity: float
    importance: int
    remembered_at: datetime
    retired: bool = False


@dataclass(frozen=True, slots=True)
class Recalled:
    """A memory chosen for the prompt: `rank` counts from 1, the best first, and `score`
    is what put it there."""

    id: MemoryId
    content: str
    rank: int
    score: float
    similarity: float


def recall_query(message: str, previous_turn: str | None) -> str:
    """What the embedder is asked for: the end of the pet's previous turn, if there
    was one, and the person's message after it."""
    if not previous_turn:
        return message
    return f"{previous_turn[-RECALL_PET_TURN_LIMIT:].strip()}\n{message}"


def recallable_by(
    person: UserId, pet_id: PetId, candidates: Sequence[RecallCandidate]
) -> tuple[RecallCandidate, ...]:
    """The candidates the voice may be given when `person` talks to the pet (criterion
    16): active memories of that pet that the person told or that are shared with the
    couple, never what the other one kept private. The query that fetched them already
    narrows them to this; the code checks it again, because what reaches a prompt is
    the code's to decide, not the query's."""
    return tuple(
        candidate
        for candidate in candidates
        if candidate.pet_id == pet_id
        and not candidate.retired
        and (candidate.visibility is Visibility.COUPLE or candidate.speaker == person)
    )


def _score(candidate: RecallCandidate, now: datetime) -> float:
    # What happened ahead of the day it is told (a plan) counts as of today.
    days = max((now - candidate.remembered_at).total_seconds() / 86_400, 0.0)
    return (
        SIMILARITY_WEIGHT * candidate.similarity
        + RECENCY_WEIGHT * 0.5 ** (days / RECENCY_HALF_LIFE_DAYS)
        + IMPORTANCE_WEIGHT * candidate.importance / IMPORTANCE_RANGE[1]
    )


def rank(candidates: Sequence[RecallCandidate], now: datetime) -> tuple[Recalled, ...]:
    """The memories that reach the prompt: those at least `RECALL_MIN_SIMILARITY`
    similar, scored by similarity, recency and importance, the best `RECALL_LIMIT`
    first. A score never makes up for a memory that is not about what was said."""
    scored = [
        (_score(candidate, now), candidate)
        for candidate in candidates
        if candidate.similarity >= RECALL_MIN_SIMILARITY
    ]
    # Equal scores: the more recent first, and the id so that the order is the same
    # whichever way the candidates came.
    scored.sort(key=lambda item: (item[1].remembered_at, str(item[1].id)), reverse=True)
    scored.sort(key=lambda item: item[0], reverse=True)
    return tuple(
        Recalled(
            id=candidate.id,
            content=candidate.content,
            rank=position,
            score=score,
            similarity=candidate.similarity,
        )
        for position, (score, candidate) in enumerate(scored[:RECALL_LIMIT], start=1)
    )
