"""Every file a check's tool reads its settings from is a control (TWO-97).

pytest, coverage and import-linter read other files before pyproject.toml, ruff a
ruff.toml in any folder, and so on: a file a PR adds by one of those names changes
what the check runs. The `control` mark of .claude/team.toml, which another test keeps
equal to .github/CODEOWNERS, has to name every one of them, and the files that change
what a check sees without configuring it (a virtual environment's marker, a stub,
bytecode). pytest's, coverage's and import-linter's names come from the installed
libraries, so an upgrade that adds one fails here. The rest are written out, read from
the binaries and bundles at the versions in the comments: a tool upgrade means reading
them again.
"""

import re
import tomllib
from collections.abc import Callable, Iterable
from pathlib import Path

import pytest
from _pytest.config.findpaths import CONFIG_LOADERS_BY_NAME
from agent_gate import Config, load_config, matches
from coverage.config import config_files_to_try
from importlinter.adapters.user_options import (
    IniFileUserOptionReader,
    TomlFileUserOptionReader,
)

ROOT = Path(__file__).resolve().parents[2]

# The repository folders a name can sit in: the root, a front package and a src/
# folder, which the workspace's editable installs put on sys.path.
FOLDERS = ("", "apps/web/", "packages/domain/src/")

# Controls by path at the root only; in any other folder the gate compares these keys.
BY_CONTENT = {"pyproject.toml": {"tool"}, "package.json": {"pnpm", "postcss"}}

# Names that a tool reads at the root only, as the list does.
AT_ROOT = {"typings/twochi_domain/errors.py"}

_JS = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")


def _coverage() -> Iterable[str]:
    return (name for name, _, _ in config_files_to_try(True))


def _import_linter() -> Iterable[str]:
    return (
        *IniFileUserOptionReader.potential_config_filenames,
        *TomlFileUserOptionReader.potential_config_filenames,
    )


def _postcss() -> Iterable[str]:
    # postcss-load-config's search places, bundled in Vite 8.3.8; Vite loads them as
    # soon as its CSS plugin starts, under Vitest too.
    return (
        ".postcssrc",
        *(f".postcssrc{ext}" for ext in (".json", ".yaml", ".yml", *_JS)),
        *(f"postcss.config{ext}" for ext in _JS),
    )


TOOLS: dict[str, Callable[[], Iterable[str]]] = {
    "pytest": lambda: CONFIG_LOADERS_BY_NAME,
    "coverage": _coverage,
    "import-linter": _import_linter,
    # ruff 0.17.5, in every folder.
    "ruff": lambda: ("ruff.toml", ".ruff.toml", "pyproject.toml"),
    # pyright 1.1.414, and the stubs it checks against: next to a module, or in
    # typings/, its default stubPath.
    "pyright": lambda: (
        "pyrightconfig.json",
        "pyproject.toml",
        "care.pyi",
        "typings/twochi_domain/errors.pyi",
        "typings/twochi_domain/errors.py",
    ),
    # A folder that looks like a virtual environment: pytest 9.2.0 (_in_venv) and
    # pyright's SourceEnumerator skip it whole.
    "virtualenv": lambda: (
        "pyvenv.cfg",
        "conda-meta/history",
        "bin/activate",
        "Scripts/activate",
    ),
    # The site module imports them from any folder on sys.path, as a module, a
    # package or bytecode alone; and bytecode whose hash goes unchecked runs instead
    # of its source.
    "python": lambda: (
        "sitecustomize.py",
        "sitecustomize.pyc",
        "sitecustomize/__init__.py",
        "usercustomize.py",
        "usercustomize.pyc",
        "usercustomize/__init__.py",
        "__pycache__/care.cpython-314.pyc",
    ),
    # ESLint 10.15.0: config-loader.js, and suppressions-service.js, which the CLI
    # applies whenever the file exists.
    "eslint": lambda: (
        *(f"eslint.config{ext}" for ext in _JS),
        "eslint-suppressions.json",
    ),
    # Vite 8.3.8: its configuration, the .env files of every mode (Vitest's is
    # `test`) and PostCSS's.
    "vite": lambda: (
        *(f"vite.config{ext}" for ext in _JS),
        ".env",
        ".env.local",
        ".env.test",
        ".env.test.local",
        *_postcss(),
    ),
    # Vitest 5.1.1.
    "vitest": lambda: tuple(
        f"{name}{ext}" for name in ("vitest.config", "vite.config") for ext in _JS
    ),
    # tsc reads tsconfig.json; the project service of typescript-eslint, which the
    # lint runs, also a jsconfig.json.
    "typescript": lambda: ("tsconfig.json", "jsconfig.json"),
    # pnpm 12.21.0.
    "pnpm": lambda: (
        "pnpm-workspace.yaml",
        ".npmrc",
        ".pnpmfile.cjs",
        ".pnpmfile.mjs",
        "package.json",
    ),
}


def _config() -> Config:
    return load_config((ROOT / ".claude" / "team.toml").read_text(encoding="utf-8"))


def _uncontrolled(name: str, config: Config) -> list[str]:
    """The paths by `name` that would not raise the approval mark."""
    control = next(mark for mark in config.marks if mark.name == config.approval_mark)
    if name not in BY_CONTENT:
        folders = ("",) if name in AT_ROOT else FOLDERS
        return [
            path
            for path in (f"{f}{name}" for f in folders)
            if not matches(path, control.paths)
        ]
    nested = f"{FOLDERS[-1]}{name}"
    compared = {
        key
        for rule in control.content
        if rule.scope == "keys" and matches(nested, rule.paths)
        for key in rule.keys
    }
    missing = [] if matches(name, control.paths) else [name]
    if not BY_CONTENT[name] <= compared:
        missing.append(f"{nested} ({', '.join(sorted(BY_CONTENT[name] - compared))})")
    return missing


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_every_file_a_check_reads_its_settings_from_is_a_control(
    tool: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Coverage puts COVERAGE_RCFILE's file in place of .coveragerc.
    monkeypatch.delenv("COVERAGE_RCFILE", raising=False)
    config = _config()
    missing = [path for name in TOOLS[tool]() for path in _uncontrolled(name, config)]
    assert missing == []


# How each recipe names the file a Python check reads, so no other one takes its place.
PINS = {
    "ruff": "--config pyproject.toml",
    "pyright": "--project pyproject.toml",
    "lint-imports": "--config pyproject.toml",
    "pytest": "-c pyproject.toml",
}


def test_the_recipes_name_the_configuration_of_every_python_check() -> None:
    justfile = (ROOT / "justfile").read_text(encoding="utf-8")
    runs = re.findall(
        r"(?m)^\s+uv run --locked (ruff|pyright|lint-imports|pytest)\b(.*)$", justfile
    )
    assert {tool for tool, _ in runs} == set(PINS)
    for tool, args in runs:
        assert f" {PINS[tool]} " in f" {args} ", (tool, args)
        if "--cov" in args.split():
            assert "--cov-config=pyproject.toml" in args.split(), args


def test_ruff_sees_the_files_a_gitignore_would_hide() -> None:
    """ruff skips what a .gitignore or .ignore in any folder lists, versioned or not."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["tool"]["ruff"]["respect-gitignore"] is False
