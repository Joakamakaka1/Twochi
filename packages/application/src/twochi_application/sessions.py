"""What the worker does after each answered turn (`TurnRecorded`): it screens in shadow
what the person said, and it keeps the conversation's rolling summary (GLOSSARY.md,
«Resumen de sesión»): once more than twelve answered messages are left out of it, the
six oldest are folded into it. Repeating the job screens and folds nothing twice."""

import logging

from twochi_application.actors import SystemActor
from twochi_application.jobs import TurnRecorded
from twochi_application.ports import (
    Database,
    InputScreen,
    InputScreenError,
    SessionSummarizer,
    SessionSummarizerError,
    SummaryRequest,
)
from twochi_domain.chat import UNSUMMARIZED_LIMIT, fold_size, usable_summary

_log = logging.getLogger(__name__)

# The messages of the person that one job screens, the newest first: the turn that
# just ended always among them, and a job never costs more than this many calls.
SCREENED_PER_JOB = 5


async def record_turn(
    job: TurnRecorded,
    *,
    db: Database,
    summarizer: SessionSummarizer,
    screen: InputScreen | None = None,
) -> bool:
    """Screen in shadow the messages of the person that nobody screened, then fold the
    oldest messages of the conversation into its summary if enough wait for it; whether
    it folded.

    The screen and the summarizer answer with no transaction open. Two workers may fold
    the same messages at once: the second one's store finds the summary moved on and
    changes nothing. A summary the code cannot use is never stored, and neither is one
    of a conversation where something was forgotten meanwhile: it could carry it.

    Without a `screen` nothing is screened. A screening that fails never stops the job:
    it is noted, without the text, and the message waits for the next job.
    """
    actor = SystemActor("record_turn")
    if screen is not None:
        await _screen_messages(job, db=db, screen=screen)
    async with db.transaction(actor) as tx:
        # One past the limit tells whether more than that wait.
        state = await tx.sessions.unsummarized(
            job.conversation_id, limit=UNSUMMARIZED_LIMIT + 1
        )
    if state is None:
        return False
    folding = state.messages[: fold_size(len(state.messages))]
    if not folding:
        return False
    reply = await summarizer.summarize(
        SummaryRequest(state.summary, tuple(message.line for message in folding))
    )
    if not usable_summary(reply.summary):
        raise SessionSummarizerError("unusable summary")
    # Only the figures: what was said never goes to a log.
    _log.info(
        "session summary folded: model=%s input_tokens=%d output_tokens=%d cost_usd=%s",
        reply.model,
        reply.usage.input_tokens,
        reply.usage.output_tokens,
        reply.usage.cost_usd,
    )
    async with db.transaction(actor) as tx:
        return await tx.sessions.fold(
            job.conversation_id,
            summary=reply.summary.strip(),
            through_message_id=folding[-1].id,
            after_message_id=state.through_message_id,
            last_forgotten_at=state.last_forgotten_at,
        )


async def _screen_messages(
    job: TurnRecorded, *, db: Database, screen: InputScreen
) -> None:
    """Keep the scores of the messages of the person that hold none. It only measures:
    a failure is noted with the id of the message and the name of the error, never
    what was said."""
    actor = SystemActor("record_turn")
    async with db.transaction(actor) as tx:
        messages = await tx.screenings.unscreened(
            job.conversation_id, limit=SCREENED_PER_JOB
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
