"""The jobs as the queue carries them: a JSON body with the kind of job and its ids."""

import json
from uuid import UUID

import pytest

from twochi_application.jobs import ExtractMemories, Job, TurnRecorded
from twochi_domain.ids import ConversationId
from twochi_messaging.jobs import UnknownJobError, decode_job, encode_job

CONVERSATION = ConversationId(UUID("00000000-0000-4000-8000-0000000000c1"))


def test_a_turn_recorded_travels_as_json_with_its_kind() -> None:
    body = encode_job(TurnRecorded(CONVERSATION))

    assert json.loads(body) == {
        "type": "turn_recorded",
        "conversation_id": "00000000-0000-4000-8000-0000000000c1",
    }


def test_the_extraction_of_memories_travels_as_json_with_its_kind() -> None:
    body = encode_job(ExtractMemories(CONVERSATION))

    assert json.loads(body) == {
        "type": "extract_memories",
        "conversation_id": "00000000-0000-4000-8000-0000000000c1",
    }


@pytest.mark.parametrize(
    "job", [TurnRecorded(CONVERSATION), ExtractMemories(CONVERSATION)]
)
def test_a_job_decodes_to_what_was_encoded(job: Job) -> None:
    assert decode_job(encode_job(job)) == job


def test_a_job_decodes_even_with_fields_a_newer_producer_added() -> None:
    body = json.dumps(
        {"type": "turn_recorded", "conversation_id": str(CONVERSATION), "later": 1}
    )

    assert decode_job(body) == TurnRecorded(CONVERSATION)


@pytest.mark.parametrize(
    "body",
    [
        "",
        "not json",
        "[]",
        "{}",
        '{"type": "mystery"}',
        '{"type": "turn_recorded"}',
        '{"type": "turn_recorded", "conversation_id": "nope"}',
        '{"type": "turn_recorded", "conversation_id": 7}',
        '{"type": "extract_memories"}',
        '{"type": "extract_memories", "conversation_id": "nope"}',
    ],
)
def test_a_body_that_is_no_job_is_refused(body: str) -> None:
    with pytest.raises(UnknownJobError):
        decode_job(body)
