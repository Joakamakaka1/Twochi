"""The weekly watch over the TypeScript compilers that Dependabot skips (ADR 0019)."""

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typescript_watch import (
    COOLDOWN,
    Compiler,
    WatchError,
    installed_compilers,
    newest_release,
    published_versions,
    stale_compilers,
)

NATIVE = Compiler("TypeScript 7 (`@typescript/native`)", "typescript", "7.0.2", False)
SHIM = Compiler("`@typescript/typescript6`", "@typescript/typescript6", "6.0.2", False)
INNER = Compiler(
    "TypeScript 6 inside `@typescript/typescript6`", "typescript", "6.0.3", True
)

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _workspace(name: str, dev: dict[str, object]) -> dict[str, object]:
    return {"name": name, "devDependencies": dev}


def _native(version: str) -> dict[str, object]:
    return {"from": "typescript", "version": version}


def _shim(version: str, inner: str) -> dict[str, object]:
    return {
        "from": "@typescript/typescript6",
        "version": version,
        "dependencies": {"@typescript/old": {"from": "typescript", "version": inner}},
    }


# --- What the workspaces install ------------------------------------------------------


def test_each_compiler_counts_once_across_workspaces() -> None:
    listing = [
        {"name": "twochi"},
        _workspace(
            "@twochi/web",
            {
                "@typescript/native": _native("7.0.2"),
                "typescript": _shim("6.0.2", "6.0.3"),
                "vite": {"from": "vite", "version": "8.3.8"},
            },
        ),
        _workspace(
            "@twochi/api-client",
            {
                "@typescript/native": _native("7.0.2"),
                "typescript": _shim("6.0.2", "6.0.3"),
            },
        ),
    ]

    assert installed_compilers(listing) == {NATIVE, SHIM, INNER}


def test_two_workspaces_on_different_versions_are_both_watched() -> None:
    listing = [
        _workspace("@twochi/web", {"@typescript/native": _native("7.0.2")}),
        _workspace("@twochi/api-client", {"@typescript/native": _native("7.0.1")}),
    ]

    versions = {compiler.installed for compiler in installed_compilers(listing)}

    assert versions == {"7.0.2", "7.0.1"}


def test_the_inner_typescript_6_listed_under_one_workspace_only_still_counts() -> None:
    # pnpm lists a package's dependencies once: the next workspace shows the shim bare.
    bare = {"from": "@typescript/typescript6", "version": "6.0.2"}
    listing = [
        _workspace("@twochi/web", {"typescript": _shim("6.0.2", "6.0.3")}),
        _workspace("@twochi/api-client", {"typescript": bare}),
    ]

    assert installed_compilers(listing) == {SHIM, INNER}


def test_a_shim_without_its_inner_typescript_6_stops_the_watch() -> None:
    # A renamed inner alias would otherwise drop TypeScript 6 from the watch silently.
    bare = {"from": "@typescript/typescript6", "version": "6.0.2"}
    listing = [_workspace("@twochi/web", {"typescript": bare})]

    with pytest.raises(WatchError, match="@typescript/old"):
        installed_compilers(listing)


def test_a_plain_typescript_is_not_one_of_the_aliased_compilers() -> None:
    # Without the aliases Dependabot updates `typescript` itself: nothing to watch.
    listing = [_workspace("@twochi/web", {"typescript": _native("6.0.3")})]

    with pytest.raises(WatchError, match="ADR 0019"):
        installed_compilers(listing)


# --- The newest release old enough to install -----------------------------------------


def test_a_version_npm_no_longer_lists_is_no_release() -> None:
    # npm keeps an unpublished version in `time` (typescript@1.9.0 is there today).
    view = {
        "time": {
            "created": "2012-10-01T00:00:00.000Z",
            "7.0.2": "2026-07-08T15:55:18.431Z",
            "7.0.3": "2026-07-20T00:00:00.000Z",
        },
        "versions": ["7.0.2"],
    }

    assert published_versions(view) == {"7.0.2": "2026-07-08T15:55:18.431Z"}


def test_the_newest_stable_release_past_the_cooldown_wins() -> None:
    published = {
        "created": "2012-10-01T00:00:00.000Z",
        "modified": "2026-11-30T00:00:00.000Z",
        "7.0.2": "2026-07-08T15:55:18.431Z",
        "7.1.0-beta": "2026-10-20T16:45:47.402Z",
        "7.1.0": "2026-11-20T00:00:00.000Z",
        "7.1.1": "2026-11-28T00:00:00.000Z",  # three days old: inside the cooldown
    }

    assert newest_release(published, major=None, now=NOW) == "7.1.0"


def test_a_major_keeps_to_its_own_line() -> None:
    published = {
        "6.0.3": "2026-04-16T23:38:27.905Z",
        "6.0.4": "2026-11-01T00:00:00.000Z",
        "7.0.2": "2026-07-08T15:55:18.431Z",
    }

    assert newest_release(published, major=6, now=NOW) == "6.0.4"


def test_versions_compare_as_numbers_not_text() -> None:
    published = {
        "6.0.9": "2026-09-01T00:00:00.000Z",
        "6.0.10": "2026-10-01T00:00:00.000Z",
    }

    assert newest_release(published, major=6, now=NOW) == "6.0.10"


def test_nothing_old_enough_is_no_release() -> None:
    published = {"7.0.0": "2026-11-29T00:00:00.000Z"}

    assert newest_release(published, major=None, now=NOW) is None


def test_the_cooldown_is_pnpms_minimum_release_age() -> None:
    workspace = Path(__file__).resolve().parents[2] / "pnpm-workspace.yaml"
    minutes = re.search(r"^minimumReleaseAge:\s*(\d+)", workspace.read_text(), re.M)

    assert minutes is not None
    assert COOLDOWN.total_seconds() == int(minutes[1]) * 60


# --- Which compilers are behind -------------------------------------------------------


def test_compilers_on_their_newest_release_are_current() -> None:
    releases = {
        "typescript": {
            "7.0.2": "2026-07-08T00:00:00Z",
            "6.0.3": "2026-04-16T00:00:00Z",
        },
        "@typescript/typescript6": {"6.0.2": "2026-07-06T00:00:00Z"},
    }

    assert stale_compilers({NATIVE, SHIM, INNER}, releases.__getitem__, NOW) == []


def test_a_newer_release_of_any_compiler_is_reported_with_its_date() -> None:
    releases = {
        "typescript": {
            "7.0.2": "2026-07-08T00:00:00Z",
            "7.1.0": "2026-11-20T00:00:00Z",
            "6.0.3": "2026-04-16T00:00:00Z",
            "6.0.4": "2026-11-02T00:00:00Z",
        },
        "@typescript/typescript6": {"6.0.2": "2026-07-06T00:00:00Z"},
    }

    stale = stale_compilers({NATIVE, SHIM, INNER}, releases.__getitem__, NOW)

    assert stale == [
        "TypeScript 6 inside `@typescript/typescript6`: 6.0.3 installed, "
        "6.0.4 published on 2026-11-02.",
        "TypeScript 7 (`@typescript/native`): 7.0.2 installed, "
        "7.1.0 published on 2026-11-20.",
    ]


def test_the_inner_typescript_6_ignores_typescript_7() -> None:
    releases = {
        "typescript": {"6.0.3": "2026-04-16T00:00:00Z", "7.1.0": "2026-11-20T00:00:00Z"}
    }

    assert stale_compilers({INNER}, releases.__getitem__, NOW) == []
