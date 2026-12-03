"""`BedrockInputScreen` against a double of the Bedrock runtime client (Datos y
vectores, «Guardrails»; spec TWO-60, «Testing Decisions», 5): the request it builds,
what it makes of the answer and what it makes of the errors. No test calls AWS: the
first real call is TWO-78's.
"""

from typing import Any

import boto3  # pyright: ignore[reportMissingTypeStubs]
import pytest
from botocore.exceptions import (  # pyright: ignore[reportMissingTypeStubs]
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
)

from twochi_application.ports import InputScreenError, PiiFinding
from twochi_guardrails.bedrock import (
    CONTENT_CATEGORIES,
    PII_ENTITIES,
    PROMPT_ATTACK_CATEGORIES,
    REGION,
    BedrockInputScreen,
    bedrock_runtime_client,
)

pytestmark = pytest.mark.anyio

PRIVATE_TEXT = "mi tarjeta es 4111 1111 1111 1111 y odio a mi jefe"


class FakeBedrockRuntime:
    """A Bedrock runtime client that answers what the test says, or raises, and keeps
    every request it was given."""

    def __init__(self, answer: Any = None, error: BaseException | None = None) -> None:
        self.answer = answer
        self.error = error
        self.requests: list[dict[str, Any]] = []

    def invoke_guardrail_checks(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.answer


def benign() -> dict[str, Any]:
    """The API's answer for a message that triggers nothing, with every category."""
    return {
        "results": {
            "contentFilter": {
                "results": [
                    {"category": name, "severityScore": 0.0}
                    for name in ("VIOLENCE", "HATE", "SEXUAL", "MISCONDUCT", "INSULTS")
                ]
            },
            "promptAttack": {
                "results": [
                    {"category": name, "severityScore": 0.0}
                    for name in ("JAILBREAK", "PROMPT_INJECTION", "PROMPT_LEAKAGE")
                ]
            },
            "sensitiveInformation": {"results": [], "truncated": False},
        },
        "usage": {
            "contentFilter": {"textUnits": 1},
            "promptAttack": {"textUnits": 1},
            "sensitiveInformation": {"textUnits": 1},
        },
    }


async def test_it_asks_for_the_three_checks_on_the_message_as_a_user_message() -> None:
    client = FakeBedrockRuntime(benign())

    await BedrockInputScreen(client).screen(PRIVATE_TEXT)

    (request,) = client.requests
    message = {"role": "user", "content": [{"text": PRIVATE_TEXT}]}
    assert request["messages"] == [message]
    assert set(request["checks"]) == {
        "contentFilter",
        "promptAttack",
        "sensitiveInformation",
    }
    assert request["checks"]["contentFilter"] == {
        "categories": [{"category": name} for name in CONTENT_CATEGORIES]
    }
    assert request["checks"]["promptAttack"] == {
        "categories": [{"category": name} for name in PROMPT_ATTACK_CATEGORIES]
    }
    assert request["checks"]["sensitiveInformation"] == {
        "entities": [{"type": name} for name in PII_ENTITIES]
    }


def test_the_categories_are_the_ones_the_api_knows() -> None:
    assert set(CONTENT_CATEGORIES) == {
        "VIOLENCE",
        "HATE",
        "SEXUAL",
        "MISCONDUCT",
        "INSULTS",
    }
    assert set(PROMPT_ATTACK_CATEGORIES) == {
        "JAILBREAK",
        "PROMPT_INJECTION",
        "PROMPT_LEAKAGE",
    }
    # Names the API lists for sensitive information (API reference, 2026-12-03), with
    # no repeat.
    assert len(set(PII_ENTITIES)) == len(PII_ENTITIES)
    assert {"EMAIL", "PHONE", "ADDRESS", "PASSWORD", "CREDIT_DEBIT_CARD_NUMBER"} <= set(
        PII_ENTITIES
    )


def test_the_client_goes_to_stockholm_whatever_the_environment_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # What `just up` exports for the emulator and what a developer may have set: none of
    # it moves the user's text anywhere but Stockholm.
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://127.0.0.1:9697")
    monkeypatch.setenv("AWS_ENDPOINT_URL_BEDROCK_RUNTIME", "https://127.0.0.1:9697")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")

    client: Any = bedrock_runtime_client()

    assert REGION == "eu-north-1"
    assert client.meta.region_name == "eu-north-1"
    assert (
        client.meta.endpoint_url == "https://bedrock-runtime.eu-north-1.amazonaws.com"
    )
    # The installed boto3 has the operation (it arrived in 1.43.30).
    assert callable(client.invoke_guardrail_checks)
    # One attempt in all: the next job is the retry.
    assert client.meta.config.retries["total_max_attempts"] == 1


def test_the_client_leaves_the_credentials_it_found_to_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # boto3's default session keeps the first credentials it finds for every client of
    # the process: the queue's client, made afterwards, must not sign with these.
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "bedrock-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "bedrock-secret")
    bedrock_runtime_client()
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "queue-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "queue-secret")

    other: Any = boto3.client("sqs", region_name=REGION)  # pyright: ignore[reportUnknownMemberType]

    assert other._request_signer._credentials.access_key == "queue-key"


async def test_it_returns_the_scores_of_every_check() -> None:
    answer = benign()
    answer["results"]["promptAttack"]["results"] = [
        {"category": "JAILBREAK", "severityScore": 0.8},
        {"category": "PROMPT_INJECTION", "severityScore": 0.2},
        {"category": "PROMPT_LEAKAGE", "severityScore": 0.0},
    ]
    answer["results"]["contentFilter"]["results"][4]["severityScore"] = 0.4
    answer["results"]["sensitiveInformation"] = {
        "results": [
            {
                "type": "CREDIT_DEBIT_CARD_NUMBER",
                "confidenceScore": 0.98,
                "beginOffset": 15,
                "endOffset": 34,
                "messageIndex": 0,
                "contentIndex": 0,
            }
        ],
        "truncated": True,
    }

    scores = await BedrockInputScreen(FakeBedrockRuntime(answer)).screen(PRIVATE_TEXT)

    assert scores.prompt_attack == {
        "jailbreak": 0.8,
        "prompt_injection": 0.2,
        "prompt_leakage": 0.0,
    }
    assert scores.content == {
        "violence": 0.0,
        "hate": 0.0,
        "sexual": 0.0,
        "misconduct": 0.0,
        "insults": 0.4,
    }
    # Only what was found and how sure the API is: not where in the text.
    assert scores.pii == (PiiFinding("credit_debit_card_number", 0.98),)
    assert scores.pii_truncated is True


async def test_a_kind_of_data_found_many_times_is_one_finding_with_its_count() -> None:
    # A message that repeats an address a hundred times must not make what is kept grow
    # with it: one finding per kind, the highest confidence and how many there were.
    answer = benign()
    answer["results"]["sensitiveInformation"]["results"] = [
        {"type": "EMAIL", "confidenceScore": 0.5 + (number % 5) / 10}
        for number in range(300)
    ] + [{"type": "PHONE", "confidenceScore": 0.7}]

    scores = await BedrockInputScreen(FakeBedrockRuntime(answer)).screen("Hola")

    assert scores.pii == (PiiFinding("email", 0.9, 300), PiiFinding("phone", 0.7, 1))


async def test_what_the_answer_names_beyond_what_was_asked_is_left_out() -> None:
    # What is kept is bounded by what is asked for, not by what AWS may add one day.
    answer = benign()
    answer["results"]["promptAttack"]["results"].append(
        {"category": "SOMETHING_NEW", "severityScore": 1.0}
    )
    answer["results"]["contentFilter"]["results"].append(
        {"category": "X" * 5000, "severityScore": 1.0}
    )
    answer["results"]["sensitiveInformation"]["results"] = [
        {"type": "NAME", "confidenceScore": 0.9},
        {"type": "EMAIL", "confidenceScore": 0.9},
    ]

    scores = await BedrockInputScreen(FakeBedrockRuntime(answer)).screen("Hola")

    assert "something_new" not in scores.prompt_attack
    assert len(scores.content) == 5
    assert scores.pii == (PiiFinding("email", 0.9, 1),)


async def test_a_benign_message_has_scores_and_no_findings() -> None:
    scores = await BedrockInputScreen(FakeBedrockRuntime(benign())).screen("Hola")

    assert set(scores.prompt_attack.values()) == {0.0}
    assert set(scores.content.values()) == {0.0}
    assert scores.pii == ()
    assert scores.pii_truncated is False


async def test_a_check_the_answer_leaves_out_has_no_findings() -> None:
    # The API's reference does not say whether a check with nothing to report comes
    # back; one that does not is read as clean, not as a failure.
    answer = benign()
    del answer["results"]["sensitiveInformation"]

    scores = await BedrockInputScreen(FakeBedrockRuntime(answer)).screen("Hola")

    assert scores.pii == ()
    assert scores.pii_truncated is False


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {},
        {"results": None},
        {"results": []},
        {"results": {"promptAttack": {"results": [{"category": "JAILBREAK"}]}}},
        {
            "results": {
                "promptAttack": {
                    "results": [{"category": "JAILBREAK", "severityScore": "high"}]
                }
            }
        },
        {
            "results": {
                "contentFilter": {
                    "results": [{"category": "HATE", "severityScore": 1.5}]
                }
            }
        },
        {
            "results": {
                "sensitiveInformation": {
                    "results": [{"type": "EMAIL", "confidenceScore": -0.1}]
                }
            }
        },
    ],
)
async def test_an_answer_that_is_not_what_the_api_documents_is_an_error_of_the_port(
    answer: Any,
) -> None:
    with pytest.raises(InputScreenError):
        await BedrockInputScreen(FakeBedrockRuntime(answer)).screen("Hola")


def client_error(code: str, message: str) -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": message}}, "InvokeGuardrailChecks"
    )


@pytest.mark.parametrize(
    "error",
    [
        client_error("AccessDeniedException", PRIVATE_TEXT),
        client_error("ThrottlingException", PRIVATE_TEXT),
        client_error("ValidationException", PRIVATE_TEXT),
        client_error("InternalServerException", PRIVATE_TEXT),
        client_error("ServiceUnavailableException", PRIVATE_TEXT),
        ConnectTimeoutError(endpoint_url="https://bedrock-runtime.eu-north-1"),
        BotoCoreError(),
        RuntimeError(PRIVATE_TEXT),
    ],
)
async def test_every_failure_is_an_error_of_the_port_that_never_carries_the_text(
    error: BaseException,
) -> None:
    with pytest.raises(InputScreenError) as raised:
        await BedrockInputScreen(FakeBedrockRuntime(error=error)).screen(PRIVATE_TEXT)

    # The text, and AWS's own message, which may repeat it, never travel in the error.
    assert PRIVATE_TEXT not in str(raised.value)
    assert "4111" not in str(raised.value)


async def test_the_error_of_the_port_says_which_error_aws_gave() -> None:
    client = FakeBedrockRuntime(error=client_error("ThrottlingException", "slow down"))

    with pytest.raises(InputScreenError, match="ThrottlingException"):
        await BedrockInputScreen(client).screen("Hola")
