"""Ports: what the use cases need across a network, money or chance boundary."""

from collections.abc import AsyncGenerator, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from twochi_application.actors import Actor
from twochi_application.jobs import Job
from twochi_domain.care import Applied, CareAction, Reaction, SicknessChange
from twochi_domain.catalog import Affinity, ItemKey
from twochi_domain.chat import ChatMode
from twochi_domain.errors import TwochiError
from twochi_domain.feedback import Feedback, FeedbackSource
from twochi_domain.ids import (
    ConversationId,
    CoupleId,
    MemoryId,
    PersonaVersionId,
    PetId,
    StyleSampleId,
    TraitId,
    UserId,
)
from twochi_domain.memory import (
    KeptMemory,
    MemoryCandidate,
    MemoryChoice,
    StoredMemory,
    Visibility,
)
from twochi_domain.needs import Need
from twochi_domain.persona import (
    PersonaTrait,
    Perspective,
    PetPeople,
    RenderedPersona,
    StyleSample,
    TraitCategory,
)
from twochi_domain.pet import Pet, PetReading
from twochi_domain.proposals import DroppedProposal, OfferedAction
from twochi_domain.turn import Animation, Emotion, Turn


class Clock(Protocol):
    """Gives the time. Only its adapter reads the system clock."""

    def now(self) -> datetime:
        """The current moment, in UTC."""
        ...


class PetRepository(Protocol):
    """Pets as the actor of the transaction may see them."""

    async def cared_by(self, user_id: UserId) -> Pet | None:
        """The pet this person cares for, or None if it does not exist or is hidden."""
        ...

    async def representing(self, user_id: UserId) -> PetId | None:
        """The pet that represents this person, or None if not born yet or hidden."""
        ...

    async def timezone_of(self, couple_id: CoupleId) -> str:
        """The IANA time zone of the couple. Its pet is visible to the actor, so the
        couple is too."""
        ...

    async def people(self, pet_id: PetId) -> PetPeople | None:
        """Who the pet represents and who cares for it; None if hidden."""
        ...

    async def lock(self, pet_id: PetId) -> Pet | None:
        """A pet and its needs, locked until the transaction ends; None if hidden."""
        ...

    async def save(self, pet: Pet) -> None:
        """Store the pet's sleep state, sickness and needs."""
        ...


class AffinityRepository(Protocol):
    """The tastes of the pets the actor may see: each pet's affinity with an item."""

    async def affinity(self, pet_id: PetId, item: ItemKey) -> Affinity:
        """The pet's affinity with the item; neutral if its person never rated it."""
        ...

    async def tastes(self, pet_id: PetId) -> Mapping[ItemKey, Affinity]:
        """What the pet's person rated, skipping keys the catalogue no longer holds."""
        ...

    async def rate(
        self, pet_id: PetId, item: ItemKey, affinity: Affinity, *, at: datetime
    ) -> None:
        """Set the pet's affinity with the item, replacing the one it had."""
        ...


@dataclass(frozen=True, slots=True)
class NewPersonaTrait:
    """A trait as its author writes it, before it has an id."""

    pet_id: PetId
    author_user_id: UserId
    perspective: Perspective
    category: TraitCategory
    content: str


class PersonaTraitRepository(Protocol):
    """The Ficha's traits the actor may see under RLS: never a partner's sensitive
    topic. Each write changes only its own column, so an edit and a switch at once
    never undo each other."""

    async def about(self, pet_id: PetId) -> Sequence[PersonaTrait]:
        """The traits on the pet that are not deleted, in the order written."""
        ...

    async def get(self, trait_id: TraitId) -> PersonaTrait | None:
        """A trait by its id, deleted or not; None if hidden."""
        ...

    async def add(
        self, trait: NewPersonaTrait, *, at: datetime, idempotency_key: str
    ) -> PersonaTrait | None:
        """Store a new trait; None if its author already used the key."""
        ...

    async def by_key(self, author: UserId, idempotency_key: str) -> PersonaTrait | None:
        """The trait the author added with this key, if any."""
        ...

    async def edit(self, trait_id: TraitId, content: str) -> bool:
        """Replace the content of a trait not deleted; False if none changed."""
        ...

    async def switch(self, trait_id: TraitId, *, active: bool) -> bool:
        """Switch a trait not deleted off or on; False if none changed."""
        ...

    async def delete(self, trait_id: TraitId, *, at: datetime) -> bool:
        """Mark a trait not deleted as deleted; False if none changed."""
        ...

    async def for_turn(self, pet_id: PetId) -> Sequence[PersonaTrait]:
        """Every active trait of the pet, sensitive topics included, only for its
        caretaker and only to render the Ficha for the voice (ADR 0018); empty for
        anyone else. Never for a route that shows traits."""
        ...


@dataclass(frozen=True, slots=True)
class NewStyleSample:
    """A style sample as its author pastes it, before it has an id."""

    pet_id: PetId
    author_user_id: UserId
    content: str


class StyleSampleRepository(Protocol):
    """The style samples the actor may see under RLS: only their own."""

    async def of(self, pet_id: PetId) -> Sequence[StyleSample]:
        """The samples on the pet that are not deleted, in the order pasted."""
        ...

    async def get(self, sample_id: StyleSampleId) -> StyleSample | None:
        """A sample by its id, deleted or not; None if hidden."""
        ...

    async def add(
        self, sample: NewStyleSample, *, at: datetime, idempotency_key: str
    ) -> StyleSample | None:
        """Store a new sample; None if its author already used the key."""
        ...

    async def by_key(self, author: UserId, idempotency_key: str) -> StyleSample | None:
        """The sample the author added with this key, if any."""
        ...

    async def delete(self, sample_id: StyleSampleId, *, at: datetime) -> bool:
        """Mark a sample not deleted as deleted; False if none changed."""
        ...

    async def for_turn(self, pet_id: PetId) -> Sequence[StyleSample]:
        """The pet's samples, only for its caretaker and only to render the Ficha for
        the voice (ADR 0018); empty for anyone else. Never for a route."""
        ...


class PersonaVersionRepository(Protocol):
    """The rendered Fichas, one per content, immutable and numbered per pet."""

    async def resolve(
        self, pet_id: PetId, rendered: RenderedPersona, *, at: datetime
    ) -> PersonaVersionId:
        """The version with this content, stored as the pet's next one if new. The pet
        must be locked, so two turns never number the same version."""
        ...

    async def find(
        self, pet_id: PetId, rendered: RenderedPersona
    ) -> PersonaVersionId | None:
        """The version with this content if the caretaker already stored it, or None.
        Read-only: the person a pet represents never writes a version (ADR 0031)."""
        ...


class MessageRole(StrEnum):
    """Who says a message: the person who talks, or the pet."""

    USER = "user"
    PET = "pet"


class MessageStatus(StrEnum):
    """Where a person's message is: waiting for the voice, answered or not."""

    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class HistoryLine:
    """One message of the open conversation, as the voice hears it: only its text."""

    role: MessageRole
    text: str


@dataclass(frozen=True, slots=True)
class ConversationHistory:
    """The summary of a conversation's oldest messages and the ones after it."""

    summary: str | None
    lines: tuple[HistoryLine, ...]


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """A message as its speaker reads it back. `status` is a person's message's;
    `emotion` and `animation` come with the pet's answers."""

    id: int
    role: MessageRole
    text: str
    status: MessageStatus | None
    emotion: Emotion | None
    animation: Animation | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class HistoryMessage(ChatMessage):
    """A message of the history, with the mark its speaker gave it if it is a pet's
    answer. Only their own: no one else's mark is ever readable.

    `offered` are the buttons the answer was given with. The repository reads them as
    stored; the history keeps them only on its newest message, judged against the pet
    as it is now (TWO-125)."""

    feedback: Feedback | None = None
    offered: tuple[OfferedAction, ...] = ()


class MessageHistoryRepository(Protocol):
    """The actor's own messages across all their conversations with a pet."""

    async def page(
        self,
        pet_id: PetId,
        user: UserId,
        mode: ChatMode,
        *,
        before: int | None,
        limit: int,
    ) -> Sequence[HistoryMessage]:
        """At most `limit` messages of the person's conversations with the pet in this
        mode, the newest first: all of them, or those before the message `before`."""
        ...

    async def exchange(
        self, pet_id: PetId, user: UserId, client_message_id: str
    ) -> Sequence[HistoryMessage]:
        """The message the person sent to the pet with this key and the pet's answer to
        it, if it has one, oldest first; empty if there is no such message."""
        ...


class FeedbackRepository(Protocol):
    """The marks the actor gave the pet's answers: only theirs, under RLS."""

    async def mode_of(self, message_id: int, user: UserId) -> ChatMode | None:
        """The mode of the conversation of a pet's answer of the person's; None for any
        other message, which is hidden from them or not an answer."""
        ...

    async def give(
        self,
        message_id: int,
        user: UserId,
        feedback: Feedback,
        source: FeedbackSource,
        *,
        at: datetime,
    ) -> bool:
        """Store the mark, replacing the one the person gave the answer before; False if
        there is no such answer."""
        ...


@dataclass(frozen=True, slots=True)
class StoredClaim:
    """A message found by its key: where it was said, what, how it went, and the pet's
    answer once done."""

    message_id: int
    conversation_id: ConversationId
    pet_id: PetId
    text: str
    status: MessageStatus
    created_at: datetime
    reply: Turn | None


@dataclass(frozen=True, slots=True)
class Claim:
    """A person's message just claimed as pending, in its conversation."""

    message_id: int
    conversation_id: ConversationId


class VoiceFailure(StrEnum):
    """Why the voice gave no turn; each one becomes a fixed phrase."""

    FAILED = "failed"
    TIMED_OUT = "timed_out"
    # The provider's safety classifier declined: sending it again gives the same.
    REFUSED = "refused"


class PetVoiceError(TwochiError):
    """The voice gave no turn. Its adapter translates the provider's errors to it."""

    def __init__(self, reason: VoiceFailure) -> None:
        super().__init__(reason.value)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class ChatSetting:
    """Where and between whom the chat happens: the couple's time zone, the person the
    pet represents and the person who talks to it."""

    timezone: str
    person_name: str
    speaker_name: str


@dataclass(frozen=True, slots=True)
class VoiceRequest:
    """What the voice hears: the pet as it is now, the Ficha, the open conversation
    and the new message. The Ficha carries the represented person's sensitive topics,
    only as topics the pet avoids, and the code drops an answer that repeats one
    (ADR 0018); the rest is what the person who reads the answer may see."""

    pet: PetReading
    persona: RenderedPersona
    history: tuple[HistoryLine, ...]
    message: str
    now: datetime
    setting: ChatSetting
    # What the conversation said before the history's first message, if it was folded.
    summary: str | None = None


@dataclass(frozen=True, slots=True)
class VoiceUsage:
    """What a turn cost, for its message to keep."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: Decimal = Decimal(0)


@dataclass(frozen=True, slots=True)
class VoiceReply:
    """The pet's turn and what produced it, to reproduce and cost it."""

    turn: Turn
    model: str
    prompt_version: str
    usage: VoiceUsage
    latency_ms: int
    stop_reason: str | None = None
    trace_id: str | None = None


@dataclass(frozen=True, slots=True)
class VoiceState:
    """The pet's emotion and clip, known before its text: it reacts before it speaks."""

    emotion: Emotion
    animation: Animation


@dataclass(frozen=True, slots=True)
class VoiceText:
    """The pet's text as written so far: everything, not what is new."""

    text: str


# What a voice gives by parts: the mood, the text growing, and last, the whole turn.
type VoicePart = VoiceState | VoiceText | VoiceReply


class PetVoice(Protocol):
    """Generates the pet's turn: across the network, it costs money and it varies."""

    async def reply(self, request: VoiceRequest, *, deadline: datetime) -> VoiceReply:
        """The pet's turn before `deadline`, in two calls at most; PetVoiceError if
        none came."""
        ...

    def stream(
        self, request: VoiceRequest, *, deadline: datetime
    ) -> AsyncGenerator[VoicePart]:
        """The same turn by parts, as it is written: its mood, its text growing and,
        last, the whole turn (`VoiceReply`). Nothing it gives is final until then.

        PetVoiceError if the turn does not come out, even after parts were given: what
        was given is then the use case's to replace. The second call of the turn is
        only made while nothing of the text was given. The caller closes the generator
        (`aclosing`): the call to the model ends with it.
        """
        ...


class ChatRepository(Protocol):
    """The actor's own conversations and messages, as RLS lets only them read."""

    async def claim_of(
        self, user: UserId, client_message_id: str
    ) -> StoredClaim | None:
        """The message the person sent with this key, if any."""
        ...

    async def open_conversation(
        self, pet_id: PetId, user: UserId, mode: ChatMode, *, since: datetime
    ) -> ConversationId | None:
        """The person's latest conversation with the pet in this mode, if its last
        message came at or after `since`."""
        ...

    async def start_conversation(
        self, pet_id: PetId, user: UserId, mode: ChatMode, *, at: datetime
    ) -> ConversationId:
        """A new conversation of the person with the pet."""
        ...

    async def setting(self, pet_id: PetId) -> ChatSetting | None:
        """The couple's time zone and the names of the pet's two people; None if
        hidden."""
        ...

    async def history(
        self, conversation_id: ConversationId, *, limit: int
    ) -> ConversationHistory:
        """What the voice hears of the conversation: its summary, if any, and the last
        `limit` answered messages after it that were not forgotten, oldest first."""
        ...

    async def messages(
        self, conversation_id: ConversationId
    ) -> tuple[ChatMessage, ...]:
        """Every message of the conversation, oldest first."""
        ...

    async def claim(
        self,
        conversation_id: ConversationId,
        user: UserId,
        client_message_id: str,
        text: str,
        *,
        at: datetime,
    ) -> Claim | None:
        """Store the person's message as pending; None if they already used the key."""
        ...

    async def complete(
        self,
        claim: Claim,
        user: UserId,
        reply: VoiceReply,
        persona_version: PersonaVersionId | None,
        *,
        at: datetime,
        dropped: Sequence[DroppedProposal] = (),
    ) -> bool:
        """Mark a pending message done and store the pet's answer to it, with the
        proposals the engine dropped from it; False, and nothing stored, if it no
        longer waits (given up as lost meanwhile). The reply's turn carries only the
        buttons. The version is None in the mirror when the caretaker has not stored
        that Ficha yet."""
        ...

    async def fail(
        self,
        claim: Claim,
        user: UserId,
        turn: Turn,
        persona_version: PersonaVersionId | None,
        *,
        at: datetime,
    ) -> bool:
        """Mark a pending message failed and store the fixed phrase as the pet's answer
        to it; False, and nothing stored, if it no longer waits or already has an
        answer."""
        ...


class PetEventRepository(Protocol):
    """The immutable record of what happens to the pets the actor may see."""

    async def stored_care(
        self, pet_id: PetId, idempotency_key: str
    ) -> StoredCare | None:
        """The event already recorded on this pet with this key, if any."""
        ...

    async def effective_pets_since(self, pet_id: PetId, since: datetime) -> int:
        """How many pettings with effect this pet got after `since`."""
        ...

    async def cares_since(
        self, pet_id: PetId, actor: UserId, since: datetime
    ) -> frozenset[tuple[CareAction, ItemKey | None]]:
        """The care this person gave the pet from the interface after `since`, each as
        its action and its item (none for the actions that take none)."""
        ...

    async def record_care(
        self, care: CareRecord, *, at: datetime, idempotency_key: str
    ) -> None:
        """Record an applied care action, from the interface, under its key."""
        ...

    async def last_reactions(self, pet_id: PetId) -> Mapping[ItemKey, Affinity]:
        """The affinity seen the last time each item was given to the pet, skipping
        items the catalogue no longer holds."""
        ...

    async def care_instants(
        self, couple_id: CoupleId
    ) -> Mapping[UserId, Sequence[datetime]]:
        """When each person of the couple cared for their pet: the care actions
        applied from the interface or the chat. Neither a refusal, which leaves no
        event, nor what the system does counts. A person who never cared is absent."""
        ...


@dataclass(frozen=True, slots=True)
class StoredCare:
    """An event found by its key. `action` is None when it is not a care action from
    the interface, such as a birth; its deltas are then left empty. The reaction and
    the sickness change are the ones seen when it was applied."""

    action: CareAction | None
    actor: UserId | None
    deltas: Mapping[Need, float]
    reaction: Reaction | None = None
    sickness: SicknessChange | None = None


@dataclass(frozen=True, slots=True)
class CareRecord:
    """An applied care action as its event stores it: the pet is the one after it."""

    actor: UserId
    action: CareAction
    applied: Applied


@dataclass(frozen=True, slots=True)
class SessionMessage:
    """A message of a conversation that its summary does not cover yet."""

    id: int
    line: HistoryLine


@dataclass(frozen=True, slots=True)
class SessionState:
    """A conversation's summary, the last message it covers and the answered messages
    after that one, oldest first."""

    summary: str | None
    through_message_id: int | None
    # The moment something of the conversation was last forgotten, as it was read: a
    # fold stores only if it is still that, so a message forgotten meanwhile is in no
    # summary.
    last_forgotten_at: datetime | None
    messages: tuple[SessionMessage, ...]


class SessionRepository(Protocol):
    """The conversations' summaries, for the worker's jobs only."""

    async def unsummarized(
        self, conversation_id: ConversationId, *, limit: int
    ) -> SessionState | None:
        """The conversation's summary and its first `limit` answered messages after it
        that were not forgotten; None if it does not exist."""
        ...

    async def fold(
        self,
        conversation_id: ConversationId,
        *,
        summary: str,
        through_message_id: int,
        after_message_id: int | None,
        last_forgotten_at: datetime | None,
    ) -> bool:
        """Store the summary, now covering up to `through_message_id`, if it still
        covered up to `after_message_id` (another worker may have folded meanwhile) and
        nothing was forgotten of the conversation since `last_forgotten_at`; False, and
        nothing stored, if not."""
        ...


@dataclass(frozen=True, slots=True)
class TalkMessage:
    """A message the extraction reads: one of the person, or an answer of the pet to one
    that was not forgotten."""

    id: int
    role: MessageRole
    text: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class MemoryTalk:
    """A conversation as its memories are extracted: between whom, where and when, its
    state and what the pet and the person said, oldest first."""

    conversation_id: ConversationId
    couple_id: CoupleId
    pet_id: PetId
    mode: ChatMode
    speaker: UserId
    speaker_name: str
    partner: UserId
    partner_name: str
    timezone: str
    last_message_at: datetime
    # The moment something of it was last forgotten, as it was read.
    last_forgotten_at: datetime | None
    extracted: bool
    messages: tuple[TalkMessage, ...]


@dataclass(frozen=True, slots=True)
class NewMemory:
    """A memory to write: the candidate as the code kept it, its vector, who it is
    about and, if it replaces one, which."""

    candidate: MemoryCandidate
    subject: UserId | None
    occurred_at: datetime | None
    embedding: tuple[float, ...]
    supersedes: MemoryId | None = None


@dataclass(frozen=True, slots=True)
class MemoryWrite:
    """What the extraction of a conversation changes, all or nothing: the memories it
    writes (private to `speaker`), the ones it retires and the mark that the
    conversation is done. `last_message_at` and `last_forgotten_at` are the ones it read
    the conversation at."""

    conversation_id: ConversationId
    couple_id: CoupleId
    pet_id: PetId
    speaker: UserId
    last_message_at: datetime
    last_forgotten_at: datetime | None
    memories: tuple[NewMemory, ...]
    deletions: tuple[MemoryId, ...]
    embedding_model: str
    extraction_version: str
    at: datetime


class MemoryRepository(Protocol):
    """The pets' memories and the conversations they come from, for the worker's jobs
    only: its role reads every couple's, so each query names whose it wants."""

    async def due(
        self, *, idle_before: datetime, limit: int, max_failures: int
    ) -> Sequence[ConversationId]:
        """The normal conversations whose memories were not extracted, whose last
        message came before `idle_before` and whose extraction failed fewer than
        `max_failures` times: those that never failed first, then the oldest first."""
        ...

    async def record_failure(
        self, conversation_id: ConversationId, *, at: datetime, window: timedelta
    ) -> None:
        """Count a failed extraction of the conversation, only if the last one failed
        more than `window` before: the retries of one job count once. Only the count
        and the moment are kept, never what failed."""
        ...

    async def talk(self, conversation_id: ConversationId) -> MemoryTalk | None:
        """The conversation with the messages the extraction may read: the person's
        answered ones and the pet's answers to them, none forgotten; None if it does
        not exist."""
        ...

    async def known_hashes(
        self, pet_id: PetId, hashes: Collection[str]
    ) -> frozenset[str]:
        """Which of these content hashes the pet already has, kept, replaced or
        deleted."""
        ...

    async def readable(self, pet_id: PetId, speaker: UserId) -> Sequence[StoredMemory]:
        """The pet's active memories that `speaker` may read, their own and those shared
        with the couple, never the other person's private ones."""
        ...

    async def store(self, write: MemoryWrite) -> bool:
        """Write everything in one go, if the conversation is still as it was read (no
        new message, nothing forgotten) and not marked; False, and nothing written, if
        not. A memory whose hash the pet already has is not written twice, and a memory
        retired or replaced meanwhile is left as it is."""
        ...

    async def purge(self, *, forgotten_before: datetime) -> int:
        """Delete for good the memories retired (`deleted_at`) before
        `forgotten_before`, forgotten by a person or dropped by the extraction, and with
        them the ones they replaced; how many it deleted directly."""
        ...


class RecollectionRepository(Protocol):
    """The memories as the person of the transaction may read them (the Recuerdos
    screen): what they told the pet and what their partner shared, never what the
    partner kept private. The vector and the sources stay out."""

    async def active_on(self, pet_ids: Sequence[PetId]) -> Sequence[KeptMemory]:
        """The active memories of these pets that the person may read, in no order: the
        domain sorts them."""
        ...

    async def get(self, memory_id: MemoryId) -> KeptMemory | None:
        """A memory the person may read, retired or not; None if unknown or hidden."""
        ...

    async def set_visibility(
        self, memory_id: MemoryId, speaker: UserId, visibility: Visibility
    ) -> KeptMemory | None:
        """Change who reads a memory that `speaker` told and that is still active, and
        return it as stored; None, and nothing changed, if there is no such memory."""
        ...

    async def forget(self, memory_id: MemoryId, speaker: UserId) -> bool:
        """Forget a memory that `speaker` told and that is not forgotten yet: retire it,
        take it back from the couple and mark the messages it came from, with the pet's
        answers to them, as forgotten; retire every memory of theirs that cites one of
        those messages, and drop the summary of their conversation. All or nothing;
        False, and nothing changed, if there is no such memory."""
        ...


class JobQueueError(TwochiError):
    """A job could not be enqueued. Its adapter translates the provider's errors."""


class JobQueue(Protocol):
    """Hands slow work to the worker: across the network, and it can fail."""

    async def enqueue(self, job: Job) -> None:
        """Enqueue the job for the worker; JobQueueError if it could not be."""
        ...


@dataclass(frozen=True, slots=True)
class SummaryRequest:
    """What the summarizer folds: the summary so far, if any, and the messages that
    come after what it covers, oldest first."""

    summary: str | None
    lines: tuple[HistoryLine, ...]


@dataclass(frozen=True, slots=True)
class SummaryReply:
    """The new summary and what producing it cost."""

    summary: str
    model: str
    usage: VoiceUsage


class SessionSummarizerError(TwochiError):
    """The summarizer gave no usable summary. Its adapter translates the provider's
    errors to it."""


class SessionSummarizer(Protocol):
    """Folds messages into a conversation's summary: across the network, it costs money
    and it varies. Haiku is on the other side (spec TWO-60, «Agente»)."""

    async def summarize(self, request: SummaryRequest) -> SummaryReply:
        """The summary of the old one and the new messages; SessionSummarizerError if
        none came."""
        ...


@dataclass(frozen=True, slots=True)
class PiiFinding:
    """A kind of personal data the screening found in a message: the highest confidence
    of any of its findings, from 0 to 1, and how many there were. Not where in the text,
    and never the text itself."""

    type: str
    confidence: float
    count: int = 1


@dataclass(frozen=True, slots=True)
class ScreeningScores:
    """What the screening of a message measured: how strongly it matches each prompt
    attack and each harmful category, from 0 to 1, and the personal data it found. Only
    numbers and names: the message is not in it. It decides nothing (shadow mode)."""

    prompt_attack: Mapping[str, float]
    content: Mapping[str, float]
    pii: tuple[PiiFinding, ...]
    # More personal data was found than the service reports.
    pii_truncated: bool = False


class InputScreenError(TwochiError):
    """The screening gave no scores. Its adapter translates the provider's errors to
    it, and none of them carries the text."""


class InputScreen(Protocol):
    """Screens what a person said: across the network, to a third party, and it can
    fail. Bedrock Guardrails is on the other side, in Stockholm (spec TWO-60,
    «Guardrails y mensajería»). It only measures: nothing is blocked on its answer."""

    async def screen(self, text: str) -> ScreeningScores:
        """The scores of the message; InputScreenError if none came."""
        ...


@dataclass(frozen=True, slots=True)
class UnscreenedMessage:
    """A message of the person that holds no screening yet."""

    id: int
    text: str


class ScreeningRepository(Protocol):
    """The scores of the shadow screening, for the worker's jobs only."""

    async def unscreened(
        self, conversation_id: ConversationId, *, limit: int
    ) -> tuple[UnscreenedMessage, ...]:
        """The newest `limit` messages of the person in the conversation that were not
        forgotten and hold no screening yet, newest first."""
        ...

    async def store(self, message_id: int, scores: ScreeningScores) -> None:
        """Keep the scores in the message if it still has none; nothing changes if it
        has (another job came first)."""
        ...


@dataclass(frozen=True, slots=True)
class ExtractionMessage:
    """A message of the conversation as the extractor reads it, with when it was said
    in the couple's time zone."""

    id: int
    role: MessageRole
    text: str
    sent_at: datetime


@dataclass(frozen=True, slots=True)
class ExtractionRequest:
    """What the extractor reads: who talked, the person their pet represents (the
    names the memories use) and the conversation, oldest first."""

    speaker_name: str
    partner_name: str
    messages: tuple[ExtractionMessage, ...]


@dataclass(frozen=True, slots=True)
class ExtractionReply:
    """The candidates the model proposes, the summary of the episode and what it cost.
    The code filters the candidates; nothing here is yet a memory."""

    candidates: tuple[MemoryCandidate, ...]
    episode: str
    model: str
    usage: VoiceUsage


@dataclass(frozen=True, slots=True)
class ShownMemory:
    """A memory the model sees next to a candidate."""

    id: MemoryId
    content: str


@dataclass(frozen=True, slots=True)
class ReconcileCase:
    """A candidate and the memories most like it that the speaker may read."""

    candidate: str
    similar: tuple[ShownMemory, ...]


@dataclass(frozen=True, slots=True)
class ReconcileRequest:
    """The cases the model decides in one call: add, update, delete or nothing."""

    speaker_name: str
    partner_name: str
    cases: tuple[ReconcileCase, ...]


@dataclass(frozen=True, slots=True)
class ReconcileReply:
    """One choice per case, in the order of the request, and what it cost."""

    choices: tuple[MemoryChoice, ...]
    model: str
    usage: VoiceUsage


class MemoryExtractorError(TwochiError):
    """The extractor gave no usable answer. Its adapter translates the provider's errors
    to it."""


class MemoryExtractor(Protocol):
    """Extracts memories from a conversation and decides what to do with them next to
    what is remembered: across the network, it costs money and it varies. Haiku is on
    the other side (spec TWO-60, «Agente»)."""

    @property
    def version(self) -> str:
        """Which extraction this is: it changes with the prompts, the schemas and the
        model, and every memory it writes keeps it."""
        ...

    async def extract(self, request: ExtractionRequest) -> ExtractionReply:
        """The candidates of the conversation and its episode; MemoryExtractorError if
        none came."""
        ...

    async def reconcile(self, request: ReconcileRequest) -> ReconcileReply:
        """A choice for each case; MemoryExtractorError if none came."""
        ...


class EmbedderError(TwochiError):
    """No vectors came. Its adapter translates the provider's errors to it."""


@dataclass(frozen=True, slots=True)
class EmbeddingReply:
    """One vector per text, in the order of the texts, and what they cost."""

    vectors: tuple[tuple[float, ...], ...]
    model: str
    tokens: int
    cost_usd: Decimal


class Embedder(Protocol):
    """Turns text into vectors: across the network, and it costs money."""

    async def embed_documents(self, texts: Sequence[str]) -> EmbeddingReply:
        """The vectors of the texts, as the sentences to be searched later;
        EmbedderError if they did not come."""
        ...


class Transaction(Protocol):
    """The repositories bound to one open transaction."""

    @property
    def pets(self) -> PetRepository: ...

    @property
    def events(self) -> PetEventRepository: ...

    @property
    def affinities(self) -> AffinityRepository: ...

    @property
    def traits(self) -> PersonaTraitRepository: ...

    @property
    def style_samples(self) -> StyleSampleRepository: ...

    @property
    def persona_versions(self) -> PersonaVersionRepository: ...

    @property
    def chat(self) -> ChatRepository: ...

    @property
    def sessions(self) -> SessionRepository: ...

    @property
    def screenings(self) -> ScreeningRepository: ...

    @property
    def memories(self) -> MemoryRepository: ...

    @property
    def recollections(self) -> RecollectionRepository: ...

    @property
    def history(self) -> MessageHistoryRepository: ...

    @property
    def feedback(self) -> FeedbackRepository: ...


class Database(Protocol):
    """A minimal unit of work: one transaction per call, with RLS for the actor."""

    def transaction(self, actor: Actor) -> AbstractAsyncContextManager[Transaction]:
        """Open a transaction that applies RLS for the actor: a person's role and
        claims, or the worker's own role for a job."""
        ...


class DatabaseUnavailableError(TwochiError):
    """The database cannot be reached or is not configured."""
