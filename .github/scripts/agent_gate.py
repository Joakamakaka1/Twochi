"""The merge gate: what a PR declares in its body against what its diff does (ADR 0020).

Generic: every project-specific value (sizes, marks, paths, patterns, owners, section
names) comes from the `[gate]` table of a TOML file, documented where it lives. The
workflow runs this script and that file from the default branch, out of any tree,
with the PR's head present only as git objects: nothing from the PR runs, and the PR
cannot change the rules that judge it.

Checks, each against the merge base of base and head:

- Size: lines and files changed, lockfiles and generated files aside, give the
  smallest size whose limits hold; it fails when that exceeds the declared size.
- Marks: paths and changed lines raise marks (for example «sensitive» and «control»);
  each raised mark must be declared next to the size.
- Approval: with the approval mark, a review APPROVED on the head commit by an owner,
  whose list comes from that trusted config.
- Existing tests: modifying or deleting an existing test or snapshot, or adding a skip
  or a focus, fails unless the body lists that file.
- Dependencies: a package new to a lockfile fails unless the body names it, and one
  that runs code on install raises the install-script mark.

Bots skip the size and dependency declarations, which they cannot write. Marks still
need declaring, by whoever edits the body: anyone who can push to a bot's branch can
add to its PR. The approval and the existing tests apply to them too.

Runs on the CI runner's Python (3.12 and later) with `-I`, so it imports nothing but
the standard library and nothing from its own folder: the section parser it shares in
spirit with flujo.py is repeated here on purpose.

Usage: python -I agent_gate.py CONFIG
  Reads GITHUB_EVENT_PATH; runs git in the current directory, which must hold the base
  and head commits. Reads the PR's reviews, only when the approval mark is raised,
  with GITHUB_TOKEN on GITHUB_API_URL and GITHUB_REPOSITORY. The workflow publishes
  the verdict; this script only prints it and exits 1 when the PR fails.
"""

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

HEADING = re.compile(r"^(#{1,3})[ \t]+(.*?)[ \t]*$", re.MULTILINE)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
WORD = re.compile(r"[^\W\d_]+")
# A package as a body names it: `name`, `@scope/name` or either with `@version`.
PACKAGE_TOKEN = re.compile(r"@?[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9._-]+)?")
PEP503 = re.compile(r"[-_.]+")
REVIEW_STATES = ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")
SPECIAL_MODES = ("120000", "160000")
# A path with a control character could slip past a glob or a reader of the log.
CONTROL_CHARACTER = re.compile(r"[\x00-\x1f\x7f]")
# What separates the paths a body lists: spaces, backticks, commas and the like.
LIST_SEPARATOR = re.compile(r"[\s`,;()<>\[\]]+")
LOCK_FORMATS = ("uv", "pnpm")
# uv.lock sources that are not workspace members (`editable`, `virtual`): own code.
UV_SOURCES = ("registry", "git", "url", "path", "directory")
SHOWN = 5
HTTP_TIMEOUT = 30
PAGE_SIZE = 100


class GateError(Exception):
    """The gate cannot judge the PR; the message says why, and the gate fails."""


class ConfigError(GateError):
    """The `[gate]` table is missing a value or has one of the wrong shape."""


class GitError(GateError):
    """A git command failed; its message says which and why."""


class LockfileError(GateError):
    """A lockfile has a shape the gate cannot read, so it cannot see what it adds."""


class ApiError(GateError):
    """The GitHub API did not answer as expected."""


# --- Configuration --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ContentRule:
    """Content of a file in `paths` that raises the mark, read as `scope` says.

    - "lines": each changed line (added or removed) against `pattern`. A tripwire for
      constructs that only work on one line (a file-wide suppression), never a
      boundary: a language with comments and strings defeats a regex, so a file whose
      every change matters is listed among the mark's paths instead.
    - "keys": the file parsed as `format` (json or toml); the mark goes up when any of
      `keys` (dotted) differs between base and head, the dotted keys in `ignore`
      aside, or when either side does not parse.
    """

    paths: tuple[str, ...]
    scope: str = "lines"
    pattern: re.Pattern[str] | None = None
    format: str = ""
    keys: tuple[str, ...] = ()
    ignore: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Mark:
    name: str
    paths: tuple[str, ...]
    content: tuple[ContentRule, ...]


@dataclass(frozen=True, slots=True)
class Limit:
    lines: int | None
    files: int | None


@dataclass(frozen=True, slots=True)
class Lockfile:
    path: str
    format: str


@dataclass(frozen=True, slots=True)
class Config:
    size_section: str
    sizes: tuple[str, ...]
    aliases: Mapping[str, str]
    limits: Mapping[str, Limit]
    generated: tuple[str, ...]
    marks: tuple[Mark, ...]
    approval_mark: str
    special_mark: str
    owners: frozenset[str]
    bots: frozenset[str]
    tests_section: str
    tests: tuple[str, ...]
    snapshots: tuple[str, ...]
    skip_patterns: tuple[re.Pattern[str], ...]
    deps_section: str
    install_script_mark: str
    lockfiles: tuple[Lockfile, ...]


def _table(data: Mapping[str, Any], key: str, where: str) -> Mapping[str, Any]:
    value = data.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"{where}.{key} must be a table.")
    return cast("Mapping[str, Any]", value)


def _text(data: Mapping[str, Any], key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}.{key} must be a non-empty string.")
    return value


def _texts(data: Mapping[str, Any], key: str, where: str) -> tuple[str, ...]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item for item in cast("list[object]", value)
    ):
        raise ConfigError(f"{where}.{key} must be a list of non-empty strings.")
    return tuple(cast("list[str]", value))


def _regex(source: str, where: str) -> re.Pattern[str]:
    try:
        return re.compile(source)
    except re.error as error:
        raise ConfigError(f"{where}: invalid regular expression ({error}).") from error


def _limit(data: object, where: str) -> Limit:
    if not isinstance(data, dict):
        raise ConfigError(f"{where} must be a table with lines and/or files.")
    table = cast("Mapping[str, object]", data)
    values: dict[str, int | None] = {}
    for key in ("lines", "files"):
        value = table.get(key)
        if value is not None and (not isinstance(value, int) or value < 0):
            raise ConfigError(f"{where}.{key} must be a non-negative integer.")
        values[key] = value
    return Limit(lines=values["lines"], files=values["files"])


def _content_rule(table: Mapping[str, Any], where: str) -> ContentRule:
    scope = str(table.get("scope", "lines"))
    paths = _texts(table, "paths", where)
    if scope == "lines":
        return ContentRule(
            paths=paths,
            scope=scope,
            pattern=_regex(_text(table, "pattern", where), where),
        )
    if scope == "keys":
        file_format = _text(table, "format", where)
        if file_format not in ("json", "toml"):
            raise ConfigError(f"{where}.format must be json or toml.")
        keys = _texts(table, "keys", where)
        if not keys:
            raise ConfigError(f"{where}.keys must name at least one key.")
        return ContentRule(
            paths=paths,
            scope=scope,
            format=file_format,
            keys=keys,
            ignore=_texts(table, "ignore", where),
        )
    raise ConfigError(f"{where}.scope must be lines or keys.")


def _marks(gate: Mapping[str, Any]) -> tuple[Mark, ...]:
    raw = gate.get("marks")
    if not isinstance(raw, list) or not raw:
        raise ConfigError("gate.marks must be a non-empty array of tables.")
    marks: list[Mark] = []
    for index, item in enumerate(cast("list[object]", raw)):
        where = f"gate.marks[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{where} must be a table.")
        table = cast("Mapping[str, Any]", item)
        rules: list[ContentRule] = []
        content = table.get("content", [])
        if not isinstance(content, list):
            raise ConfigError(f"{where}.content must be an array of tables.")
        for number, rule in enumerate(cast("list[object]", content)):
            rule_where = f"{where}.content[{number}]"
            if not isinstance(rule, dict):
                raise ConfigError(f"{rule_where} must be a table.")
            rules.append(_content_rule(cast("Mapping[str, Any]", rule), rule_where))
        marks.append(
            Mark(
                name=_text(table, "name", where).casefold(),
                paths=_texts(table, "paths", where),
                content=tuple(rules),
            )
        )
    return tuple(marks)


def load_config(text: str) -> Config:
    """Read and validate the `[gate]` table of a TOML document."""
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"invalid TOML ({error}).") from error
    gate = _table(document, "gate", "")
    size = _table(gate, "size", "gate")
    sizes = tuple(word.casefold() for word in _texts(size, "order", "gate.size"))
    if not sizes:
        raise ConfigError("gate.size.order must name at least one size.")
    aliases_raw = size.get("aliases", {})
    if not isinstance(aliases_raw, dict):
        raise ConfigError("gate.size.aliases must be a table.")
    aliases: dict[str, str] = {}
    for word, target in cast("dict[str, object]", aliases_raw).items():
        if not isinstance(target, str) or target.casefold() not in sizes:
            raise ConfigError(f"gate.size.aliases.{word} must name a size in order.")
        aliases[word.casefold()] = target.casefold()
    limits_raw = _table(size, "limits", "gate.size")
    limits = {
        word.casefold(): _limit(value, f"gate.size.limits.{word}")
        for word, value in limits_raw.items()
    }
    unknown = sorted(set(limits) - set(sizes[:-1]))
    if unknown:
        raise ConfigError(
            f"gate.size.limits has {', '.join(unknown)}: only sizes before the last "
            "one have limits."
        )
    marks = _marks(gate)
    names = {mark.name for mark in marks}
    approval = _table(gate, "approval", "gate")
    tests = _table(gate, "tests", "gate")
    deps = _table(gate, "dependencies", "gate")
    approval_mark = _text(approval, "mark", "gate.approval").casefold()
    install_mark = _text(deps, "install_script_mark", "gate.dependencies").casefold()
    special_mark = _text(gate, "special_files_mark", "gate").casefold()
    for name, where in (
        (approval_mark, "gate.approval.mark"),
        (install_mark, "gate.dependencies.install_script_mark"),
        (special_mark, "gate.special_files_mark"),
    ):
        if name not in names:
            raise ConfigError(f"{where} must be one of gate.marks.")
    owners = frozenset(o.casefold() for o in _texts(approval, "owners", "gate"))
    if not owners:
        raise ConfigError("gate.approval.owners must name at least one login.")
    lockfiles: list[Lockfile] = []
    for index, item in enumerate(cast("list[object]", deps.get("lockfiles", []))):
        where = f"gate.dependencies.lockfiles[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{where} must be a table.")
        table = cast("Mapping[str, Any]", item)
        lock_format = _text(table, "format", where)
        if lock_format not in LOCK_FORMATS:
            raise ConfigError(
                f"{where}.format must be one of {', '.join(LOCK_FORMATS)}."
            )
        lockfiles.append(Lockfile(path=_text(table, "path", where), format=lock_format))
    return Config(
        size_section=_text(size, "section", "gate.size"),
        sizes=sizes,
        aliases=aliases,
        limits=limits,
        generated=_texts(size, "generated", "gate.size"),
        marks=marks,
        approval_mark=approval_mark,
        special_mark=special_mark,
        owners=owners,
        bots=frozenset(b.casefold() for b in _texts(gate, "bots", "gate")),
        tests_section=_text(tests, "section", "gate.tests"),
        tests=_texts(tests, "paths", "gate.tests"),
        snapshots=_texts(tests, "snapshots", "gate.tests"),
        skip_patterns=tuple(
            _regex(source, "gate.tests.skip_patterns")
            for source in _texts(tests, "skip_patterns", "gate.tests")
        ),
        deps_section=_text(deps, "section", "gate.dependencies"),
        install_script_mark=install_mark,
        lockfiles=tuple(lockfiles),
    )


# --- Paths ----------------------------------------------------------------------------


def _glob_regex(pattern: str) -> re.Pattern[str]:
    """`**` crosses folders, `*` and `?` stay inside one; the whole path must match."""
    out: list[str] = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            out.append(".*")
            index += 2
        elif pattern[index] == "*":
            out.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            out.append("[^/]")
            index += 1
        else:
            out.append(re.escape(pattern[index]))
            index += 1
    return re.compile("".join(out) + r"\Z", re.DOTALL)


def matches(path: str, patterns: Iterable[str]) -> bool:
    """Tell whether a repository path matches any of the globs."""
    return any(_glob_regex(pattern).match(path) for pattern in patterns)


# --- PR body --------------------------------------------------------------------------


def _folded(text: str) -> str:
    """Compare words without case or accents: «Tamano» is «Tamaño»."""
    decomposed = unicodedata.normalize("NFD", text)
    bare = "".join(char for char in decomposed if not unicodedata.combining(char))
    return bare.casefold().strip()


def _without_fences(body: str) -> str:
    """Drop fenced code blocks, so the headings inside them do not count."""
    lines: list[str] = []
    fence = ""
    for line in body.split("\n"):
        match = FENCE.match(line)
        if fence:
            if (
                match
                and match.group(1).startswith(fence)
                and not line[match.end() :].strip()
            ):
                fence = ""
            continue
        if match:
            fence = match.group(1)
            continue
        lines.append(line)
    return "\n".join(lines)


def section_text(body: str, name: str) -> str:
    """The content of the first level 1 to 3 heading with that name, or "".

    It runs until the next heading of its level or above; text after a colon in the
    heading is content, and HTML comments (template hints) are not.
    """
    text = _without_fences(HTML_COMMENT.sub("", unicodedata.normalize("NFC", body)))
    headings = list(HEADING.finditer(text))
    for index, heading in enumerate(headings):
        title, _, inline = heading.group(2).partition(":")
        if _folded(title) != _folded(name):
            continue
        level = len(heading.group(1))
        end = next(
            (h.start() for h in headings[index + 1 :] if len(h.group(1)) <= level),
            len(text),
        )
        content = f"{inline}\n{text[heading.end() : end]}".strip()
        if content:
            return content
    return ""


@dataclass(frozen=True, slots=True)
class Declared:
    size: str | None
    marks: frozenset[str]


def declared(body: str, config: Config) -> Declared:
    """The size and marks the size section names; the first size word is the size."""
    words = [
        _folded(word) for word in WORD.findall(section_text(body, config.size_section))
    ]
    sizes = {_folded(size): size for size in config.sizes}
    aliases = {_folded(word): target for word, target in config.aliases.items()}
    size = next(
        (
            sizes.get(word) or aliases[word]
            for word in words
            if word in sizes or word in aliases
        ),
        None,
    )
    marks = frozenset(m.name for m in config.marks if _folded(m.name) in words)
    return Declared(size=size, marks=marks)


def normalized_package(name: str) -> str:
    """One spelling per package, for npm and Python names alike."""
    return PEP503.sub("-", name).casefold()


def declared_packages(body: str, config: Config) -> frozenset[str]:
    """The packages the dependencies section names, without versions."""
    names: set[str] = set()
    for token in PACKAGE_TOKEN.findall(section_text(body, config.deps_section)):
        bare = token
        at = token.rfind("@")
        if at > 0:
            bare = token[:at]
        names.add(normalized_package(bare))
    return frozenset(names)


# --- Diff facts -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FileChange:
    path: str
    # git's status letter: A added, M modified, D deleted, T type changed.
    status: str
    added: int
    deleted: int
    # Added and removed lines, for the content rules and the skip patterns.
    added_lines: tuple[str, ...] = ()
    removed_lines: tuple[str, ...] = ()
    # git's modes at the head and at the base: 120000 a symlink, 160000 a submodule.
    mode: str = "100644"
    old_mode: str = "100644"
    # Whether git sees binary content: line rules cannot read it.
    binary: bool = False
    # The whole file at the merge base and at the head (None where it does not exist),
    # read only for the file and keys rules.
    texts: tuple[str | None, str | None] = (None, None)


@dataclass(frozen=True, slots=True)
class Review:
    login: str
    state: str
    commit: str


@dataclass(frozen=True, slots=True)
class PullRequest:
    body: str
    author: str
    head: str
    changes: tuple[FileChange, ...]
    # Lockfile path → (text at the merge base or None, text at the head or None).
    lockfiles: Mapping[str, tuple[str | None, str | None]] = field(
        default_factory=lambda: {}
    )
    # The branch the PR goes into and the repository's default branch: the check sits
    # on the head commit, so only a PR into the default branch may make it green.
    base_ref: str = ""
    default_branch: str = ""
    # The author name of every commit between the merge base and the head.
    commit_authors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Verdict:
    errors: tuple[str, ...]
    size: str
    lines: int
    files: int
    marks: frozenset[str]


# --- Lockfiles ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Package:
    version: str
    # Where it comes from: a registry, or a git, URL or tarball source.
    source: str
    # The hash the lockfile pins for this version.
    digest: str
    # Whether installing it runs the package's own code (a build or install script).
    runs_code: bool
    # The hosts its files are downloaded from.
    hosts: frozenset[str] = frozenset()


Packages = dict[str, set[Package]]


def _hosts(entry: Mapping[str, Any]) -> frozenset[str]:
    """The hosts of the files a uv.lock entry pins (its sdist and wheels)."""
    files = [entry.get("sdist"), *cast("list[object]", entry.get("wheels") or [])]
    urls = [
        str(cast("Mapping[str, object]", item).get("url", ""))
        for item in files
        if isinstance(item, dict)
    ]
    return frozenset(urllib.parse.urlsplit(url).hostname or url for url in urls if url)


def _lock_toml(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise LockfileError(f"uv lockfile: invalid TOML ({error}).") from error


def _uv_packages(text: str) -> Packages:
    """Registry, git and URL packages of a uv.lock; workspace members are own code.

    A registry package with no wheel is built from its sdist; git, URL, path and
    directory sources are built or installed from what they point at: either runs code
    the registry never vetted. One name may resolve to several versions (a fork by
    markers), so each name holds a set. The digest covers every file the entry pins.
    """
    packages: Packages = {}
    raw = cast("list[object]", _lock_toml(text).get("package", []))
    for item in raw:
        if not isinstance(item, dict):
            continue
        entry = cast("Mapping[str, Any]", item)
        source = cast("Mapping[str, object]", entry.get("source") or {})
        if not any(key in source for key in UV_SOURCES):
            continue
        wheels = cast("list[object]", entry.get("wheels") or [])
        name = normalized_package(str(entry.get("name", "")))
        packages.setdefault(name, set()).add(
            Package(
                version=str(entry.get("version", "")),
                source=json.dumps(dict(source), sort_keys=True),
                digest=json.dumps(
                    [entry.get("sdist"), wheels], sort_keys=True, default=str
                ),
                runs_code="registry" not in source or not wheels,
                hosts=_hosts(entry),
            )
        )
    return packages


_PNPM_KEY = re.compile(r"""^(['"]?)(?P<key>[^'"\s].*?)\1:\s*$""")
_PNPM_SECTION = re.compile(r"""^(['"]?)packages\1\s*:(?P<rest>.*)$""")
# What pnpm writes at the top level: a document start or a plain mapping key.
_PNPM_TOP = re.compile(r"""^(---\s*$|(['"]?)[A-Za-z][\w-]*\2\s*:)""")
_PNPM_RESOLUTION = re.compile(r"^resolution: \{(?P<value>.*)\}\s*$")
_PNPM_REGISTRY = re.compile(r"^integrity: (?P<digest>sha\d+-[A-Za-z0-9+/]+=*)$")
# The subset of YAML pnpm writes, one line at a time: `key:`, `key: value` or
# `- value`, where a value is a quoted string, a plain scalar or a flow collection that
# closes on its own line. Within it, every line means what it looks like: no comment,
# block scalar, multi-line string, anchor, alias, tag or complex key can change what
# a line belongs to.
_SQ = r"'(?:[^']|'')*'"
_DQ = r'"(?:[^"\\]|\\.)*"'
_FLOW = rf"""(?:[^{{}}\[\]'"]|{_SQ}|{_DQ})*"""
_PLAIN_KEY = r"""[^\s'"#&*!|>{}\[\],%@`?:-][^:#'"]*?"""
_PLAIN_VALUE = r"""[^\s'"#&*!|>{}\[\],%@`?-](?:[^#:]|:(?!\s))*?"""
_VALUE = rf"(?:{_SQ}|{_DQ}|\{{{_FLOW}\}}|\[{_FLOW}\]|{_PLAIN_VALUE})"
# Keys are quoted without escapes, so the key the gate reads is the key YAML reads.
_PNPM_LINE = re.compile(
    rf"""^(?:(?:'[^']*'|"[^"\\]*"|{_PLAIN_KEY}):(?: {_VALUE})?|- {_VALUE})\s*$"""
)
# Characters some readers take for a line break (a lone CR, NEL, the Unicode line and
# paragraph separators) or that pnpm never writes: the gate and YAML would split the
# file into different lines.
_PNPM_FORBIDDEN = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85\u2028\u2029\ufeff]|\r(?!\n)"
)


def _pnpm_lines(text: str) -> list[str]:
    """The lockfile's lines, split as the shape check splits them."""
    return [line.removesuffix("\r") for line in text.split("\n")]


def _pnpm_shape_errors(text: str) -> str | None:
    """The first line outside the subset of YAML pnpm writes, or None."""
    odd = _PNPM_FORBIDDEN.search(text)
    if odd:
        return f"character {odd.group()!r} at offset {odd.start()}"
    for number, line in enumerate(_pnpm_lines(text), start=1):
        if not line.strip() or line == "---":
            continue
        content = line.lstrip(" ")
        if content.startswith("\t") or not _PNPM_LINE.match(content):
            return f"line {number}: {line!r}"
    return None


def _pnpm_packages(text: str) -> Packages:
    """Entries of the `packages:` sections of a pnpm lockfile (v9), read line by line.

    A resolution with only an integrity hash comes from the registry; any other (a
    tarball, git, a folder, or one written in another style) is its own source and runs
    code the registry never vetted. `requiresBuild: true` marks an install script where
    the lockfile records it, but v9 lockfiles record none: pnpm v10 and later run no
    install script its configuration does not allow, so the files that configure it
    belong among the paths of the install-script mark. It reads the shape pnpm writes
    and nothing else: a top-level line pnpm would not write (a comment, a complex key,
    an anchor, a directive) or an entry it cannot place fails, rather than guess at
    YAML a full parser would read differently.
    """
    odd = _pnpm_shape_errors(text)
    if odd:
        raise LockfileError(f"pnpm lockfile: a line pnpm does not write ({odd}).")
    # Every entry on its own, even when two spell one normalized name.
    entries: list[tuple[str, str, dict[str, str | bool]]] = []
    current: dict[str, str | bool] | None = None
    inside = False
    # The keys' indentation, from each section's first entry: pnpm accepts any.
    indent: int | None = None
    # The indentation of the current entry's own fields: deeper lines belong to them.
    fields: int | None = None
    for line in _pnpm_lines(text):
        if line and not line[0].isspace():
            if not _PNPM_TOP.match(line):
                raise LockfileError(
                    f"pnpm lockfile: a top-level line pnpm does not write: {line!r}"
                )
            section = _PNPM_SECTION.match(line.rstrip())
            if section and section.group("rest").strip():
                raise LockfileError(
                    "pnpm lockfile: a `packages:` section in flow style."
                )
            inside = section is not None
            current = None
            # Each YAML document, and each section, sets its own indentation.
            indent = None
            fields = None
            continue
        if not inside or not line.strip():
            continue
        depth = len(line) - len(line.lstrip(" "))
        if indent is None:
            indent = depth
        content = line.strip()
        if depth > indent and fields is None:
            fields = depth
        key = _PNPM_KEY.match(content) if depth == indent else None
        resolution = _PNPM_RESOLUTION.match(content) if depth == fields else None
        if depth < indent:
            raise LockfileError(
                f"pnpm lockfile: an unexpected line in packages: {line!r}"
            )
        if depth == indent and not key:
            raise LockfileError(f"pnpm lockfile: an entry it cannot read: {line!r}")
        if key:
            spec = key.group("key")
            at = spec.rfind("@")
            name, version = (spec[:at], spec[at + 1 :]) if at > 0 else (spec, "")
            current = {"source": "unread", "digest": "", "runs_code": False}
            entries.append((normalized_package(name), version, current))
            fields = None
        elif current is not None and resolution:
            if current["source"] != "unread":
                raise LockfileError(f"pnpm lockfile: a second resolution: {line!r}")
            value = resolution.group("value").strip()
            registry = _PNPM_REGISTRY.match(value)
            current["source"] = "registry" if registry else value
            current["digest"] = registry.group("digest") if registry else value
        elif current is not None and content == "requiresBuild: true":
            current["runs_code"] = True
    packages: Packages = {}
    for name, version, facts in entries:
        packages.setdefault(name, set()).add(
            Package(
                version=version,
                source=str(facts["source"]),
                digest=str(facts["digest"]),
                runs_code=bool(facts["runs_code"]) or facts["source"] != "registry",
            )
        )
    return packages


def _lock_options(text: str | None, lock_format: str) -> str:
    """The settings that decide how a lockfile resolves (uv's `[options]`)."""
    if text is None or lock_format != "uv":
        return ""
    return json.dumps(_lock_toml(text).get("options", {}), sort_keys=True, default=str)


def _lock_packages(text: str | None, lock_format: str) -> Packages:
    if text is None:
        return {}
    if lock_format == "uv":
        return _uv_packages(text)
    return _pnpm_packages(text)


@dataclass(frozen=True, slots=True)
class DependencyFacts:
    new: tuple[str, ...]
    # New or changed packages that run code on install, and packages whose source or
    # pinned hash changed without a new version: each raises the install-script mark.
    runs_code: tuple[str, ...]
    resolved_elsewhere: tuple[str, ...]


def dependency_facts(pr: PullRequest, config: Config) -> DependencyFacts:
    """Packages new to a lockfile, and the resolutions that need the owner."""
    new: set[str] = set()
    runs_code: set[str] = set()
    elsewhere: set[str] = set()
    for lockfile in config.lockfiles:
        before_text, after_text = pr.lockfiles.get(lockfile.path, (None, None))
        if before_text == after_text:
            continue
        before = _lock_packages(before_text, lockfile.format)
        after = _lock_packages(after_text, lockfile.format)
        if _lock_options(before_text, lockfile.format) != _lock_options(
            after_text, lockfile.format
        ):
            elsewhere.add(f"{lockfile.path} options")
        # Every host the base already downloads from; a new one needs the owner.
        known_hosts = {
            host for olds in before.values() for p in olds for host in p.hosts
        }
        for name, resolved in after.items():
            old = before.get(name, set())
            if not old:
                new.add(name)
            if any(package.runs_code for package in resolved - old):
                runs_code.add(name)
            if any(package.hosts - known_hosts for package in resolved - old):
                elsewhere.add(name)
            old_sources = {package.source for package in old}
            old_pins = {(p.version, p.source): p.digest for p in old}
            if old and any(
                package.source not in old_sources
                or old_pins.get((package.version, package.source), package.digest)
                != package.digest
                for package in resolved
            ):
                elsewhere.add(name)
    return DependencyFacts(
        new=tuple(sorted(new)),
        runs_code=tuple(sorted(runs_code)),
        resolved_elsewhere=tuple(sorted(elsewhere)),
    )


# --- Rules ----------------------------------------------------------------------------


def _listing(items: Sequence[str]) -> str:
    """The first items, with control characters escaped: a line break in a path could
    start a workflow command in the log."""
    shown = [CONTROL_CHARACTER.sub(lambda m: repr(m.group())[1:-1], i) for i in items]
    return ", ".join(shown[:SHOWN]) + (" …" if len(items) > SHOWN else "")


def measured_size(pr: PullRequest, config: Config) -> tuple[str, int, int]:
    """The smallest size whose limits hold, with the lines and files it counted."""
    excluded = (*config.generated, *(lock.path for lock in config.lockfiles))
    counted = [change for change in pr.changes if not matches(change.path, excluded)]
    lines = sum(change.added + change.deleted for change in counted)
    files = len(counted)
    for size in config.sizes[:-1]:
        limit = config.limits.get(size)
        if limit is None:
            continue
        if (limit.lines is None or lines <= limit.lines) and (
            limit.files is None or files <= limit.files
        ):
            return size, lines, files
    return config.sizes[-1], lines, files


_MISSING = object()


def _parsed(text: str, file_format: str) -> object:
    if file_format == "json":
        return cast("object", json.loads(text))
    return tomllib.loads(text)


def _subtree(document: object, dotted: str) -> object:
    node = document
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return _MISSING
        node = cast("dict[str, object]", node)[part]
    return node


def _remove(tree: object, path: Sequence[str]) -> None:
    """Remove the key at `path`, and the tables that only it kept from being empty.

    Only those: an empty table the file writes itself (`[tool.ruff]`) still counts,
    since its presence alone can change what a tool reads.
    """
    if not isinstance(tree, dict) or not path:
        return
    table = cast("dict[str, object]", tree)
    head, *rest = path
    if not rest:
        table.pop(head, None)
        return
    child = table.get(head)
    if isinstance(child, dict) and child:
        _remove(child, rest)
        if not child:
            table.pop(head)


def _without(node: object, key: str, ignore: Sequence[str]) -> str:
    """The subtree at `key` as canonical JSON, the ignored keys under it removed and
    a missing subtree read as an empty table."""
    tree = {} if node is _MISSING else json.loads(json.dumps(node, default=str))
    for dotted in ignore:
        if dotted.startswith(f"{key}."):
            _remove(tree, dotted.removeprefix(f"{key}.").split("."))
    return json.dumps(tree, sort_keys=True)


def _keys_differ(rule: ContentRule, texts: tuple[str | None, str | None]) -> bool:
    """Whether any of the rule's keys differs between base and head, or one side does
    not parse: a file the gate cannot read raises the mark."""
    documents: list[object] = []
    for text in texts:
        if text is None:
            documents.append({})
            continue
        try:
            documents.append(_parsed(text, rule.format))
        except ValueError:  # TOMLDecodeError is a ValueError
            return True
    before, after = documents
    return any(
        _without(_subtree(before, key), key, rule.ignore)
        != _without(_subtree(after, key), key, rule.ignore)
        for key in rule.keys
    )


def rule_hits(rule: ContentRule, change: FileChange) -> bool:
    """Whether a content rule flags this change, as its scope reads the file."""
    if rule.scope == "keys":
        return _keys_differ(rule, change.texts)
    assert rule.pattern is not None  # noqa: S101 - load_config sets it for line rules
    pattern = rule.pattern
    lines = (*change.added_lines, *change.removed_lines)
    return any(pattern.search(line) for line in lines)


def raised_marks(
    pr: PullRequest, config: Config, deps: DependencyFacts
) -> dict[str, list[str]]:
    """Each mark the diff raises, with what raised it (paths or packages)."""
    raised: dict[str, list[str]] = {}
    for mark in config.marks:
        reasons: list[str] = []
        for change in pr.changes:
            if matches(change.path, mark.paths):
                reasons.append(change.path)
                continue
            special = {change.mode, change.old_mode} & set(SPECIAL_MODES)
            if mark.name == config.special_mark and special:
                reasons.append(f"{change.path} (symlink or submodule)")
                continue
            ruled = [rule for rule in mark.content if matches(change.path, rule.paths)]
            if ruled and change.binary:
                # Content the rules cannot read raises the mark: fail closed.
                reasons.append(f"{change.path} (binary content)")
            elif any(rule_hits(rule, change) for rule in ruled):
                reasons.append(f"{change.path} (content)")
        if mark.name == config.install_script_mark:
            reasons.extend(f"{name} (install script)" for name in deps.runs_code)
            reasons.extend(
                f"{name} (source or hash changed)" for name in deps.resolved_elsewhere
            )
        if reasons:
            raised[mark.name] = reasons
    return raised


def approved_by_owner(reviews: Sequence[Review], head: str, config: Config) -> bool:
    """Whether an owner's last decisive review on the head commit approves it."""
    last: dict[str, str] = {}
    for review in reviews:
        login = review.login.casefold()
        if (
            login in config.owners
            and review.commit == head
            and review.state in REVIEW_STATES
        ):
            last[login] = review.state
    return any(state == "APPROVED" for state in last.values())


def test_errors(pr: PullRequest, config: Config) -> list[str]:
    """Existing tests changed or deleted, and skips or focuses added, not listed."""
    listed = {
        token.rstrip(":.")
        for token in LIST_SEPARATOR.split(section_text(pr.body, config.tests_section))
    }
    changed: list[str] = []
    skipped: list[str] = []
    for change in pr.changes:
        if change.path in listed:
            continue
        is_test = matches(change.path, config.tests)
        if change.status != "A" and (is_test or matches(change.path, config.snapshots)):
            changed.append(change.path)
        elif is_test and any(
            pattern.search(line)
            for line in change.added_lines
            for pattern in config.skip_patterns
        ):
            skipped.append(change.path)
    errors: list[str] = []
    if changed:
        errors.append(
            f"Existing tests or snapshots changed or deleted ({_listing(changed)}): "
            f"list each one in «{config.tests_section}», with why its behaviour "
            "changes."
        )
    if skipped:
        errors.append(
            f"A test is skipped or focused ({_listing(skipped)}): list the file in "
            f"«{config.tests_section}», with why."
        )
    return errors


def check(
    pr: PullRequest, config: Config, reviews: Callable[[], Sequence[Review]]
) -> Verdict:
    """Judge the PR; `reviews` is called only when the approval mark is raised."""
    errors: list[str] = []
    if not pr.default_branch or pr.base_ref != pr.default_branch:
        default = pr.default_branch or "(unknown)"
        errors.append(
            f"The PR goes into {pr.base_ref or 'an unknown branch'}, not into the "
            f"default branch {default}: the gate only passes PRs into it. Point a "
            "stacked PR at the default branch once the one below merges."
        )
    odd = sorted(
        change.path for change in pr.changes if CONTROL_CHARACTER.search(change.path)
    )
    if odd:
        errors.append(
            f"Paths with control characters ({_listing(odd)}): rename them, the gate "
            "does not judge them."
        )
    deps = dependency_facts(pr, config)
    size, lines, files = measured_size(pr, config)
    raised = raised_marks(pr, config, deps)
    # A bot's PR only while every commit in it is the bot's too: anyone who pushes to
    # its branch makes it an ordinary PR.
    is_bot = (
        pr.author.casefold() in config.bots
        and bool(pr.commit_authors)
        and all(author.casefold() in config.bots for author in pr.commit_authors)
    )

    stated = declared(pr.body, config)
    for name, reasons in raised.items():
        if name not in stated.marks:
            errors.append(
                f"{_listing(reasons)} make the PR «{name}»: declare it in "
                f"«{config.size_section}»."
            )
    if not is_bot:
        # No declared size claims the smallest one, as a PR with no size section does.
        claimed = stated.size or config.sizes[0]
        if config.sizes.index(size) > config.sizes.index(claimed):
            errors.append(
                f"The diff is {size} ({lines} lines in {files} files, lockfiles and "
                f"generated files aside) but «{config.size_section}» declares "
                f"{stated.size or 'nothing'}: declare {size} or split the PR."
            )
        missing = sorted(set(deps.new) - declared_packages(pr.body, config))
        if missing:
            errors.append(
                f"New dependencies ({_listing(missing)}): name each one in "
                f"«{config.deps_section}»."
            )

    errors.extend(test_errors(pr, config))

    owners = ", ".join(sorted(config.owners))
    approved = False
    if config.approval_mark in raised:
        try:
            approved = approved_by_owner(reviews(), pr.head, config)
        except ApiError as error:
            errors.append(f"Could not read the PR's reviews: {error}")
    if config.approval_mark in raised and not approved:
        errors.append(
            f"The PR is «{config.approval_mark}»: it needs a review APPROVED on its "
            f"head commit {pr.head[:12]} by an owner ({owners}). "
            "A push after the approval needs a new one; after approving, add any label "
            "to run the gate again."
        )
    return Verdict(
        errors=tuple(errors),
        size=size,
        lines=lines,
        files=files,
        marks=frozenset(raised),
    )


# --- Git and GitHub -------------------------------------------------------------------


def _git(*args: str) -> bytes:
    """Run git in the current directory without external diff or text conversion."""
    executable = shutil.which("git")
    if executable is None:
        raise GitError("git is not on PATH.")
    result = subprocess.run(  # noqa: S603 - git resolved on PATH, arguments built here
        [executable, "-c", "core.quotePath=false", "--no-pager", *args],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        error = result.stderr.decode("utf-8", "replace").strip()
        raise GitError(f"git {args[0]}: {error}")
    return result.stdout


def _blob(commit: str, path: str) -> str | None:
    try:
        return _git("cat-file", "blob", f"{commit}:{path}").decode("utf-8", "replace")
    except GitError:
        return None


def _changed_lines(
    base: str, head: str, path: str
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    # --text: a NUL byte would make git call the file binary and show no lines.
    diff = _git(
        "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color", "-U0",
        "--text", base, head, "--", f":(literal){path}",
    ).decode("utf-8", "replace")  # fmt: skip
    added: list[str] = []
    removed: list[str] = []
    in_hunk = False
    for line in diff.split("\n"):
        if line.startswith("@@"):
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])
    return tuple(added), tuple(removed)


def read_changes(base: str, head: str, config: Config) -> tuple[FileChange, ...]:
    """Every file the PR changes against the merge base, both ends of a move apart."""
    common = ("--no-ext-diff", "--no-textconv", "--no-renames", "-z", base, head)
    # `:old new oldsha newsha S` then the path: the status letter and both modes.
    raw = _utf8(_git("diff", "--raw", *common)).split("\0")
    letters: dict[str, str] = {}
    modes: dict[str, tuple[str, str]] = {}
    for i in range(0, len(raw) - 1, 2):
        fields = raw[i].split()
        if len(fields) < 5:
            continue
        old_mode, new_mode, letter = fields[0].lstrip(":"), fields[1], fields[4][:1]
        letters[raw[i + 1]] = letter
        modes[raw[i + 1]] = (old_mode, new_mode)
    numstat = _utf8(_git("diff", "--numstat", *common)).split("\0")
    rules = [rule for mark in config.marks for rule in mark.content]
    line_paths = [p for rule in rules if rule.scope == "lines" for p in rule.paths]
    file_paths = [p for rule in rules if rule.scope != "lines" for p in rule.paths]
    changes: list[FileChange] = []
    for entry in numstat:
        if not entry:
            continue
        added, deleted, path = entry.split("\t", 2)
        # numstat gives `-` for a binary file even with --text; its patch, with --text,
        # still has lines, which then count for the size.
        binary = not added.isdigit()
        lines: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())
        if binary or matches(path, (*config.tests, *line_paths)):
            lines = _changed_lines(base, head, path)
        texts: tuple[str | None, str | None] = (None, None)
        if matches(path, file_paths):
            texts = (_blob(base, path), _blob(head, path))
        old_mode, new_mode = modes.get(path, ("100644", "100644"))
        changes.append(
            FileChange(
                path=path,
                status=letters.get(path, "M"),
                added=len(lines[0]) if binary else int(added),
                deleted=len(lines[1]) if binary else int(deleted),
                added_lines=lines[0],
                removed_lines=lines[1],
                mode=new_mode,
                old_mode=old_mode,
                binary=binary,
                texts=texts,
            )
        )
    return tuple(changes)


def _utf8(raw: bytes) -> str:
    """git's output as text; a path that is not UTF-8 fails the gate, with a reason."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise GitError(f"a changed path is not UTF-8 ({error}).") from error


def _get(url: str, token: str) -> object:
    request = urllib.request.Request(  # noqa: S310 - the URL is GitHub's API, https
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:  # noqa: S310
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as error:
        raise ApiError(f"GET {url}: {error}") from error


def fetch_reviews(api: str, repo: str, number: int, token: str) -> list[Review]:
    """Every review of the PR, oldest first, through all the pages."""
    reviews: list[Review] = []
    page = 1
    while True:
        query = f"per_page={PAGE_SIZE}&page={page}"
        url = f"{api}/repos/{repo}/pulls/{number}/reviews?{query}"
        items = _get(url, token)
        if not isinstance(items, list):
            raise ApiError(f"GET {url}: not a list.")
        for item in cast("list[Mapping[str, Any]]", items):
            user = cast("Mapping[str, Any]", item.get("user") or {})
            reviews.append(
                Review(
                    login=str(user.get("login", "")),
                    state=str(item.get("state", "")),
                    commit=str(item.get("commit_id", "")),
                )
            )
        if len(items) < PAGE_SIZE:
            return reviews
        page += 1


def summary(verdict: Verdict) -> str:
    """The verdict in Markdown, for the log and the step summary."""
    marks = ", ".join(sorted(verdict.marks)) or "none"
    lines = [
        f"Measured size: **{verdict.size}** ({verdict.lines} lines in "
        f"{verdict.files} files, lockfiles and generated files aside). Marks: {marks}.",
        "",
    ]
    if verdict.errors:
        lines += [f"- ❌ {error}" for error in verdict.errors]
    else:
        lines.append("✅ The PR's body declares what its diff does.")
    return "\n".join(lines) + "\n"


def escaped(message: str) -> str:
    """Escape a workflow command message: a path may hold a newline."""
    return message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="agent_gate.py")
    parser.add_argument("config", type=Path, help="the trusted TOML with [gate]")
    args = parser.parse_args(argv[1:])
    event = cast(
        "Mapping[str, Any]",
        json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8")),
    )
    pull = cast("Mapping[str, Any]", event["pull_request"])
    head = str(pull["head"]["sha"])
    base_tip = str(pull["base"]["sha"])
    token = os.environ.get("GITHUB_TOKEN", "")
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    try:
        config = load_config(Path(args.config).read_text(encoding="utf-8"))
        base = _git("merge-base", base_tip, head).decode().strip()
        changes = read_changes(base, head, config)
        locks = {
            lock.path: (_blob(base, lock.path), _blob(head, lock.path))
            for lock in config.lockfiles
            if any(change.path == lock.path for change in changes)
        }
        authors = _utf8(_git("log", "--format=%an%x00", f"{base}..{head}"))
        repository = cast("Mapping[str, Any]", event.get("repository") or {})
        pr = PullRequest(
            body=str(pull.get("body") or ""),
            author=str(pull["user"]["login"]),
            head=head,
            changes=changes,
            lockfiles=locks,
            base_ref=str(pull["base"].get("ref") or ""),
            default_branch=str(repository.get("default_branch") or ""),
            commit_authors=tuple(
                name.strip() for name in authors.split("\0") if name.strip()
            ),
        )
        verdict = check(
            pr, config, lambda: fetch_reviews(api, repo, int(pull["number"]), token)
        )
    except GateError as error:
        verdict = Verdict(
            errors=(f"The gate could not judge the PR: {error}",),
            size="unknown",
            lines=0,
            files=0,
            marks=frozenset(),
        )
    text = summary(verdict)
    # `-I` ignores PYTHONUTF8, and the summary holds non-ASCII marks.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(text)
    for error in verdict.errors:
        sys.stdout.write(f"::error title=gate::{escaped(error)}\n")
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with Path(step_summary).open("a", encoding="utf-8") as handle:
            handle.write(f"### gate\n\n{text}")
    return 1 if verdict.errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
