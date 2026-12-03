"""The `InputScreen` port on Amazon Bedrock Guardrails' `InvokeGuardrailChecks`, in
Stockholm (spec TWO-60, «Guardrails y mensajería»; ADR 0033).

The call is detect-only and resourceless: no guardrail to create, and it returns a
score per check, never a decision. The text of a person leaves for a third party, so the
region is fixed here and no environment moves it: not `AWS_REGION`, and not the
`AWS_ENDPOINT_URL` that `just up` exports for the emulator.

boto3 ships no type hints, so strict pyright cannot see through it: this is the only
module of the package that touches its API, and the rest sees `BedrockRuntimeClient`.
"""

import asyncio
from collections.abc import Mapping
from typing import Any, Protocol, cast

from boto3.session import Session  # pyright: ignore[reportMissingTypeStubs]
from botocore.config import Config  # pyright: ignore[reportMissingTypeStubs]
from botocore.exceptions import ClientError  # pyright: ignore[reportMissingTypeStubs]

from twochi_application.ports import InputScreenError, PiiFinding, ScreeningScores

# Stockholm: where the data of the couple lives (AWS, «Datos y vectores»), and one of
# the seven regions that offer the API (AWS User Guide, «InvokeGuardrailChecks»,
# 2026-12-03).
REGION = "eu-north-1"

# Every category the API knows for content and for prompt attacks.
CONTENT_CATEGORIES = ("VIOLENCE", "HATE", "SEXUAL", "MISCONDUCT", "INSULTS")
PROMPT_ATTACK_CATEGORIES = ("JAILBREAK", "PROMPT_INJECTION", "PROMPT_LEAKAGE")
# Every kind of personal data the API knows except the two that a chat about a partner
# is full of: names and ages would fire in nearly every message and say nothing.
PII_ENTITIES = (
    "ADDRESS",
    "AWS_ACCESS_KEY",
    "AWS_SECRET_KEY",
    "CA_HEALTH_NUMBER",
    "CA_SOCIAL_INSURANCE_NUMBER",
    "CREDIT_DEBIT_CARD_CVV",
    "CREDIT_DEBIT_CARD_EXPIRY",
    "CREDIT_DEBIT_CARD_NUMBER",
    "DRIVER_ID",
    "EMAIL",
    "INTERNATIONAL_BANK_ACCOUNT_NUMBER",
    "IP_ADDRESS",
    "LICENSE_PLATE",
    "MAC_ADDRESS",
    "PASSWORD",
    "PHONE",
    "PIN",
    "SWIFT_CODE",
    "UK_NATIONAL_HEALTH_SERVICE_NUMBER",
    "UK_NATIONAL_INSURANCE_NUMBER",
    "UK_UNIQUE_TAXPAYER_REFERENCE_NUMBER",
    "URL",
    "USERNAME",
    "US_BANK_ACCOUNT_NUMBER",
    "US_BANK_ROUTING_NUMBER",
    "US_INDIVIDUAL_TAX_IDENTIFICATION_NUMBER",
    "US_PASSPORT_NUMBER",
    "US_SOCIAL_SECURITY_NUMBER",
    "VEHICLE_IDENTIFICATION_NUMBER",
)

_CHECKS: dict[str, Any] = {
    "contentFilter": {"categories": [{"category": c} for c in CONTENT_CATEGORIES]},
    "promptAttack": {"categories": [{"category": c} for c in PROMPT_ATTACK_CATEGORIES]},
    "sensitiveInformation": {"entities": [{"type": e} for e in PII_ENTITIES]},
}


class BedrockRuntimeClient(Protocol):
    """The one call of the Bedrock runtime this adapter makes; the arguments and the
    answer are the SDK's own."""

    def invoke_guardrail_checks(self, **kwargs: Any) -> Any: ...


def bedrock_runtime_client() -> BedrockRuntimeClient:
    """A Bedrock runtime client for Stockholm that gives up fast and never retries by
    itself: screening is measured, not awaited, and the next job tries again. Endpoints
    set in the environment are ignored on purpose. It has a session of its own: boto3's
    default one keeps the first credentials it finds for every client of the process, so
    a client made here must not take them from, or leave them to, the queue's."""
    session: Any = Session()
    config = Config(
        connect_timeout=2,
        read_timeout=8,
        # One attempt in all: `max_attempts` would count the retries, not the attempts.
        retries={"total_max_attempts": 1},
        ignore_configured_endpoint_urls=True,
    )
    client: BedrockRuntimeClient = session.client(
        "bedrock-runtime", region_name=REGION, config=config
    )
    return client


class BedrockInputScreen:
    """The `InputScreen` port on `InvokeGuardrailChecks`. boto3 is blocking, so the
    call runs in a thread."""

    def __init__(self, client: BedrockRuntimeClient) -> None:
        self._client = client

    async def screen(self, text: str) -> ScreeningScores:
        """The scores of the message as a user message, with all three checks;
        InputScreenError if none came. The error names AWS's own error, never the text
        or AWS's message, which may repeat it."""
        try:
            answer = await asyncio.to_thread(
                self._client.invoke_guardrail_checks,
                messages=[{"role": "user", "content": [{"text": text}]}],
                checks=_CHECKS,
            )
        except ClientError as error:
            code = _error_code(error)
            raise InputScreenError(f"Bedrock answered {code}") from None
        except Exception as error:
            raise InputScreenError(
                f"Bedrock call failed: {type(error).__name__}"
            ) from None
        return _scores(answer)


def _error_code(error: ClientError) -> str:
    response: Any = error.response
    code: object = response.get("Error", {}).get("Code")
    return code if isinstance(code, str) and code.isalnum() else "an error"


def _scores(answer: object) -> ScreeningScores:
    """The answer as the port's scores; InputScreenError if it is not what the API
    documents. A check the answer leaves out is read as having found nothing."""
    results = _mapping(_mapping(answer).get("results"))
    return ScreeningScores(
        prompt_attack=_severities(
            results.get("promptAttack"), PROMPT_ATTACK_CATEGORIES
        ),
        content=_severities(results.get("contentFilter"), CONTENT_CATEGORIES),
        pii=_findings(results.get("sensitiveInformation")),
        pii_truncated=_truncated(results.get("sensitiveInformation")),
    )


def _mapping(value: object) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise InputScreenError("Bedrock answered something unexpected")
    return value  # pyright: ignore[reportUnknownVariableType]


def _score(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InputScreenError("Bedrock answered a score that is not a number")
    if not 0.0 <= value <= 1.0:
        raise InputScreenError("Bedrock answered a score out of its range")
    return float(value)


def _name(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise InputScreenError("Bedrock answered a result with no name")
    return value.lower()


def _entries(check: object) -> list[Mapping[str, Any]]:
    if check is None:
        return []
    listed = _mapping(check).get("results")
    if not isinstance(listed, list):
        raise InputScreenError("Bedrock answered results that are not a list")
    return [_mapping(entry) for entry in cast("list[object]", listed)]


def _severities(check: object, asked: tuple[str, ...]) -> dict[str, float]:
    """The scores of the categories that were asked for: what the answer names beyond
    them is left out, so what is kept is bounded by the request."""
    wanted = {name.lower() for name in asked}
    scores = {
        _name(entry.get("category")): _score(entry.get("severityScore"))
        for entry in _entries(check)
    }
    return {name: score for name, score in scores.items() if name in wanted}


def _findings(check: object) -> tuple[PiiFinding, ...]:
    """One finding per kind of data asked for, whatever the number of times it appears:
    what is kept stays small however much the message repeats."""
    wanted = {name.lower() for name in PII_ENTITIES}
    highest: dict[str, float] = {}
    counts: dict[str, int] = {}
    for entry in _entries(check):
        kind = _name(entry.get("type"))
        confidence = _score(entry.get("confidenceScore"))
        if kind not in wanted:
            continue
        highest[kind] = max(confidence, highest.get(kind, 0.0))
        counts[kind] = counts.get(kind, 0) + 1
    return tuple(PiiFinding(kind, highest[kind], counts[kind]) for kind in highest)


def _truncated(check: object) -> bool:
    return check is not None and _mapping(check).get("truncated") is True
