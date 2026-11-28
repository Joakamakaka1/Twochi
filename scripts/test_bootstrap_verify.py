"""`just bootstrap-verify`: the questions it asks the IAM simulator and its verdict.

Nothing here reaches AWS: the CLI is a hand-written double that answers as the
simulator does for twochi-apply today, or as it answered with the old
LeaveDetectionAlone, which denied every action but the GuardDuty reads.
"""

import json
import subprocess
from collections.abc import Callable, Sequence
from typing import Any

import pytest
from bootstrap_verify import CASES, main

type Json = dict[str, Any]

ACCOUNT = "123456789012"
CI_READ_ARN = f"arn:aws:iam::{ACCOUNT}:policy/twochi-ci-read"
DENIED_BY_TODAY = {
    "guardduty:DisableDetector",
    "s3:PutBucketPolicy",
}


def today(action: str, resource: str) -> str:
    if action in DENIED_BY_TODAY or "/bootstrap/" in resource:
        return "explicitDeny"
    return "allowed"


def old_detection_deny(action: str, resource: str) -> str:
    del resource
    return "allowed" if action.startswith("guardduty:Get") else "explicitDeny"


def simulator(
    decide: Callable[[str, str], str], requests: list[Json] | None = None
) -> Callable[[Sequence[str]], Json]:
    def aws(args: Sequence[str]) -> Json:
        if list(args[:2]) == ["sts", "get-caller-identity"]:
            return {"Account": ACCOUNT}
        assert list(args[:2]) == ["iam", "simulate-principal-policy"]
        request = json.loads(args[args.index("--cli-input-json") + 1])
        if requests is not None:
            requests.append(request)
        (action,) = request["ActionNames"]
        (resource,) = request["ResourceArns"]
        decision = decide(action, resource)
        return {
            "EvaluationResults": [
                {
                    "EvalActionName": action,
                    "EvalResourceName": resource,
                    "EvalDecision": decision,
                    "MatchedStatements": [
                        {"SourcePolicyId": "twochi-apply-stack"},
                        # A managed policy may come back as its ARN, account included.
                        {"SourcePolicyId": CI_READ_ARN},
                    ],
                    "MissingContextValues": [],
                }
            ]
        }

    return aws


def test_passes_when_every_answer_is_the_expected_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(aws=simulator(today)) == 0
    out = capsys.readouterr().out
    assert "| `s3:PutObject` |" in out
    assert "FAIL" not in out
    # The table is a PR's evidence: the account id stays out of it.
    assert ACCOUNT not in out


def test_fails_the_old_detection_deny(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(aws=simulator(old_detection_deny)) == 1
    out = capsys.readouterr().out
    assert "| `lambda:UpdateFunctionCode` |" in out
    assert "| allowed | explicitDeny |" in out


def test_fails_when_a_deny_stops_denying(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(aws=simulator(lambda action, resource: "allowed")) == 1
    assert "| explicitDeny | allowed |" in capsys.readouterr().out


def test_asks_about_twochi_apply_with_region_and_condition_keys() -> None:
    requests: list[Json] = []
    main(aws=simulator(today, requests))
    assert len(requests) == len(CASES)
    assert {r["PolicySourceArn"] for r in requests} == {
        f"arn:aws:iam::{ACCOUNT}:role/twochi-apply"
    }
    for request in requests:
        keys = {entry["ContextKeyName"] for entry in request["ContextEntries"]}
        assert "aws:RequestedRegion" in keys
    pass_role = next(r for r in requests if r["ActionNames"] == ["iam:PassRole"])
    assert {
        "ContextKeyName": "iam:PassedToService",
        "ContextKeyValues": ["lambda.amazonaws.com"],
        "ContextKeyType": "string",
    } in pass_role["ContextEntries"]


def test_covers_the_deploy_and_what_must_stay_denied() -> None:
    expected = {(case.action, case.expected) for case in CASES}
    assert ("s3:PutObject", "allowed") in expected
    assert ("lambda:UpdateFunctionCode", "allowed") in expected
    assert ("cloudfront:UpdateDistribution", "allowed") in expected
    assert ("guardduty:DisableDetector", "explicitDeny") in expected


def test_fails_cleanly_when_the_cli_fails(capsys: pytest.CaptureFixture[str]) -> None:
    def expired(args: Sequence[str]) -> Json:
        raise subprocess.CalledProcessError(
            255, ["aws", *args], stderr="Your session has expired."
        )

    assert main(aws=expired) == 1
    assert "session has expired" in capsys.readouterr().err


def test_masks_the_account_in_aws_errors(capsys: pytest.CaptureFixture[str]) -> None:
    def denied(args: Sequence[str]) -> Json:
        if list(args[:2]) == ["sts", "get-caller-identity"]:
            return {"Account": ACCOUNT}
        raise subprocess.CalledProcessError(
            254,
            ["aws", *args],
            stderr=f"User: arn:aws:iam::{ACCOUNT}:user/admin is not authorized",
        )

    assert main(aws=denied) == 1
    err = capsys.readouterr().err
    assert "is not authorized" in err
    assert ACCOUNT not in err
