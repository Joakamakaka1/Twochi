"""Guards and summary for a `terraform plan` in JSON (`terraform show -json`).

CI/CD e IaC, «Plan y apply»: the plan fails if it brings `*` as the resource of an
IAM policy or deletes a bucket. Deny statements may use `*`: they only narrow. An
Allow on `*` is also what most AWS managed policies grant, so attaching one fails too.
The exception is a Deny with NotAction on every resource (`*` or NotResource), which
denies every other action of every service: that broke the first deploy (TWO-25).
Two more holes of the same kind fail as well: an Allow to any principal without a
condition (trust or resource policy) and a service invoke permission on a Lambda
without `source_arn` or `source_account`, which any account's resource could use.

A policy the plan cannot know until apply (it depends on an ARN still to be created)
passes only when it comes from an `aws_iam_policy_document`, whose statements the plan
does show and this script checks.

Bootstrap legitimately allows a few actions on `*`, those with no resource to scope.
`--allow-star FILE` takes them as a reviewed list, `{"Sid": ["service:Action", ...]}`:
an Allow on `*` passes only if its Sid is listed and every action it names is listed
under that Sid. `--root` names the Terraform root in the summary.

Usage: python plan_check.py PLAN_JSON [SUMMARY_MD] [--root DIR] [--allow-star FILE]
"""

import argparse
import json
import re
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

type Json = dict[str, Any]
type Reviewed = Mapping[str, frozenset[str]]

NOTHING_REVIEWED: Reviewed = MappingProxyType({})

POLICY_DOCUMENT = "aws_iam_policy_document"
AWS_MANAGED_POLICY = "arn:aws:iam::aws:policy/"
BUCKET_TYPES = frozenset({"aws_s3_bucket", "aws_s3_directory_bucket"})
POLICY_ATTRIBUTES = ("policy", "assume_role_policy")
MERGED_DOCUMENTS = ("source_policy_documents", "override_policy_documents")
INDEX = re.compile(r"\[[^\]]*\]")
DOCUMENT_REFERENCE = re.compile(rf"^data\.{POLICY_DOCUMENT}\.[A-Za-z0-9_-]+")


def _as_list(value: object) -> list[object]:
    if value is None:
        return []
    if isinstance(value, list):
        return cast("list[object]", value)
    return [value]


def _is_allow(effect: object) -> bool:
    return str(effect or "Allow").casefold() == "allow"


def _allows_everything(
    effect: object, resources: object, not_resources: object
) -> bool:
    if not _is_allow(effect):
        return False
    return "*" in _as_list(resources) or bool(_as_list(not_resources))


def _wide_allow_message(
    address: str,
    name: object,
    statement: tuple[object, object, object, object],
    reviewed: Reviewed,
) -> str | None:
    """Why an Allow on `*` fails, or None when it is narrow or on the reviewed list."""
    effect, actions, resources, not_resources = statement
    if not _allows_everything(effect, resources, not_resources):
        return None
    listed = reviewed.get(name) if isinstance(name, str) else None
    named = {str(action) for action in _as_list(actions)}
    if listed is None or not named or _as_list(not_resources):
        return f"{address}: statement {name} allows `*` as resource."
    extra = sorted(named - listed)
    if not extra:
        return None
    return (
        f"{address}: statement {name} allows `*` as resource for actions out of the "
        f"reviewed list: {', '.join(extra)}."
    )


def _denies_everything(
    effect: object, not_actions: object, resources: object, not_resources: object
) -> bool:
    """A Deny that inverts its actions over every resource denies almost everything.

    A condition does not save it: a condition that is nearly always true would break
    every deploy just the same, as the old LeaveDetectionAlone did (TWO-25).
    """
    if _is_allow(effect) or not _as_list(not_actions):
        return False
    return "*" in _as_list(resources) or bool(_as_list(not_resources))


def _deny_message(address: str, name: object) -> str:
    return (
        f"{address}: statement {name} denies every action but its NotAction "
        "on every resource."
    )


def _json_principal_is_open(principal: object) -> bool:
    if principal == "*":
        return True
    if isinstance(principal, dict):
        values = cast("dict[str, object]", principal).values()
        return any("*" in _as_list(value) for value in values)
    return False


def json_policy_violations(
    address: str, text: str, reviewed: Reviewed = NOTHING_REVIEWED
) -> list[str]:
    """Allow on `*` or on any principal without a condition, in a policy JSON."""
    try:
        document = cast("Json", json.loads(text))
    except json.JSONDecodeError:
        return [f"{address}: its policy is not valid JSON, so it cannot be checked."]
    found: list[str] = []
    statements = cast("list[Json]", _as_list(document.get("Statement")))
    for index, statement in enumerate(statements):
        name = statement.get("Sid") or index
        wide = _wide_allow_message(
            address,
            name,
            (
                statement.get("Effect"),
                statement.get("Action"),
                statement.get("Resource"),
                statement.get("NotResource"),
            ),
            reviewed,
        )
        if wide:
            found.append(wide)
        if _denies_everything(
            statement.get("Effect"),
            statement.get("NotAction"),
            statement.get("Resource"),
            statement.get("NotResource"),
        ):
            found.append(_deny_message(address, name))
        open_principal = _json_principal_is_open(statement.get("Principal"))
        if (
            _is_allow(statement.get("Effect"))
            and (open_principal or "NotPrincipal" in statement)
            and not statement.get("Condition")
        ):
            found.append(f"{address}: statement {name} allows any principal.")
    return found


def document_violations(
    address: str, values: Mapping[str, Any], reviewed: Reviewed = NOTHING_REVIEWED
) -> list[str]:
    """Allow statements on `*` in an `aws_iam_policy_document` data source."""
    statements = cast("list[Json]", _as_list(values.get("statement")))
    found: list[str] = []
    for index, statement in enumerate(statements):
        name = statement.get("sid") or index
        wide = _wide_allow_message(
            address,
            name,
            (
                statement.get("effect"),
                statement.get("actions"),
                statement.get("resources"),
                statement.get("not_resources"),
            ),
            reviewed,
        )
        if wide:
            found.append(wide)
        if _denies_everything(
            statement.get("effect"),
            statement.get("not_actions"),
            statement.get("resources"),
            statement.get("not_resources"),
        ):
            found.append(_deny_message(address, name))
        principals = cast("list[Json]", _as_list(statement.get("principals")))
        open_principal = any(
            principal.get("type") == "*"
            or "*" in _as_list(principal.get("identifiers"))
            for principal in principals
        ) or bool(_as_list(statement.get("not_principals")))
        if (
            _is_allow(statement.get("effect"))
            and open_principal
            and not _as_list(statement.get("condition"))
        ):
            found.append(f"{address}: statement {name} allows any principal.")
    # Documents merged in as JSON; an unknown one is another document, checked apart.
    for field in MERGED_DOCUMENTS:
        for text in _as_list(values.get(field)):
            if isinstance(text, str):
                found.extend(json_policy_violations(address, text, reviewed))
    return found


def _config_resources(module: Json, prefix: str = "") -> Iterator[tuple[str, Json]]:
    for resource in cast("list[Json]", module.get("resources", [])):
        yield prefix + str(resource["address"]), resource
    for name, call in cast("dict[str, Json]", module.get("module_calls", {})).items():
        child = cast("Json", call.get("module", {}))
        yield from _config_resources(child, f"{prefix}module.{name}.")


def _state_resources(module: Json) -> Iterator[Json]:
    yield from cast("list[Json]", module.get("resources", []))
    for child in cast("list[Json]", module.get("child_modules", [])):
        yield from _state_resources(child)


def _config_address(change: Json) -> str:
    """The address in `configuration`: no instance keys, module path included."""
    return INDEX.sub("", str(change["address"]))


def _unknown_policy_is_checked(
    config_address: str, attribute: str, config: Mapping[str, Json]
) -> bool:
    """An unknown policy passes if the code does not set it or a document builds it.

    Not set: the provider computes it (the deprecated `policy` of `aws_s3_bucket`).
    """
    expressions = cast("Json", config.get(config_address, {}).get("expressions", {}))
    if attribute not in expressions:
        return True
    expression = cast("Json", expressions[attribute])
    references = [str(ref) for ref in _as_list(expression.get("references"))]
    return bool(references) and all(DOCUMENT_REFERENCE.match(ref) for ref in references)


def _policy_violations(
    change: Json, config: Mapping[str, Json], reviewed: Reviewed
) -> Iterator[str]:
    address = str(change["address"])
    after = cast("Json", change["change"].get("after") or {})
    unknown = cast("Json", change["change"].get("after_unknown") or {})
    config_address = _config_address(change)
    for attribute in POLICY_ATTRIBUTES:
        if isinstance(after.get(attribute), str):
            yield from json_policy_violations(address, after[attribute], reviewed)
        elif unknown.get(attribute) is True and not _unknown_policy_is_checked(
            config_address, attribute, config
        ):
            yield (
                f"{address}: its {attribute} is only known at apply and does not come "
                f"from an {POLICY_DOCUMENT}, so it cannot be checked."
            )
    # Deprecated in the provider and unused here: an unknown one simply fails.
    for inline in cast("list[Json]", _as_list(after.get("inline_policy"))):
        if isinstance(inline.get("policy"), str):
            yield from json_policy_violations(address, inline["policy"], reviewed)
        else:
            yield (
                f"{address}: an inline_policy is only known at apply, "
                "so it cannot be checked."
            )
    arns = [
        after.get("policy_arn"),
        *_as_list(after.get("managed_policy_arns")),
        *_as_list(after.get("policy_arns")),
    ]
    for arn in arns:
        if isinstance(arn, str) and arn.startswith(AWS_MANAGED_POLICY):
            yield f"{address}: attaches the AWS managed policy {arn}, which allows `*`."
    if change["type"] == "aws_lambda_permission":
        yield from _invoke_permission_violations(address, after, unknown)


def _invoke_permission_violations(
    address: str, after: Json, unknown: Json
) -> Iterator[str]:
    principal = str(after.get("principal") or "")
    if principal == "*":
        yield f"{address}: lets any principal invoke the function."
        return
    scoped = any(
        after.get(field) or unknown.get(field) is True
        for field in ("source_arn", "source_account")
    )
    if principal.endswith(".amazonaws.com") and not scoped:
        yield (
            f"{address}: lets {principal} invoke the function without source_arn or "
            "source_account, so any account's resource could."
        )


def _deferred_document_violations(
    change: Json, config: Mapping[str, Json], reviewed: Reviewed
) -> Iterator[str]:
    """A document read at apply: its statements, and merged JSON it cannot show yet."""
    address = str(change["address"])
    after = cast("Json", change["change"].get("after") or {})
    yield from document_violations(address, after, reviewed)
    for field in MERGED_DOCUMENTS:
        pending = any(not isinstance(text, str) for text in _as_list(after.get(field)))
        if pending and not _unknown_policy_is_checked(
            _config_address(change), field, config
        ):
            yield (
                f"{address}: its {field} is only known at apply and does not come "
                f"from an {POLICY_DOCUMENT}, so it cannot be checked."
            )


def violations(plan: Json, reviewed: Reviewed = NOTHING_REVIEWED) -> list[str]:
    """Every broken guard in the plan, one message each; empty when it passes."""
    config = dict(
        _config_resources(plan.get("configuration", {}).get("root_module", {}))
    )
    found: list[str] = []
    for change in cast("list[Json]", plan.get("resource_changes", [])):
        actions = cast("list[str]", change["change"]["actions"])
        kind = str(change["type"])
        if change["mode"] == "data":
            if kind == POLICY_DOCUMENT:
                found.extend(_deferred_document_violations(change, config, reviewed))
            continue
        if kind in BUCKET_TYPES and "delete" in actions:
            found.append(f"{change['address']}: the plan deletes a bucket.")
        if "create" in actions or "update" in actions:
            found.extend(_policy_violations(change, config, reviewed))
    # Documents read during the plan are in the prior state, not among the changes.
    prior = plan.get("prior_state", {}).get("values", {}).get("root_module", {})
    for resource in _state_resources(prior):
        if resource.get("mode") == "data" and resource.get("type") == POLICY_DOCUMENT:
            values = cast("Json", resource.get("values") or {})
            address = str(resource["address"])
            found.extend(document_violations(address, values, reviewed))
    return sorted(set(found))


SYMBOLS = {
    ("create",): "+",
    ("update",): "~",
    ("delete",): "-",
    ("delete", "create"): "-/+",
    ("create", "delete"): "+/-",
}


def summary(plan: Json, broken: list[str], root: str = "infra/stack") -> str:
    """Markdown for the PR: totals, each change with its symbol and the guards."""
    rows: list[tuple[str, str]] = []
    add = change = destroy = 0
    for entry in cast("list[Json]", plan.get("resource_changes", [])):
        actions = tuple(cast("list[str]", entry["change"]["actions"]))
        if entry["mode"] != "managed" or actions not in SYMBOLS:
            continue
        add += "create" in actions
        change += actions == ("update",)
        destroy += "delete" in actions
        rows.append((SYMBOLS[actions], str(entry["address"])))
    lines = [f"### `terraform plan` · {root}", ""]
    if rows:
        lines += [f"**{add} to add, {change} to change, {destroy} to destroy.**", ""]
        lines += ["| | Resource |", "| --- | --- |"]
        lines += [f"| `{symbol}` | `{address}` |" for symbol, address in rows]
    else:
        lines.append("**No changes.**")
    lines += ["", "#### Guards", ""]
    if broken:
        lines += [f"- ❌ {message}" for message in broken]
    else:
        lines.append(
            "- ✅ No `*` allowed as an IAM resource, no deny on every action and no "
            "bucket deleted."
        )
    return "\n".join(lines) + "\n"


def read_reviewed(path: Path) -> Reviewed:
    """The reviewed list of Allow statements on `*`: Sid to its allowed actions."""
    raw = cast("dict[str, list[str]]", json.loads(path.read_text(encoding="utf-8")))
    return {sid: frozenset(actions) for sid, actions in raw.items()}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="plan_check.py")
    parser.add_argument("plan", type=Path)
    parser.add_argument("summary", type=Path, nargs="?")
    parser.add_argument("--root", default="infra/stack")
    parser.add_argument("--allow-star", type=Path)
    args = parser.parse_args(argv[1:])
    plan = cast("Json", json.loads(cast("Path", args.plan).read_text(encoding="utf-8")))
    allow_star = cast("Path | None", args.allow_star)
    reviewed = read_reviewed(allow_star) if allow_star else NOTHING_REVIEWED
    broken = violations(plan, reviewed)
    summary_path = cast("Path | None", args.summary)
    if summary_path:
        summary_path.write_text(summary(plan, broken, str(args.root)), encoding="utf-8")
    for message in broken:
        sys.stdout.write(f"::error title=plan guard::{message}\n")
    if not broken:
        sys.stdout.write("plan guards: OK\n")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
