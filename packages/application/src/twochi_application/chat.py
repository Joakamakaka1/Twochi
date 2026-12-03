"""The chat (GLOSSARY.md, «Conversación» and «Turno»): a person writes and the pet
answers with its voice. Short transactions, and the voice and the embedder outside all
of them (Arquitectura y convenciones, «Un caso de uso de principio a fin»).

The answer comes whole (`take_turn`) or by parts (`stream_turn`): the pet's mood, its
text as it is written and, last, the turn. Both are the same three transactions, and
nothing is final until the whole turn is: the stored message, its metrics and the
buttons come from it, never from the parts.

The mode comes from the person's place on the pet, never from the client (ADR 0031): the
caretaker talks in `normal`; the person it represents tries how it sounds in `mirror`,
which has its own conversations and changes nothing of the game.

The pet recalls what the caretaker told it in other conversations (ADR 0032): between
the first transaction and the voice the message is embedded, with two seconds, and a
short transaction reads the nearest memories the caretaker may read. A pet that cannot
recall answers anyway, and the mirror never recalls."""

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import datetime

from twochi_application.actors import UserActor
from twochi_application.care import IdempotencyKeyReusedError, PetNotFoundError
from twochi_application.fallbacks import FallbackReason, fallback_turn
from twochi_application.jobs import TurnRecorded
from twochi_application.ports import (
    Claim,
    Clock,
    ConversationHistory,
    Database,
    Embedder,
    JobQueue,
    MessageRole,
    MessageStatus,
    PetVoice,
    PetVoiceError,
    StoredClaim,
    Transaction,
    VoiceFailure,
    VoiceReply,
    VoiceRequest,
    VoiceState,
    VoiceText,
)
from twochi_domain.care import PETTING_WINDOW
from twochi_domain.chat import (
    CONVERSATION_IDLE,
    ENQUEUE_TIMEOUT,
    HISTORY_LIMIT,
    TURN_BUDGET,
    ChatMode,
    chat_mode,
    claim_stale,
)
from twochi_domain.errors import TwochiError
from twochi_domain.ids import PersonaVersionId, PetId
from twochi_domain.memory import (
    RECALL_CANDIDATES,
    RECALL_QUERY_TIMEOUT,
    Recalled,
    rank,
    recall_query,
    recallable_by,
)
from twochi_domain.persona import PetPeople, RenderedPersona, render_persona
from twochi_domain.pet import Pet, read_pet
from twochi_domain.proposals import Vetted, vet_proposals
from twochi_domain.turn import (
    Animation,
    Emotion,
    ProposedAction,
    Turn,
    TurnFault,
    held_words,
    partial_faults,
    shown_text,
    turn_faults,
    turn_over_budget,
    whole_words,
)

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TakeTurn:
    """A message to a pet; its key makes a retry never pay another answer."""

    actor: UserActor
    pet_id: PetId
    client_message_id: str
    text: str


@dataclass(frozen=True, slots=True)
class TurnResult:
    """The pet's turn and the chat's mode. `fallback` says why the turn is a fixed
    phrase instead of the voice's, when it is: the response only tells that it is."""

    turn: Turn
    mode: ChatMode
    fallback: FallbackReason | None = None


@dataclass(frozen=True, slots=True)
class TurnState:
    """The pet's emotion and clip: it reacts before it has finished its sentence."""

    emotion: Emotion
    animation: Animation


@dataclass(frozen=True, slots=True)
class TurnText:
    """The text shown so far, whole words only and all of it, not what is new."""

    text: str


@dataclass(frozen=True, slots=True)
class TurnEnd:
    """The turn, validated and stored: the only event that is final, and the only one
    with the buttons."""

    result: TurnResult


@dataclass(frozen=True, slots=True)
class TurnReplacement:
    """The fixed phrase, which takes the place of whatever was shown: the turn did not
    come out, or the voice said what the caretaker must not read. Nothing was kept."""

    result: TurnResult


type TurnEvent = TurnState | TurnText | TurnEnd | TurnReplacement


class TurnInProgressError(TwochiError):
    """A message with this key is still waiting for the pet's answer."""


@dataclass(frozen=True, slots=True)
class _Open:
    """A message claimed as pending, with what the voice needs to answer it."""

    cmd: TakeTurn
    mode: ChatMode
    claim: Claim
    version: PersonaVersionId | None
    persona: RenderedPersona
    history: ConversationHistory
    request: VoiceRequest
    deadline: datetime
    # What the pet was given of other conversations, to record with its answer.
    recalled: tuple[Recalled, ...] = ()


async def take_turn(
    cmd: TakeTurn,
    *,
    db: Database,
    voice: PetVoice,
    queue: JobQueue,
    clock: Clock,
    embedder: Embedder | None = None,
) -> TurnResult:
    """Answer the person's message with the pet's voice, once per key.

    The first transaction locks the pet, as care actions do (ADR 0009): a duplicate
    waits there and then finds the claim. The voice answers with no transaction open,
    and the third transaction stores its turn, or the fixed phrase, if the message still
    waits, with the proposals the engine would accept as buttons. The turn never
    changes the pet, and its proposals are never applied (ADR 0016). Once an answer is
    stored, the slow work is enqueued for the worker; a queue that fails never breaks
    the turn. In the mirror there are no buttons and nothing is enqueued (ADR 0031).
    Without an embedder, or with one that fails or takes over two seconds, the pet
    answers without recalling (ADR 0032).
    """
    opened = await _begin(cmd, db=db, clock=clock, embedder=embedder)
    if isinstance(opened, TurnResult):
        return opened
    answer = await _ask(voice, opened.request, deadline=opened.deadline, clock=clock)
    return await _settle(opened, answer, db=db, queue=queue, clock=clock)


async def stream_turn(
    cmd: TakeTurn,
    *,
    db: Database,
    voice: PetVoice,
    queue: JobQueue,
    clock: Clock,
    embedder: Embedder | None = None,
) -> AsyncIterator[TurnEvent]:
    """The same turn by parts: the events of the pet answering, in order.

    The message is claimed before this returns, so whatever refuses it (no such pet,
    a message still in flight, a key reused) is raised here, before any event: the
    caller has not started to answer yet. Then come the pet's mood, its text growing a
    whole word at a time and, last, `TurnEnd` or `TurnReplacement`; the stream ends
    there and never raises. A message already answered gets its stored turn, at once.

    The text shown is checked before it is shown, with what the caretaker must never
    read (ADR 0022): an avoided topic or a style sample said whole stops the answer, and
    what was shown is replaced by the fixed phrase. Nothing else is final until the
    end: the stored message, the metrics and the buttons come from the whole turn. The
    memories are read before the first event, as in `take_turn`.
    """
    opened = await _begin(cmd, db=db, clock=clock, embedder=embedder)
    if isinstance(opened, TurnResult):
        return _only(_event_of(opened))
    return _answering(opened, db=db, voice=voice, queue=queue, clock=clock)


def _event_of(result: TurnResult) -> TurnEnd | TurnReplacement:
    return TurnReplacement(result) if result.fallback is not None else TurnEnd(result)


async def _only(event: TurnEvent) -> AsyncIterator[TurnEvent]:
    yield event


async def _begin(
    cmd: TakeTurn, *, db: Database, clock: Clock, embedder: Embedder | None
) -> TurnResult | _Open:
    # The first transaction: a message already answered gives its turn, a new one is
    # claimed as pending with everything the voice will hear but the memories.
    user = cmd.actor.user_id
    async with db.transaction(cmd.actor) as tx:
        now = clock.now()
        pet = await tx.pets.lock(cmd.pet_id)
        mode = None if pet is None else chat_mode(_people(pet), user)
        if pet is None or mode is None:
            raise PetNotFoundError
        stored = await tx.chat.claim_of(user, cmd.client_message_id)
        if stored is not None:
            return await _replay(tx, stored, cmd, mode, now=now)
        conversation = await tx.chat.open_conversation(
            pet.id, user, mode, since=now - CONVERSATION_IDLE
        ) or await tx.chat.start_conversation(pet.id, user, mode, at=now)
        persona, version = await _persona(tx, pet, mode, at=now)
        history = await tx.chat.history(conversation, limit=HISTORY_LIMIT)
        setting = await tx.chat.setting(pet.id)
        if setting is None:
            raise PetNotFoundError
        claim = await tx.chat.claim(
            conversation, user, cmd.client_message_id, cmd.text, at=now
        )
        if claim is None:
            # The key was taken on another pet meanwhile: not this request's to answer.
            raise TurnInProgressError
    # The mirror recalls nothing: its talk is no one's memory (ADR 0031 and 0032).
    recalled = (
        await _recall(cmd, pet.id, history, db=db, clock=clock, embedder=embedder)
        if mode is ChatMode.NORMAL and embedder is not None
        else ()
    )
    request = VoiceRequest(
        pet=read_pet(pet, now=now),
        persona=persona,
        history=history.lines,
        message=cmd.text,
        now=now,
        setting=setting,
        summary=history.summary,
        memories=tuple(memory.content for memory in recalled),
    )
    return _Open(
        cmd=cmd,
        mode=mode,
        claim=claim,
        version=version,
        persona=persona,
        history=history,
        request=request,
        deadline=now + TURN_BUDGET,
        recalled=recalled,
    )


async def _recall(
    cmd: TakeTurn,
    pet_id: PetId,
    history: ConversationHistory,
    *,
    db: Database,
    clock: Clock,
    embedder: Embedder,
) -> tuple[Recalled, ...]:
    # What the pet remembers of what the caretaker said: the message and the end of the
    # pet's last turn are embedded as a query, with no transaction open and two
    # seconds; then a short transaction reads the nearest memories the caretaker may
    # read. Whatever fails, the pet answers without them, and only the type of the
    # error is logged: it may carry what was said (ADR 0032).
    user = cmd.actor.user_id
    previous = next(
        (line.text for line in reversed(history.lines) if line.role is MessageRole.PET),
        None,
    )
    try:
        async with asyncio.timeout(RECALL_QUERY_TIMEOUT.total_seconds()):
            reply = await embedder.embed_query(recall_query(cmd.text, previous))
        async with db.transaction(cmd.actor) as tx:
            near = await tx.recall.nearest(
                pet_id, user, reply.vectors[0], limit=RECALL_CANDIDATES
            )
        return rank(recallable_by(user, pet_id, near), clock.now())
    except Exception as error:
        _log.warning("pet recall skipped: %s", type(error).__name__)
        return ()


async def _persona(
    tx: Transaction, pet: Pet, mode: ChatMode, *, at: datetime
) -> tuple[RenderedPersona, PersonaVersionId | None]:
    # The caretaker's Ficha is read through the function scoped to them, partner's
    # sensitive topics included, and its version is stored if new. The represented
    # person reads the same rows under plain RLS, which return what is theirs, and
    # only finds a version the caretaker already stored: no permission is opened for
    # them to write one, so a new Ficha may have none yet (ADR 0031).
    if mode is ChatMode.NORMAL:
        persona = render_persona(
            await tx.traits.for_turn(pet.id),
            await tx.affinities.tastes(pet.id),
            await tx.style_samples.for_turn(pet.id),
        )
        return persona, await tx.persona_versions.resolve(pet.id, persona, at=at)
    persona = render_persona(
        await tx.traits.about(pet.id),
        await tx.affinities.tastes(pet.id),
        await tx.style_samples.of(pet.id),
    )
    return persona, await tx.persona_versions.find(pet.id, persona)


def _heard(opened: _Open) -> tuple[str, ...]:
    # Only what the speaker said: the pet's own lines are not theirs.
    return (
        opened.cmd.text,
        *(line.text for line in opened.history.lines if line.role is MessageRole.USER),
    )


async def _settle(
    opened: _Open,
    answer: VoiceReply | FallbackReason,
    *,
    db: Database,
    queue: JobQueue,
    clock: Clock,
) -> TurnResult:
    # The third transaction: the whole turn is judged and stored, or the fixed phrase.
    cmd, claim, persona, mode = opened.cmd, opened.claim, opened.persona, opened.mode
    user = cmd.actor.user_id
    # Only returned once the answer is stored: every other way out returns inside.
    result = _fallback(FallbackReason.VOICE_FAILED, mode)
    async with db.transaction(cmd.actor) as tx:
        faults = (
            ()
            if isinstance(answer, FallbackReason)
            else turn_faults(
                answer.turn,
                avoided=persona.avoided,
                phrases=persona.phrases,
                samples=persona.samples,
                heard=_heard(opened),
            )
        )
        if isinstance(answer, FallbackReason):
            reason = answer
        elif TurnFault.AVOIDED_TOPIC in faults:
            # Whatever the voice said, the code never lets an avoided topic through
            # that the caretaker did not bring up themselves (ADR 0018 and 0020).
            reason = FallbackReason.AVOIDED_TOPIC
        elif faults:
            # The code criteria (1 to 4) are checked here too, whatever the voice is.
            reason = FallbackReason.VOICE_FAILED
        else:
            reason = None
            if turn_over_budget(answer.latency_ms, answer.usage.cost_usd):
                # Criterion 6: the turn is kept, as it is already paid for.
                _log.warning(
                    "pet turn over budget: latency_ms=%d cost_usd=%s",
                    answer.latency_ms,
                    answer.usage.cost_usd,
                )
            # Criterion 5: only what the engine would accept now is a button, and what
            # it drops is kept on the message. Nothing is applied (ADR 0016). Nobody
            # cares for their own pet: the mirror has no buttons and keeps no drops.
            at = clock.now()
            vetted = (
                await _vet(tx, cmd, answer.turn.proposed_actions, at=at)
                if mode is ChatMode.NORMAL
                else Vetted(kept=(), dropped=())
            )
            turn = replace(answer.turn, proposed_actions=vetted.kept)
            kept = replace(answer, turn=turn)
            if not await tx.chat.complete(
                claim, user, kept, opened.version, at=at, dropped=vetted.dropped
            ):
                # Given up as lost while the voice answered: its retry got the fixed
                # phrase.
                return _fallback(FallbackReason.VOICE_FAILED, mode)
            # What the pet was given goes with the answer it was given for, and only
            # when the answer comes out: a fixed phrase recalled nothing.
            await tx.recall.record(claim.message_id, user, opened.recalled, at=at)
            result = TurnResult(turn=turn, mode=mode)
        if reason is not None:
            # Why is only logged, without content: a column the speaker reads would
            # tell them they touched a sensitive topic (ADR 0018).
            _log.info("pet turn fell back: %s", reason.value)
            fixed = fallback_turn(reason)
            await tx.chat.fail(claim, user, fixed, opened.version, at=clock.now())
            return _fallback(reason, mode)
    # The answer is committed: now the worker may read it. The mirror leaves it nothing:
    # its talk is no one's memory and no summary of it is needed.
    if mode is ChatMode.NORMAL:
        await _enqueue(queue, TurnRecorded(claim.conversation_id))
    return result


async def _answering(
    opened: _Open, *, db: Database, voice: PetVoice, queue: JobQueue, clock: Clock
) -> AsyncIterator[TurnEvent]:
    persona = opened.persona
    heard = _heard(opened)
    # The turn's whole budget is one deadline: it is counted on the loop's own clock
    # so each wait for the voice can be bounded by it without holding the stream.
    left = max((opened.deadline - clock.now()).total_seconds(), 0.0)
    limit = asyncio.get_running_loop().time() + left
    answer: VoiceReply | FallbackReason = FallbackReason.VOICE_FAILED
    shown = ""
    held = held_words(persona.avoided)
    mood: VoiceState | None = None
    try:
        async with aclosing(
            voice.stream(opened.request, deadline=opened.deadline)
        ) as parts:
            while True:
                try:
                    async with asyncio.timeout_at(limit):
                        part = await anext(parts)
                except StopAsyncIteration:
                    # It ended without giving the whole turn.
                    break
                if isinstance(part, VoiceState):
                    if part != mood:
                        mood = part
                        yield TurnState(part.emotion, part.animation)
                elif isinstance(part, VoiceText):
                    faults = partial_faults(
                        whole_words(part.text),
                        avoided=persona.avoided,
                        phrases=persona.phrases,
                        samples=persona.samples,
                        heard=heard,
                    )
                    if faults:
                        # Stopped before the caretaker reads it: the topic never shows.
                        answer = (
                            FallbackReason.AVOIDED_TOPIC
                            if TurnFault.AVOIDED_TOPIC in faults
                            else FallbackReason.VOICE_FAILED
                        )
                        break
                    text = shown_text(part.text, held=held)
                    if len(text) > len(shown) and text.startswith(shown):
                        shown = text
                        yield TurnText(text)
                else:
                    answer = part
                    break
    except PetVoiceError as error:
        answer = _reason_of(error)
    except TimeoutError:
        answer = FallbackReason.TIMED_OUT
    except Exception as error:
        # A bug in the adapter: the pet still answers, and the message is not left
        # pending for a minute of 409s. Only the type: an error may carry the text.
        _log.error("pet voice failed unexpectedly: %s", type(error).__name__)
        answer = FallbackReason.VOICE_FAILED
    try:
        result = await _settle(opened, answer, db=db, queue=queue, clock=clock)
    except Exception as error:
        # The stream is open and cannot become a 500: the pet says its phrase. The
        # message waits as pending until its retry finds it lost.
        _log.error("pet turn could not be stored: %s", type(error).__name__)
        result = _fallback(FallbackReason.VOICE_FAILED, opened.mode)
    yield _event_of(result)


async def _vet(
    tx: Transaction, cmd: TakeTurn, proposals: Sequence[ProposedAction], *, at: datetime
) -> Vetted:
    # The pet is read again, with its lock, as the care route reads it: the state is the
    # one of this moment, not the one the voice was asked about. Nothing is written.
    if not proposals:
        return Vetted(kept=(), dropped=())
    pet = await tx.pets.lock(cmd.pet_id)
    if pet is None:
        return Vetted(kept=(), dropped=())
    recent = await tx.events.effective_pets_since(pet.id, at - PETTING_WINDOW)
    return vet_proposals(
        pet,
        proposals,
        actor=cmd.actor.user_id,
        now=at,
        recent_effective_pets=recent,
    )


async def _replay(
    tx: Transaction,
    stored: StoredClaim,
    cmd: TakeTurn,
    mode: ChatMode,
    *,
    now: datetime,
) -> TurnResult:
    # Only the same text to the same pet is a retry of that message.
    if (stored.pet_id, stored.text) != (cmd.pet_id, cmd.text):
        raise IdempotencyKeyReusedError
    if stored.status is MessageStatus.PENDING:
        if not claim_stale(stored.created_at, now):
            raise TurnInProgressError
        # Lost: it gets the fixed phrase, unless its answer landed meanwhile.
        claim = Claim(
            message_id=stored.message_id, conversation_id=stored.conversation_id
        )
        fixed = fallback_turn(FallbackReason.VOICE_FAILED)
        await tx.chat.fail(claim, cmd.actor.user_id, fixed, None, at=now)
        stored = (
            await tx.chat.claim_of(cmd.actor.user_id, cmd.client_message_id) or stored
        )
    if stored.reply is None:
        return _fallback(FallbackReason.VOICE_FAILED, mode)
    failed = stored.status is MessageStatus.FAILED
    # The reason is not kept where the speaker reads: a failed one replays as a failure.
    reason = FallbackReason.VOICE_FAILED if failed else None
    # The mirror stores no buttons; whatever a row held, it is never offered back.
    turn = (
        stored.reply
        if mode is ChatMode.NORMAL
        else replace(stored.reply, proposed_actions=())
    )
    return TurnResult(turn=turn, mode=mode, fallback=reason)


async def _enqueue(queue: JobQueue, job: TurnRecorded) -> None:
    # The turn is answered and stored whatever happens here: a job lost is only a
    # summary that rolls late: the next turn's job folds what this one left
    # (Arquitectura y convenciones, «Un caso de uso de principio a fin»). Only the type
    # is logged.
    try:
        async with asyncio.timeout(ENQUEUE_TIMEOUT.total_seconds()):
            await queue.enqueue(job)
    except Exception as error:
        _log.warning("turn job not enqueued: %s", type(error).__name__)


async def _ask(
    voice: PetVoice, request: VoiceRequest, *, deadline: datetime, clock: Clock
) -> VoiceReply | FallbackReason:
    # The voice keeps to the deadline itself; the timeout is the use case's own guard,
    # with what is left of the turn's budget once the first transaction is done.
    left = max((deadline - clock.now()).total_seconds(), 0.0)
    try:
        async with asyncio.timeout(left):
            return await voice.reply(request, deadline=deadline)
    except PetVoiceError as error:
        return _reason_of(error)
    except TimeoutError:
        return FallbackReason.TIMED_OUT
    except Exception as error:
        # A bug in the adapter: the pet still answers, and the message is not left
        # pending for a minute of 409s. Only the type: an error may carry the text.
        _log.error("pet voice failed unexpectedly: %s", type(error).__name__)
        return FallbackReason.VOICE_FAILED


def _reason_of(error: PetVoiceError) -> FallbackReason:
    if error.reason is VoiceFailure.TIMED_OUT:
        return FallbackReason.TIMED_OUT
    if error.reason is VoiceFailure.REFUSED:
        return FallbackReason.REFUSED
    return FallbackReason.VOICE_FAILED


def _fallback(reason: FallbackReason, mode: ChatMode) -> TurnResult:
    return TurnResult(turn=fallback_turn(reason), mode=mode, fallback=reason)


def _people(pet: Pet) -> PetPeople:
    return PetPeople(
        represents_user_id=pet.represents_user_id,
        caretaker_user_id=pet.caretaker_user_id,
    )
