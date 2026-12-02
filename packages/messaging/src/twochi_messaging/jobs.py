"""The jobs as a queue carries them: a JSON body with the kind of job and its ids."""

import json
from typing import cast
from uuid import UUID

from twochi_application.jobs import ExtractMemories, Job, TurnRecorded
from twochi_domain.errors import TwochiError
from twochi_domain.ids import ConversationId

_TURN_RECORDED = "turn_recorded"
_EXTRACT_MEMORIES = "extract_memories"


class UnknownJobError(TwochiError):
    """A message body that is not a job this version knows. No retry makes it one."""


def encode_job(job: Job) -> str:
    """The body that carries the job."""
    match job:
        case TurnRecorded():
            kind = _TURN_RECORDED
        case ExtractMemories():
            kind = _EXTRACT_MEMORIES
    return json.dumps({"type": kind, "conversation_id": str(job.conversation_id)})


def decode_job(body: str) -> Job:
    """The job a body carries; fields a newer producer added are ignored."""
    try:
        found: object = json.loads(body)
    except ValueError as error:
        raise UnknownJobError from error
    if not isinstance(found, dict):
        raise UnknownJobError
    fields = cast(dict[str, object], found)
    kind = fields.get("type")
    if kind not in {_TURN_RECORDED, _EXTRACT_MEMORIES}:
        raise UnknownJobError
    conversation = fields.get("conversation_id")
    if not isinstance(conversation, str):
        raise UnknownJobError
    try:
        conversation_id = ConversationId(UUID(conversation))
    except ValueError as error:
        raise UnknownJobError from error
    if kind == _EXTRACT_MEMORIES:
        return ExtractMemories(conversation_id)
    return TurnRecorded(conversation_id)
