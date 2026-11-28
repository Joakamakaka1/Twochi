"""`just bootstrap-verify`: what twochi-apply may do, asked to IAM's policy simulator.

The first deploy failed on an explicit deny that no plan showed (TWO-25), so after
every bootstrap apply this asks the simulator, for the role as it is in the account,
the actions a deploy needs and a few that must stay denied. It prints a Markdown
table and exits 1 when any answer is not the expected one. Every account id in its
output is masked, policy ARNs and AWS errors included, so it can go in a PR.

It runs with an admin session (`aws login`): it reads the account with STS and calls
`iam:SimulatePrincipalPolicy`, which writes nothing. The simulator weighs the role's
identity policies only, not bucket policies. Resources are real names where Terraform
fixes them; the CloudFront distribution and the GuardDuty detector are made-up ids
with the real shape, since the policies match them by pattern.
"""

import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, cast

type Json = dict[str, Any]
type Aws = Callable[[Sequence[str]], Json]

ROLE = "twochi-apply"
ACCOUNT_ID = re.compile(r"\b\d{12}\b")
ALLOWED, DENIED = "allowed", "explicitDeny"
ACCOUNT = "{account}"
STATE = f"arn:aws:s3:::twochi-tfstate-{ACCOUNT}"
ARTIFACTS = f"arn:aws:s3:::twochi-artifacts-{ACCOUNT}"
API = f"arn:aws:lambda:eu-west-1:{ACCOUNT}:function:twochi-api"
WORKLOAD_ROLE = f"arn:aws:iam::{ACCOUNT}:role/twochi-api"
BOUNDARY = f"arn:aws:iam::{ACCOUNT}:policy/twochi-workload-boundary"


@dataclass(frozen=True, slots=True)
class Case:
    action: str
    resource: str
    expected: str
    # IAM's and CloudFront's own APIs are global, in us-east-1; PassRole is checked
    # in the request of the service that takes the role.
    region: str = "eu-west-1"
    context: tuple[tuple[str, str], ...] = ()


CASES = (
    # The deploy job: upload the zip once, by hash, and the stack's state and lock.
    Case("s3:PutObject", f"{ARTIFACTS}/api/verify.zip", ALLOWED),
    Case("s3:GetObject", f"{ARTIFACTS}/api/verify.zip", ALLOWED),
    Case("s3:ListBucket", ARTIFACTS, ALLOWED),
    Case("s3:ListBucket", STATE, ALLOWED),
    Case("s3:GetObject", f"{STATE}/stack/terraform.tfstate", ALLOWED),
    Case("s3:PutObject", f"{STATE}/stack/terraform.tfstate", ALLOWED),
    Case("s3:PutObject", f"{STATE}/stack/terraform.tfstate.tflock", ALLOWED),
    Case("s3:DeleteObject", f"{STATE}/stack/terraform.tfstate.tflock", ALLOWED),
    # The stack apply and the smoke test.
    Case("lambda:UpdateFunctionCode", API, ALLOWED),
    Case("lambda:UpdateFunctionConfiguration", API, ALLOWED),
    Case("lambda:InvokeFunction", API, ALLOWED),
    Case(
        "cloudfront:UpdateDistribution",
        f"arn:aws:cloudfront::{ACCOUNT}:distribution/EVERIFY",
        ALLOWED,
        region="us-east-1",
    ),
    Case(
        "iam:PassRole",
        WORKLOAD_ROLE,
        ALLOWED,
        context=(("iam:PassedToService", "lambda.amazonaws.com"),),
    ),
    Case(
        "iam:CreateRole",
        WORKLOAD_ROLE,
        ALLOWED,
        region="us-east-1",
        context=(("iam:PermissionsBoundary", BOUNDARY),),
    ),
    # What must stay denied: detection, bootstrap's buckets and bootstrap's state.
    Case(
        "guardduty:DisableDetector",
        f"arn:aws:guardduty:eu-west-1:{ACCOUNT}:detector/verify",
        DENIED,
    ),
    Case("s3:PutBucketPolicy", STATE, DENIED),
    Case("s3:PutObject", f"{STATE}/bootstrap/terraform.tfstate", DENIED),
)


def aws_cli(args: Sequence[str]) -> Json:
    executable = shutil.which("aws")
    if executable is None:
        raise subprocess.CalledProcessError(127, "aws", stderr="aws CLI not on PATH.")
    done = subprocess.run(  # noqa: S603 - the AWS CLI on PATH, arguments built here
        [executable, *args, "--output", "json"],
        check=True,
        capture_output=True,
        text=True,
    )
    return cast("Json", json.loads(done.stdout))


def _request(case: Case, account: str) -> Json:
    entries = [("aws:RequestedRegion", case.region), *case.context]
    return {
        "PolicySourceArn": f"arn:aws:iam::{account}:role/{ROLE}",
        "ActionNames": [case.action],
        "ResourceArns": [case.resource.format(account=account)],
        "ContextEntries": [
            {
                "ContextKeyName": key,
                "ContextKeyValues": [value.format(account=account)],
                "ContextKeyType": "string",
            }
            for key, value in entries
        ],
    }


def _row(case: Case, account: str, aws: Aws) -> tuple[str, ...]:
    request = json.dumps(_request(case, account))
    answer = aws(["iam", "simulate-principal-policy", "--cli-input-json", request])
    (result,) = cast("list[Json]", answer["EvaluationResults"])
    decision = str(result["EvalDecision"])
    statements = cast("list[Json]", result.get("MatchedStatements") or [])
    policies = sorted({str(s.get("SourcePolicyId") or "?") for s in statements})
    missing = cast("list[str]", result.get("MissingContextValues") or [])
    notes = ", ".join(policies) or "—"
    if missing:
        notes += f" (missing context: {', '.join(missing)})"
    verdict = "OK" if decision == case.expected else "FAIL"
    return (
        f"`{case.action}`",
        f"`{case.resource.format(account=account)}`",
        case.expected,
        decision,
        notes,
        verdict,
    )


def _masked(text: str) -> str:
    return ACCOUNT_ID.sub("<account>", text)


def _table(rows: Sequence[tuple[str, ...]]) -> str:
    header = ("Action", "Resource", "Expected", "Got", "Matched policies", "")
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def main(*, aws: Aws = aws_cli) -> int:
    try:
        account = str(aws(["sts", "get-caller-identity"])["Account"])
        rows = [_row(case, account, aws) for case in CASES]
    except subprocess.CalledProcessError as error:
        # Never the command line: it carries the role ARN, and so the account id.
        detail = str(error.stderr or "").strip() or f"exit status {error.returncode}"
        sys.stderr.write(f"aws failed: {_masked(detail)}\n")
        return 1
    table = _masked(_table(rows))
    sys.stdout.write(f"`{ROLE}` in IAM's policy simulator.\n\n{table}\n")
    return 1 if any(row[-1] == "FAIL" for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
