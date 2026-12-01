"""The whole history of the caretaker with a pet (GLOSSARY.md, «Conversación») and the
marks they give its answers, «eso no lo diría» and «me encanta»: all their
conversations, paged backwards; a message found by its key, to recover the pet's answer
when the connection was lost; and one verdict per answer and person, with a note if
they want.

Its repositories and its transaction are declared here, beside their use cases, so that
`ports.Transaction` stays as it is while the worker's repositories join it (TWO-69): the
composition root hands these use cases a database whose transactions have both.
"""

from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Protocol

from twochi_application.actors import UserActor
from twochi_application.care import PetNotFoundError
from twochi_application.ports import (
    ChatMessage,
    Clock,
    MessageStatus,
    PetRepository,
)
from twochi_domain.chat import HISTORY_PAGE_SIZE, ChatMode, chat_mode, claim_stale
from twochi_domain.errors import TwochiError
from twochi_domain.feedback import (
    Feedback,
    FeedbackSource,
    FeedbackVerdict,
    feedback_source,
)
from twochi_domain.ids import PetId, UserId


@dataclass(frozen=True, slots=True)
class HistoryMessage(ChatMessage):
    """A message of the history, with the mark its speaker gave it if it is a pet's
    answer. Only their own: no one else's mark is ever readable."""

    feedback: Feedback | None = None


class MessageNotFoundError(TwochiError):
    """The message is unknown, or not the caller's to read: they cannot tell which."""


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


class HistoryTransaction(Protocol):
    """What these use cases read in one open transaction."""

    @property
    def pets(self) -> PetRepository: ...

    @property
    def history(self) -> MessageHistoryRepository: ...

    @property
    def feedback(self) -> FeedbackRepository: ...


class HistoryDatabase(Protocol):
    """A unit of work with RLS for the actor, as `ports.Database`, for these cases."""

    def transaction(
        self, actor: UserActor
    ) -> AbstractAsyncContextManager[HistoryTransaction]:
        """Open a transaction that applies RLS with the actor's role and claims."""
        ...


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
    db: HistoryDatabase,
    clock: Clock,
) -> MessagesPage:
    """A page of the caretaker's messages with the pet across all their conversations,
    ending before the message `before` or at the newest. A message pending past its
    timeout shows as failed. Forgotten messages stay: they are the speaker's."""
    user = actor.user_id
    async with db.transaction(actor) as tx:
        await _caretaker_chat(tx, pet_id, user)
        # One more than a page, to know whether there is an earlier one.
        found = await tx.history.page(
            pet_id, user, ChatMode.NORMAL, before=before, limit=HISTORY_PAGE_SIZE + 1
        )
    now = clock.now()
    page = tuple(
        _as_seen(message, now) for message in reversed(found[:HISTORY_PAGE_SIZE])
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
    db: HistoryDatabase,
    clock: Clock,
) -> MessageExchange:
    """The message the caretaker sent to the pet with this key, and the pet's answer if
    it has one; MessageNotFoundError for any other key, anyone else's included."""
    user = actor.user_id
    async with db.transaction(actor) as tx:
        await _caretaker_chat(tx, pet_id, user)
        found = await tx.history.exchange(pet_id, user, client_message_id)
    if not found:
        raise MessageNotFoundError
    reply = found[1] if len(found) > 1 else None
    return MessageExchange(message=_as_seen(found[0], clock.now()), reply=reply)


async def give_feedback(
    cmd: GiveFeedback, *, db: HistoryDatabase, clock: Clock
) -> Feedback:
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


async def _caretaker_chat(tx: HistoryTransaction, pet_id: PetId, user: UserId) -> None:
    people = await tx.pets.people(pet_id)
    # The mirror (TWO-70) is not open yet: only the caretaker talks.
    if people is None or chat_mode(people, user) is not ChatMode.NORMAL:
        raise PetNotFoundError


def _as_seen(message: HistoryMessage, now: datetime) -> HistoryMessage:
    if message.status is MessageStatus.PENDING and claim_stale(message.created_at, now):
        return replace(message, status=MessageStatus.FAILED)
    return message
