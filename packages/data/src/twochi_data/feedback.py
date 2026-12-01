"""The marks on a pet's answers, «eso no lo diría» and «me encanta»: hand-written SQL.
RLS keeps each person to their own, and to the answers of their own conversations
(migration 20261201150100)."""

from datetime import datetime

from twochi_data.sql import Connection, text_at
from twochi_domain.chat import ChatMode
from twochi_domain.feedback import Feedback, FeedbackSource
from twochi_domain.ids import UserId

# Only a pet's answer of the person's own: RLS says the same, and this leans not on it.
_MODE_OF = """
select c.mode
from app.messages m
join app.conversations c on c.id = m.conversation_id
where m.id = $1 and m.user_id = $2 and m.role = 'pet'
"""

# One mark per answer and person: marking again replaces the verdict and the note, and
# keeps the source, which the answer's conversation fixed.
_GIVE = """
insert into app.feedback
  (couple_id, message_id, user_id, verdict, source, note, created_at, updated_at)
select m.couple_id, m.id, $2, $3, $4, $5, $6, $6
from app.messages m
where m.id = $1 and m.user_id = $2 and m.role = 'pet'
on conflict (message_id, user_id) do update
  set verdict = excluded.verdict, note = excluded.note, updated_at = excluded.updated_at
returning message_id
"""


class PostgresFeedbackRepository:
    """The transaction's actor's own marks."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def mode_of(self, message_id: int, user: UserId) -> ChatMode | None:
        """The mode of the conversation of a pet's answer of the person's; None for any
        other message, which is hidden from them or not an answer."""
        rows = await self._connection.fetch(_MODE_OF, message_id, user)
        return ChatMode(text_at(rows[0], "mode")) if rows else None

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
        rows = await self._connection.fetch(
            _GIVE,
            message_id,
            user,
            feedback.verdict.value,
            source.value,
            feedback.note,
            at,
        )
        return bool(rows)
