"""Weekly watch over the TypeScript compilers that Dependabot never updates (ADR 0019).

The front runs two compilers through `npm:` aliases: `@typescript/native` is TypeScript
7 for `tsc`, and `typescript` is `@typescript/typescript6`, which re-exports the 6.0 API
for typescript-eslint and openapi-typescript. Dependabot skips aliased dependencies, so
nothing proposes their updates, security fixes included. The shim resolves the real
TypeScript 6 (`@typescript/old`, `typescript@^6`) on its own, so a 6.0 patch reaches the
lockfile without any new shim release.

This script lists what the workspaces install and fails when any of the three has a
newer stable release older than pnpm's cooldown. The scheduled workflow
`typescript-watch.yml` runs it, and a red run emails whoever last changed its cron line.

Usage: python typescript_watch.py
"""

import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast

# pnpm-workspace.yaml's minimumReleaseAge: a newer release only counts once pnpm would
# install it. A test keeps the two in step.
COOLDOWN = timedelta(days=7)

_STABLE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

_NATIVE_LABEL = "TypeScript 7 (`@typescript/native`)"
_SHIM_LABEL = "`@typescript/typescript6`"
_INNER_LABEL = "TypeScript 6 inside `@typescript/typescript6`"

_HOW_TO_UPDATE = (
    "Dependabot skips these `npm:` aliases (ADR 0019). Raise the alias in "
    "apps/web/package.json and packages/api-client/package.json; for TypeScript 6 "
    "inside the shim, `pnpm -r update typescript` refreshes the lockfile. Then "
    "`just check`."
)


class WatchError(Exception):
    """The workspaces no longer install the compilers this watch knows."""


@dataclass(frozen=True, slots=True)
class Compiler:
    label: str  # how the report names it
    package: str  # its real name on npm
    installed: str
    same_major: bool  # only releases of the installed major count


# --- Decisions, on plain data ---------------------------------------------------------


def _entries(workspace: Mapping[str, object]) -> Iterable[Mapping[str, object]]:
    for group in ("dependencies", "devDependencies"):
        dependencies = cast(Mapping[str, object], workspace.get(group, {}))
        for name, entry in dependencies.items():
            yield {"name": name, **cast(Mapping[str, object], entry)}


def installed_compilers(listing: Iterable[Mapping[str, object]]) -> set[Compiler]:
    """The aliased compilers in `pnpm list -r --depth 1 --json` output.

    pnpm lists a package's own dependencies only the first time it shows it, so the
    shim's inner TypeScript 6 may appear under one workspace alone.
    """
    found: set[Compiler] = set()
    for workspace in listing:
        for entry in _entries(workspace):
            origin, version = entry.get("from"), cast(str, entry.get("version"))
            if entry["name"] == "@typescript/native" and origin == "typescript":
                found.add(Compiler(_NATIVE_LABEL, "typescript", version, False))
            if entry["name"] == "typescript" and origin == "@typescript/typescript6":
                found.add(
                    Compiler(_SHIM_LABEL, "@typescript/typescript6", version, False)
                )
                inner = cast(Mapping[str, object], entry.get("dependencies", {}))
                old = cast(Mapping[str, str], inner.get("@typescript/old", {}))
                if "version" in old:
                    found.add(
                        Compiler(_INNER_LABEL, "typescript", old["version"], True)
                    )
    if not found:
        raise WatchError(
            "No workspace installs `@typescript/native` or `@typescript/typescript6`. "
            "If the front went back to a plain `typescript`, Dependabot updates it "
            "again: remove this watch and its workflow, and update ADR 0019."
        )
    labels = {compiler.label for compiler in found}
    if _SHIM_LABEL in labels and _INNER_LABEL not in labels:
        raise WatchError(
            "`@typescript/typescript6` no longer lists its TypeScript 6 as "
            "`@typescript/old`: find its new name in the lockfile and teach this "
            "watch, or TypeScript 6 patches go unnoticed (ADR 0019)."
        )
    return found


def published_versions(view: Mapping[str, object]) -> dict[str, str]:
    """`pnpm view PACKAGE time versions --json` as version -> publish time.

    Only versions npm still lists: `time` keeps the ones that were unpublished, which
    no install can reach.
    """
    listed = set(cast(list[str], view["versions"]))
    times = cast(Mapping[str, str], view["time"])
    return {version: when for version, when in times.items() if version in listed}


def _version(raw: str) -> tuple[int, int, int] | None:
    match = _STABLE.match(raw)
    if match is None:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def newest_release(
    published: Mapping[str, str], *, major: int | None, now: datetime
) -> str | None:
    """The newest stable version in npm's `time` map that pnpm would already install."""
    cutoff = now - COOLDOWN
    eligible: list[tuple[tuple[int, int, int], str]] = []
    for raw, when in published.items():
        version = _version(raw)
        if version is None or (major is not None and version[0] != major):
            continue
        if datetime.fromisoformat(when) <= cutoff:
            eligible.append((version, raw))
    return max(eligible)[1] if eligible else None


def stale_compilers(
    compilers: Iterable[Compiler],
    releases: Callable[[str], Mapping[str, str]],
    now: datetime,
) -> list[str]:
    """A line per compiler with a newer release, sorted; empty when all are current."""
    lines: list[str] = []
    for compiler in compilers:
        installed = _version(compiler.installed)
        if installed is None:
            continue  # a prerelease someone pinned on purpose
        published = releases(compiler.package)
        major = installed[0] if compiler.same_major else None
        newest = newest_release(published, major=major, now=now)
        if newest is not None and _version(newest) > installed:
            day = datetime.fromisoformat(published[newest]).date().isoformat()
            lines.append(
                f"{compiler.label}: {compiler.installed} installed, "
                f"{newest} published on {day}."
            )
    return sorted(lines)


# --- The shell around them ------------------------------------------------------------


def _pnpm_json(*args: str) -> object:
    executable = shutil.which("pnpm")
    if executable is None:
        raise WatchError("`pnpm` is not on PATH: run `just setup`.")
    # Only stdout is captured: pnpm's own error, a registry outage say, reaches the log.
    result = subprocess.run(  # noqa: S603
        [executable, *args], stdout=subprocess.PIPE, text=True, check=True
    )
    return json.loads(result.stdout)


def _releases(package: str) -> Mapping[str, str]:
    view = cast(
        Mapping[str, object], _pnpm_json("view", package, "time", "versions", "--json")
    )
    return published_versions(view)


def main() -> int:
    try:
        listing = cast(
            list[Mapping[str, object]],
            _pnpm_json("list", "-r", "--depth", "1", "--json"),
        )
        compilers = installed_compilers(listing)
    except WatchError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    stale = stale_compilers(compilers, _releases, datetime.now(UTC))
    if not stale:
        sys.stdout.write("The TypeScript compilers are on their newest releases.\n")
        return 0
    sys.stderr.write("\n".join([*stale, "", _HOW_TO_UPDATE, ""]))
    return 1


if __name__ == "__main__":
    sys.exit(main())
