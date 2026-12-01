"""The jobs as a queue carries them: a JSON body with the kind of job and its ids."""

import json
from typing import cast
from uuid import UUID

from twochi_application.jobs import Job, TurnRecorded
from twochi_domain.errors import TwochiError
from twochi_domain.ids import ConversationId

_TURN_RECORDED = "turn_recorded"


class UnknownJobError(TwochiError):
    """A message body that is not a job this version knows. No retry makes it one."""


def encode_job(job: Job) -> str:
    """The body that carries the job."""
    return json.dumps(
        {"type": _TURN_RECORDED, "conversation_id": str(job.conversation_id)}
    )


def decode_job(body: str) -> Job:
    """The job a body carries; fields a newer producer added are ignored."""
    try:
        found: object = json.loads(body)
    except ValueError as error:
        raise UnknownJobError from error
    if not isinstance(found, dict):
        raise UnknownJobError
    fields = cast(dict[str, object], found)
    if fields.get("type") != _TURN_RECORDED:
        raise UnknownJobError
    conversation = fields.get("conversation_id")
    if not isinstance(conversation, str):
        raise UnknownJobError
    try:
        return TurnRecorded(ConversationId(UUID(conversation)))
    except ValueError as error:
        raise UnknownJobError from error
