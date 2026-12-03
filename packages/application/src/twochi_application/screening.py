"""The shadow screening of what a person says (GLOSSARY.md, «Cribado en sombra»; ADR
0033), a step of the worker's `record_turn`: it keeps the scores of the messages that
hold none. It only measures, and it is never in the way of the turn."""

import logging

from twochi_application.actors import SystemActor
from twochi_application.ports import Database, InputScreen, InputScreenError
from twochi_domain.ids import ConversationId

_log = logging.getLogger(__name__)

# The messages of the person that one job screens, the newest first: the turn that
# just ended always among them, and a job never costs more than this many calls.
SCREENED_PER_JOB = 3


async def screen_messages(
    conversation_id: ConversationId,
    *,
    actor: SystemActor,
    db: Database,
    screen: InputScreen,
) -> None:
    """Keep the scores of the messages of the person in the conversation that hold
    none, as many as `SCREENED_PER_JOB`.

    The screen answers with no transaction open. A screening that fails is noted with
    the id of the message and the error the port names, never what was said, and the
    message waits for the next job. Repeating this screens nothing twice: a message that
    holds scores is not read again.
    """
    async with db.transaction(actor) as tx:
        messages = await tx.screenings.unscreened(
            conversation_id, limit=SCREENED_PER_JOB
        )
    for message in messages:
        try:
            scores = await screen.screen(message.text)
        except InputScreenError as error:
            _log.warning(
                "input screening failed: message=%d error=%s", message.id, error
            )
            continue
        async with db.transaction(actor) as tx:
            await tx.screenings.store(message.id, scores)
