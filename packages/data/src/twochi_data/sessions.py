"""The conversations' rolling summaries, for the worker's jobs: hand-written SQL that
returns application types. The worker's role (migration 20261201170200) reads
conversations and the messages that were not forgotten, and writes only the summary.
"""

from datetime import datetime

from twochi_application.ports import (
    HistoryLine,
    MessageRole,
    SessionMessage,
    SessionState,
)
from twochi_data.sql import (
    Connection,
    int_at,
    optional_int_at,
    optional_moment_at,
    optional_text_at,
    text_at,
)
from twochi_domain.ids import ConversationId

_STATE = """
select c.summary, c.summary_through_message_id, c.last_forgotten_at
from app.conversations c
where c.id = $1
"""

# What the voice said and the speaker heard it say: a message of the person that the
# voice answered, and an answer with a model behind it. A fixed phrase has none, and
# neither has the message it answered, which is failed. It does not look at the message
# an answer replies to, since the worker's role never sees a forgotten one.
_UNSUMMARIZED = """
select m.id, m.role, m.content
from app.messages m
where m.conversation_id = $1
  and m.id > coalesce($2::bigint, 0)
  and ((m.role = 'user' and m.status = 'done')
       or (m.role = 'pet' and m.model is not null))
  and m.forgotten_at is null
order by m.id
limit $3
"""

# The summary moves only from where the caller read it: another worker's fold, which
# came first, leaves nothing to change. Neither does it if something of the conversation
# was forgotten since: the messages read may include it, and the trigger of the
# forgetting has dropped the summary the fold was building on.
_FOLD = """
update app.conversations
set summary = $2, summary_through_message_id = $3
where id = $1
  and summary_through_message_id is not distinct from $4::bigint
  and last_forgotten_at is not distinct from $5::timestamptz
"""


class PostgresSessionRepository:
    """The conversations' summaries, as the worker's role may reach them."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def unsummarized(
        self, conversation_id: ConversationId, *, limit: int
    ) -> SessionState | None:
        """The conversation's summary and its first `limit` answered messages after it
        that were not forgotten; None if it does not exist."""
        found = await self._connection.fetch(_STATE, conversation_id)
        if not found:
            return None
        through = optional_int_at(found[0], "summary_through_message_id")
        rows = await self._connection.fetch(
            _UNSUMMARIZED, conversation_id, through, limit
        )
        return SessionState(
            summary=optional_text_at(found[0], "summary"),
            through_message_id=through,
            last_forgotten_at=optional_moment_at(found[0], "last_forgotten_at"),
            messages=tuple(
                SessionMessage(
                    id=int_at(row, "id"),
                    line=HistoryLine(
                        MessageRole(text_at(row, "role")), text_at(row, "content")
                    ),
                )
                for row in rows
            ),
        )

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
        covered up to `after_message_id`; False, and nothing stored, if not."""
        status = await self._connection.execute(
            _FOLD,
            conversation_id,
            summary,
            through_message_id,
            after_message_id,
            last_forgotten_at,
        )
        return status != "UPDATE 0"
