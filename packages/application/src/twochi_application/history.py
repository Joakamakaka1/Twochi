"""The whole history of a person with a pet (GLOSSARY.md, «Conversación») and the
marks they give its answers, «eso no lo diría» and «me encanta»: all their
conversations in the mode their place on the pet gives them (the caretaker's `normal`,
the represented person's `mirror`, never mixed), paged backwards; a message found by its
key, to recover the pet's answer when the connection was lost; and one verdict per
answer and person, with a note if they want.
"""

from dataclasses import dataclass, replace
from datetime import datetime

from twochi_application.actors import UserActor
from twochi_application.care import PetNotFoundError
from twochi_application.ports import (
    Clock,
    Database,
    HistoryMessage,
    MessageRole,
    MessageStatus,
    Transaction,
)
from twochi_domain.care import PETTING_WINDOW
from twochi_domain.chat import HISTORY_PAGE_SIZE, ChatMode, chat_mode, claim_stale
from twochi_domain.errors import TwochiError
from twochi_domain.feedback import (
    Feedback,
    FeedbackVerdict,
    feedback_source,
)
from twochi_domain.ids import PetId, UserId
from twochi_domain.proposals import OfferedAction, reopened_buttons


class MessageNotFoundError(TwochiError):
    """The message is unknown, or not the caller's to read: they cannot tell which."""


@dataclass(frozen=True, slots=True)
class MessagesPage:
    """A page of the history, oldest first. `next_before` is the message to ask `before`
    for the page that comes earlier, or None when this is the first of the history."""

    messages: tuple[HistoryMessage, ...]
    next_before: int | None


@dataclass(frozen=True, slots=True)
class MessageExchange:
    """A message the caller sent and the pet's answer, once it has one."""

    message: HistoryMessage
    reply: HistoryMessage | None


@dataclass(frozen=True, slots=True)
class GiveFeedback:
    """A verdict on one of the pet's answers, with an optional note."""

    actor: UserActor
    message_id: int
    verdict: FeedbackVerdict
    note: str | None


async def list_messages(
    actor: UserActor,
    pet_id: PetId,
    *,
    before: int | None,
    db: Database,
    clock: Clock,
) -> MessagesPage:
    """A page of the person's messages with the pet across all their conversations in
    their mode, ending before the message `before` or at the newest. A message pending
    past its timeout shows as failed. Forgotten messages stay: they are the speaker's.

    The newest page brings the buttons of the pet's last answer when it is the newest
    message: those the caretaker has not used while the engine would still accept them,
    and those they used as done (TWO-125). No other message brings buttons, and the
    mirror's never do (ADR 0031).
    """
    user = actor.user_id
    now = clock.now()
    async with db.transaction(actor) as tx:
        mode = await _chat_mode(tx, pet_id, user)
        # One more than a page, to know whether there is an earlier one.
        found = await tx.history.page(
            pet_id, user, mode, before=before, limit=HISTORY_PAGE_SIZE + 1
        )
        newest = (
            found[0] if before is None and found and mode is ChatMode.NORMAL else None
        )
        offered = () if newest is None else await _reopened(tx, newest, user, now=now)
    page = tuple(
        _as_seen(message, now, offered=offered if message is newest else ())
        for message in reversed(found[:HISTORY_PAGE_SIZE])
    )
    return MessagesPage(
        messages=page,
        next_before=page[0].id if len(found) > HISTORY_PAGE_SIZE else None,
    )


async def get_message(
    actor: UserActor,
    pet_id: PetId,
    client_message_id: str,
    *,
    db: Database,
    clock: Clock,
) -> MessageExchange:
    """The message the person sent to the pet with this key, and the pet's answer if
    it has one; MessageNotFoundError for any other key, anyone else's included."""
    user = actor.user_id
    async with db.transaction(actor) as tx:
        await _chat_mode(tx, pet_id, user)
        found = await tx.history.exchange(pet_id, user, client_message_id)
    if not found:
        raise MessageNotFoundError
    reply = found[1] if len(found) > 1 else None
    now = clock.now()
    return MessageExchange(
        message=_as_seen(found[0], now),
        reply=None if reply is None else _as_seen(reply, now),
    )


async def give_feedback(cmd: GiveFeedback, *, db: Database, clock: Clock) -> Feedback:
    """Store the verdict on the answer, replacing the actor's earlier one.

    Only a pet's answer of the actor's own conversation can be marked: any other message
    is MessageNotFoundError, as if it did not exist. The source follows the mode of the
    conversation it was said in.
    """
    feedback = Feedback(verdict=cmd.verdict, note=cmd.note)
    async with db.transaction(cmd.actor) as tx:
        mode = await tx.feedback.mode_of(cmd.message_id, cmd.actor.user_id)
        if mode is None or not await tx.feedback.give(
            cmd.message_id,
            cmd.actor.user_id,
            feedback,
            feedback_source(mode),
            at=clock.now(),
        ):
            raise MessageNotFoundError
    return feedback


async def _chat_mode(tx: Transaction, pet_id: PetId, user: UserId) -> ChatMode:
    # The mode comes from the person's place on the pet; whoever has none (or cannot
    # see the pet) gets the same 404.
    people = await tx.pets.people(pet_id)
    mode = None if people is None else chat_mode(people, user)
    if mode is None:
        raise PetNotFoundError
    return mode


async def _reopened(
    tx: Transaction, newest: HistoryMessage, user: UserId, *, now: datetime
) -> tuple[OfferedAction, ...]:
    # The buttons of a pet's answer that is the last word of the chat, as the engine
    # judges them now; none for anything else.
    if newest.role is not MessageRole.PET or not newest.offered:
        return ()
    pet = await tx.pets.cared_by(user)
    if pet is None:
        return ()
    cared = await tx.events.cares_since(pet.id, user, newest.created_at)
    recent = await tx.events.effective_pets_since(pet.id, now - PETTING_WINDOW)
    return reopened_buttons(
        pet,
        [button.proposal for button in newest.offered],
        cared,
        actor=user,
        now=now,
        recent_effective_pets=recent,
    )


def _as_seen(
    message: HistoryMessage,
    now: datetime,
    *,
    offered: tuple[OfferedAction, ...] = (),
) -> HistoryMessage:
    # What the repository read as stored is replaced by what the history shows.
    seen = replace(message, offered=offered)
    if message.status is MessageStatus.PENDING and claim_stale(message.created_at, now):
        return replace(seen, status=MessageStatus.FAILED)
    return seen
