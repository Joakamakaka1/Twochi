"""What the worker does with one message of its queue: read the job it carries and run
its use case. The same function serves the local poller and, with TWO-78, the cloud's
own trigger."""

import logging

from twochi_application.jobs import ExtractMemories, TurnRecorded
from twochi_application.memories import extract_memories
from twochi_application.ports import (
    Clock,
    Database,
    Embedder,
    InputScreen,
    MemoryExtractor,
    SessionSummarizer,
)
from twochi_application.sessions import record_turn
from twochi_messaging.jobs import UnknownJobError, decode_job

_log = logging.getLogger(__name__)


async def handle_body(
    body: str,
    *,
    db: Database,
    summarizer: SessionSummarizer,
    extractor: MemoryExtractor,
    embedder: Embedder,
    clock: Clock,
    screen: InputScreen | None = None,
) -> None:
    """Run the job the body carries. A body that is no job is dropped, with a warning
    that never repeats it: no retry makes it one, and failing would loop it forever. A
    job that fails raises, and the queue shows it again. Without a `screen`, the
    messages of the person are not screened."""
    try:
        job = decode_job(body)
    except UnknownJobError:
        _log.warning("message dropped: it is not a job this worker knows")
        return
    match job:
        case TurnRecorded():
            await record_turn(job, db=db, summarizer=summarizer, screen=screen)
        case ExtractMemories():
            await extract_memories(
                job, db=db, extractor=extractor, embedder=embedder, clock=clock
            )
