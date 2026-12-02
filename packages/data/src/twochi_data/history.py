"""The whole history of a person with a pet: hand-written SQL that returns application
types. RLS keeps each person to their own conversations and marks (migrations
20261128000300 and 20261201150100); the filters here only narrow the rows to ask for."""

from twochi_application.ports import HistoryMessage, MessageRole, MessageStatus
from twochi_data.chat import stored_buttons
from twochi_data.sql import (
    Connection,
    Row,
    int_at,
    moment_at,
    optional_text_at,
    text_at,
)
from twochi_domain.chat import ChatMode
from twochi_domain.feedback import Feedback, FeedbackVerdict
from twochi_domain.ids import PetId, UserId
from twochi_domain.proposals import OfferedAction
from twochi_domain.turn import Animation, Emotion

_COLUMNS = """
m.id, m.role, m.content, m.status, m.emotion, m.animation, m.created_at,
m.proposed_actions::text as proposed_actions, f.verdict, f.note
"""

# The mark is the person's own twice over: RLS and the join on their id.
_PAGE = f"""
select {_COLUMNS}
from app.messages m
join app.conversations c on c.id = m.conversation_id
left join app.feedback f on f.message_id = m.id and f.user_id = m.user_id
where c.pet_id = $1 and c.user_id = $2 and c.mode = $3
  and ($4::bigint is null or m.id < $4)
order by m.id desc
limit $5
"""  # noqa: S608 - the columns are a constant

# The message and, if it has one, its answer, which points back to it.
_EXCHANGE = f"""
with asked as (
  select m.id
  from app.messages m
  join app.conversations c on c.id = m.conversation_id
  where c.pet_id = $1 and m.user_id = $2 and m.client_message_id = $3
)
select {_COLUMNS}
from app.messages m
left join app.feedback f on f.message_id = m.id and f.user_id = m.user_id
where m.id in (select id from asked) or m.reply_to in (select id from asked)
order by m.id
"""  # noqa: S608 - the columns are a constant


class PostgresMessageHistoryRepository:
    """The transaction's actor's own messages, across their conversations."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def page(
        self,
        pet_id: PetId,
        user: UserId,
        mode: ChatMode,
        *,
        before: int | None,
        limit: int,
    ) -> tuple[HistoryMessage, ...]:
        """At most `limit` messages of the person's conversations with the pet in this
        mode, the newest first: all of them, or those before the message `before`."""
        rows = await self._connection.fetch(
            _PAGE, pet_id, user, mode.value, before, limit
        )
        return tuple(_to_message(row) for row in rows)

    async def exchange(
        self, pet_id: PetId, user: UserId, client_message_id: str
    ) -> tuple[HistoryMessage, ...]:
        """The message the person sent to the pet with this key and the pet's answer to
        it, if it has one, oldest first; empty if there is no such message."""
        rows = await self._connection.fetch(_EXCHANGE, pet_id, user, client_message_id)
        return tuple(_to_message(row) for row in rows)


def _to_message(row: Row) -> HistoryMessage:
    status = optional_text_at(row, "status")
    emotion = optional_text_at(row, "emotion")
    animation = optional_text_at(row, "animation")
    verdict = optional_text_at(row, "verdict")
    return HistoryMessage(
        id=int_at(row, "id"),
        role=MessageRole(text_at(row, "role")),
        text=text_at(row, "content"),
        status=None if status is None else MessageStatus(status),
        emotion=None if emotion is None else Emotion(emotion),
        animation=None if animation is None else Animation(animation),
        created_at=moment_at(row, "created_at"),
        feedback=None
        if verdict is None
        else Feedback(FeedbackVerdict(verdict), optional_text_at(row, "note")),
        offered=tuple(
            OfferedAction(button)
            for button in stored_buttons(text_at(row, "proposed_actions"))
        ),
    )
