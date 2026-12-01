"""The jobs as the queue carries them: a JSON body with the kind of job and its ids."""

import json
from uuid import UUID

import pytest
from twochi_application.jobs import TurnRecorded
from twochi_messaging.jobs import UnknownJobError, decode_job, encode_job

from twochi_domain.ids import ConversationId

CONVERSATION = ConversationId(UUID("00000000-0000-4000-8000-0000000000c1"))


def test_a_turn_recorded_travels_as_json_with_its_kind() -> None:
    body = encode_job(TurnRecorded(CONVERSATION))

    assert json.loads(body) == {
        "type": "turn_recorded",
        "conversation_id": "00000000-0000-4000-8000-0000000000c1",
    }


def test_a_job_decodes_to_what_was_encoded() -> None:
    job = TurnRecorded(CONVERSATION)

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
    ],
)
def test_a_body_that_is_no_job_is_refused(body: str) -> None:
    with pytest.raises(UnknownJobError):
        decode_job(body)
