"""The shadow screening's scores, for the worker's jobs: hand-written SQL that returns
application types. The worker's role (migration 20261203210200) writes the `screening`
of a message of the person once, and reads only the messages that were not forgotten.
"""

import json

from twochi_application.ports import ScreeningScores, UnscreenedMessage
from twochi_data.sql import Connection, int_at, text_at
from twochi_domain.ids import ConversationId

# The newest first: the turn that just ended is always among the ones a job takes. A
# message the person said, answered or not; the role never sees a forgotten one.
_UNSCREENED = """
select m.id, m.content
from app.messages m
where m.conversation_id = $1
  and m.role = 'user'
  and m.screening is null
  and m.forgotten_at is null
order by m.id desc
limit $2
"""

# Once: a message that already holds scores keeps them, whoever comes second.
_STORE = """
update app.messages
set screening = $2::jsonb
where id = $1 and role = 'user' and screening is null
"""


class PostgresScreeningRepository:
    """The scores of the shadow screening, as the worker's role may reach them."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def unscreened(
        self, conversation_id: ConversationId, *, limit: int
    ) -> tuple[UnscreenedMessage, ...]:
        """The newest `limit` messages of the person in the conversation that were not
        forgotten and hold no screening yet, newest first."""
        rows = await self._connection.fetch(_UNSCREENED, conversation_id, limit)
        return tuple(
            UnscreenedMessage(id=int_at(row, "id"), text=text_at(row, "content"))
            for row in rows
        )

    async def store(self, message_id: int, scores: ScreeningScores) -> None:
        """Keep the scores in the message if it still has none; nothing changes if it
        has."""
        await self._connection.execute(
            _STORE, message_id, json.dumps(_scores_json(scores))
        )


def _scores_json(scores: ScreeningScores) -> dict[str, object]:
    """The scores as they are kept: names and numbers, never text."""
    return {
        "prompt_attack": dict(scores.prompt_attack),
        "content": dict(scores.content),
        "pii": [
            {
                "type": finding.type,
                "confidence": finding.confidence,
                "count": finding.count,
            }
            for finding in scores.pii
        ],
        "pii_truncated": scores.pii_truncated,
    }
