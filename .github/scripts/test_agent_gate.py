import ast
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from agent_gate import (
    ApiError,
    ConfigError,
    FileChange,
    PullRequest,
    Review,
    check,
    load_config,
    main,
    matches,
    read_changes,
)

ROOT = Path(__file__).resolve().parents[2]
HEAD = "h" * 40

CONFIG_TEXT = """
[gate]
bots = ["robot[bot]"]

[gate.size]
section = "Size"
order = ["small", "medium", "large"]
aliases = { risky = "large" }
limits = { small = { lines = 10, files = 2 }, medium = { lines = 100 } }
generated = ["gen/**"]

[[gate.marks]]
name = "sensitive"
paths = ["db/**"]

[[gate.marks]]
name = "control"
paths = [".ci/**", "rules.toml"]

[[gate.marks.content]]
paths = ["db/migrations/**"]
pattern = '(?i)\\bgrant\\b'

[gate.approval]
mark = "control"
owners = ["Owner"]

[gate.tests]
section = "Changed tests"
paths = ["**/test_*.py", "**/*.test.ts"]
snapshots = ["**/__snapshots__/**"]
skip_patterns = ['@pytest\\.mark\\.skip\\b', '\\bit\\.only\\(']

[gate.dependencies]
section = "New dependencies"
install_script_mark = "control"
lockfiles = [
  { path = "uv.lock", format = "uv" },
  { path = "pnpm-lock.yaml", format = "pnpm" },
]
"""
CONFIG = load_config(CONFIG_TEXT)


def body(size: str = "small", **sections: str) -> str:
    text = f"## Size\n\n{size}\n"
    for name, content in sections.items():
        text += f"\n## {name.replace('_', ' ').capitalize()}\n\n{content}\n"
    return text


def change(
    path: str,
    *,
    status: str = "M",
    lines: int = 1,
    added: Sequence[str] = (),
    removed: Sequence[str] = (),
) -> FileChange:
    return FileChange(
        path=path,
        status=status,
        added=lines,
        deleted=0,
        added_lines=tuple(added),
        removed_lines=tuple(removed),
    )


def pr(
    *changes: FileChange,
    text: str | None = None,
    author: str = "someone",
    lockfiles: dict[str, tuple[str | None, str | None]] | None = None,
) -> PullRequest:
    return PullRequest(
        body=body() if text is None else text,
        author=author,
        head=HEAD,
        changes=changes,
        lockfiles=lockfiles or {},
    )


def no_reviews() -> list[Review]:
    return []


def owner_approves() -> list[Review]:
    return [Review(login="owner", state="APPROVED", commit=HEAD)]


def errors(
    pull: PullRequest, reviews: Callable[[], Sequence[Review]] = no_reviews
) -> tuple[str, ...]:
    return check(pull, CONFIG, reviews).errors


# --- Configuration --------------------------------------------------------------------


def test_the_projects_own_config_loads() -> None:
    config = load_config((ROOT / ".claude" / "team.toml").read_text(encoding="utf-8"))
    assert config.approval_mark == "control"
    assert config.owners


def test_codeowners_and_the_control_mark_list_the_same_paths() -> None:
    """GitHub asks for the owner's review on one list and the gate on the other."""
    config = load_config((ROOT / ".claude" / "team.toml").read_text(encoding="utf-8"))
    control = next(mark for mark in config.marks if mark.name == config.approval_mark)
    owned: set[str] = set()
    codeowners = (ROOT / ".github" / "CODEOWNERS").read_text(encoding="utf-8")
    for line in codeowners.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        path = line.split()[0]
        if path.endswith("/"):
            path += "**"
        owned.add(path.removeprefix("/"))
    assert owned == set(control.paths)


def test_config_rejects_an_approval_mark_that_is_not_a_mark() -> None:
    with pytest.raises(ConfigError, match=r"gate\.approval\.mark"):
        load_config(CONFIG_TEXT.replace('mark = "control"', 'mark = "nope"'))


def test_config_rejects_limits_on_the_largest_size() -> None:
    with pytest.raises(ConfigError, match="only sizes before the last"):
        load_config(CONFIG_TEXT.replace("medium = {", "large = {"))


def test_config_rejects_an_invalid_regex() -> None:
    with pytest.raises(ConfigError, match="invalid regular expression"):
        load_config(CONFIG_TEXT.replace("(?i)", "(?"))


def test_config_needs_owners() -> None:
    with pytest.raises(ConfigError, match="owners"):
        load_config(CONFIG_TEXT.replace('owners = ["Owner"]', "owners = []"))


def test_globs_cross_folders_only_with_double_star() -> None:
    assert matches("a/b/test_x.py", ["**/test_*.py"])
    assert matches("test_x.py", ["**/test_*.py"])
    assert not matches("a/b/c.py", ["a/*.py"])
    assert matches("a/b/c.py", ["a/**"])
    assert not matches("ab/c.py", ["a/**"])


def test_the_script_runs_on_the_runners_python_312() -> None:
    source = (ROOT / ".github" / "scripts" / "agent_gate.py").read_text(
        encoding="utf-8"
    )
    ast.parse(source, feature_version=(3, 12))


# --- Size -----------------------------------------------------------------------------


def test_a_small_diff_passes_without_declaring_anything() -> None:
    assert errors(pr(change("src/a.py", lines=5), text="")) == ()


def test_a_diff_larger_than_declared_fails() -> None:
    found = errors(pr(change("src/a.py", lines=50)))
    assert any("The diff is medium (50 lines in 1 files" in e for e in found)


def test_too_many_files_raise_the_size() -> None:
    changes = [change(f"src/{n}.py") for n in range(3)]
    assert any("is medium" in e for e in errors(pr(*changes)))


def test_lockfiles_and_generated_files_do_not_count() -> None:
    pull = pr(change("gen/client.ts", lines=999), change("uv.lock", lines=999))
    assert check(pull, CONFIG, no_reviews).size == "small"


def test_declaring_a_larger_size_passes() -> None:
    assert errors(pr(change("src/a.py", lines=500), text=body("large"))) == ()


def test_an_alias_declares_its_size() -> None:
    pull = pr(change("db/x.sql", lines=500), text=body("risky, sensitive"))
    assert errors(pull) == ()


def test_the_first_size_word_is_the_declared_one() -> None:
    found = errors(pr(change("src/a.py", lines=50), text=body("small, not medium")))
    assert any("declares small" in e for e in found)


def test_size_words_compare_without_accents_or_case() -> None:
    config = load_config(
        CONFIG_TEXT.replace('section = "Size"', 'section = "Tamaño"')
        .replace('"medium"', '"médium"')
        .replace("medium = {", '"médium" = {')
    )
    pull = pr(change("src/a.py", lines=50), text="## Tamano\n\nMEDIUM\n")
    assert check(pull, config, no_reviews).errors == ()


# --- Marks ----------------------------------------------------------------------------


def test_a_marked_path_needs_its_mark_declared() -> None:
    found = errors(pr(change("db/schema.sql")))
    assert found == ("db/schema.sql make the PR «sensitive»: declare it in «Size».",)
    assert errors(pr(change("db/schema.sql"), text=body("small, sensitive"))) == ()


def test_a_content_rule_raises_its_mark_on_added_or_removed_lines() -> None:
    path = "db/migrations/1.sql"
    for changed in (
        change(path, added=["GRANT select ON t TO anon;"]),
        change(path, removed=["grant x"]),
    ):
        pull = pr(changed, text=body("small, sensitive"))
        verdict = check(pull, CONFIG, owner_approves)
        assert "control" in verdict.marks


def test_content_outside_the_rule_paths_raises_nothing() -> None:
    pull = pr(change("docs/grant.md", added=["GRANT"]))
    assert check(pull, CONFIG, no_reviews).marks == frozenset()


def test_bots_skip_the_declarations() -> None:
    pull = pr(change("db/a.sql", lines=500), text="", author="Robot[bot]")
    assert errors(pull) == ()


# --- Approval -------------------------------------------------------------------------


def control_pr() -> PullRequest:
    return pr(change(".ci/main.yml"), text=body("small, control"))


def test_control_without_approval_fails() -> None:
    found = errors(control_pr())
    assert len(found) == 1
    assert "needs a review APPROVED on its head commit" in found[0]


def test_control_with_the_owners_approval_on_head_passes() -> None:
    assert errors(control_pr(), owner_approves) == ()


def test_an_approval_on_an_older_commit_does_not_count() -> None:
    def stale() -> list[Review]:
        return [Review(login="Owner", state="APPROVED", commit="old")]

    assert errors(control_pr(), stale)


def test_an_approval_by_someone_else_does_not_count() -> None:
    def other() -> list[Review]:
        return [Review(login="intruder", state="APPROVED", commit=HEAD)]

    assert errors(control_pr(), other)


def test_the_owners_last_decisive_review_wins() -> None:
    def changed_mind() -> list[Review]:
        return [
            Review(login="Owner", state="APPROVED", commit=HEAD),
            Review(login="Owner", state="COMMENTED", commit=HEAD),
            Review(login="Owner", state="CHANGES_REQUESTED", commit=HEAD),
        ]

    assert errors(control_pr(), changed_mind)


def test_reviews_that_cannot_be_read_fail_without_hiding_the_rest() -> None:
    def down() -> list[Review]:
        raise ApiError("GET reviews: HTTP Error 502")

    verdict = check(control_pr(), CONFIG, down)
    assert verdict.marks == frozenset({"control"})
    assert any("Could not read the PR's reviews" in e for e in verdict.errors)
    assert any("needs a review APPROVED" in e for e in verdict.errors)


def test_reviews_are_read_only_with_the_approval_mark() -> None:
    def explode() -> list[Review]:
        raise AssertionError("reviews read without the control mark")

    assert errors(pr(change("src/a.py")), explode) == ()


def test_bots_still_need_the_approval() -> None:
    assert errors(pr(change(".ci/a.yml"), text="", author="robot[bot]"))


# --- Existing tests -------------------------------------------------------------------


def test_new_tests_are_free() -> None:
    assert errors(pr(change("src/test_new.py", status="A"))) == ()


@pytest.mark.parametrize("status", ["M", "D"])
def test_changing_or_deleting_an_existing_test_fails_unless_listed(status: str) -> None:
    path = "src/test_old.py"
    found = errors(pr(change(path, status=status)))
    assert any("Existing tests or snapshots" in e for e in found)
    listed = body(changed_tests=f"- `{path}`: the rule changed.")
    assert errors(pr(change(path, status=status), text=listed)) == ()


def test_changing_a_snapshot_fails() -> None:
    assert errors(pr(change("web/__snapshots__/a.snap")))


def test_adding_a_skip_or_only_to_a_new_test_fails() -> None:
    for line in ("@pytest.mark.skip", "it.only('x', () => {})"):
        found = errors(pr(change("src/test_new.py", status="A", added=[line])))
        assert any("skipped or focused" in e for e in found)


# --- Dependencies ---------------------------------------------------------------------

UV_BEFORE = """
version = 1
[[package]]
name = "requests"
version = "2.0"
source = { registry = "https://pypi.org/simple" }
wheels = [{ url = "x" }]
[[package]]
name = "own-app"
version = "0.1.0"
source = { editable = "apps/own" }
"""


def uv_lock(*extra: str) -> str:
    return UV_BEFORE + "".join(extra)


NEW_WHEEL = """
[[package]]
name = "Typing_Extensions"
version = "4.0"
source = { registry = "https://pypi.org/simple" }
wheels = [{ url = "x" }]
"""
NEW_SDIST = """
[[package]]
name = "builds-on-install"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "x" }
"""


def lock_pr(before: str, after: str, text: str, path: str = "uv.lock") -> PullRequest:
    return pr(change(path), text=text, lockfiles={path: (before, after)})


def test_a_new_package_must_be_named_in_the_body() -> None:
    found = errors(lock_pr(UV_BEFORE, uv_lock(NEW_WHEEL), body()))
    assert any("New dependencies (typing-extensions)" in e for e in found)


def test_a_named_package_passes_in_any_spelling() -> None:
    text = body(new_dependencies="- `typing_extensions@4.0`: for Self.")
    assert errors(lock_pr(UV_BEFORE, uv_lock(NEW_WHEEL), text)) == ()


def test_a_package_built_from_its_sdist_is_control() -> None:
    text = body("small, control", new_dependencies="builds-on-install")
    pull = lock_pr(UV_BEFORE, uv_lock(NEW_SDIST), text)
    verdict = check(pull, CONFIG, no_reviews)
    assert "control" in verdict.marks
    assert any("needs a review APPROVED" in e for e in verdict.errors)


def test_a_version_bump_is_not_a_new_package() -> None:
    after = UV_BEFORE.replace('version = "2.0"', 'version = "2.1"')
    assert errors(lock_pr(UV_BEFORE, after, body())) == ()


PNPM_BEFORE = """lockfileVersion: '9.0'

packages:

  '@scope/kept@1.0.0':
    resolution: {integrity: sha512-a}

snapshots:

  '@scope/kept@1.0.0': {}
"""


def test_pnpm_new_packages_and_install_scripts() -> None:
    after = PNPM_BEFORE.replace(
        "\nsnapshots:",
        "  new-one@2.0.0:\n    resolution: {integrity: sha512-b}\n"
        "    requiresBuild: true\n\nsnapshots:",
    )
    pull = lock_pr(PNPM_BEFORE, after, body(), path="pnpm-lock.yaml")
    verdict = check(pull, CONFIG, no_reviews)
    assert any("New dependencies (new-one)" in e for e in verdict.errors)
    assert "control" in verdict.marks


# --- Git and the whole run ------------------------------------------------------------


def git(repo: Path, *args: str) -> str:
    executable = shutil.which("git")
    assert executable is not None
    result = subprocess.run(  # noqa: S603 - git on PATH, arguments from the test
        [executable, "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "repo"
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    (folder / "src").mkdir()
    (folder / "src" / "test_old.py").write_text("def test_a():\n    pass\n")
    (folder / "rules.toml").write_text("a = 1\n")
    git(folder, "add", ".")
    git(folder, "commit", "-q", "-m", "base")
    monkeypatch.chdir(folder)
    return folder


def test_read_changes_sees_both_ends_of_a_move_and_the_changed_lines(
    repo: Path,
) -> None:
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "mv", "src/test_old.py", "src/test_moved.py")
    (repo / "src" / "test_moved.py").write_text("def test_a():\n    assert 1\n")
    git(repo, "commit", "-qam", "move")
    head = git(repo, "rev-parse", "HEAD")
    changes = {c.path: c for c in read_changes(base, head, CONFIG)}
    assert changes["src/test_old.py"].status == "D"
    assert changes["src/test_moved.py"].status == "A"
    assert changes["src/test_moved.py"].added_lines == ("def test_a():", "    assert 1")


def run_main(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pr_body: str
) -> int:
    base = git(repo, "rev-parse", "main")
    head = git(repo, "rev-parse", "HEAD")
    event = {
        "pull_request": {
            "number": 7,
            "body": pr_body,
            "user": {"login": "someone"},
            "base": {"sha": base},
            "head": {"sha": head},
        }
    }
    (tmp_path / "event.json").write_text(json.dumps(event), encoding="utf-8")
    (tmp_path / "team.toml").write_text(CONFIG_TEXT, encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return main(["agent_gate.py", str(tmp_path / "team.toml")])


def test_main_fails_on_an_undeclared_change_to_an_existing_test(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    git(repo, "switch", "-q", "-c", "feature")
    (repo / "src" / "test_old.py").write_text("def test_a():\n    assert True\n")
    git(repo, "commit", "-qam", "weaken")
    assert run_main(repo, tmp_path, monkeypatch, body()) == 1
    assert "::error title=gate::Existing tests" in capsys.readouterr().out
    listed = body(changed_tests="src/test_old.py")
    assert run_main(repo, tmp_path, monkeypatch, listed) == 0


def test_main_judges_against_the_merge_base(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git(repo, "switch", "-q", "-c", "feature")
    (repo / "src" / "app.py").write_text("x = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "feature")
    # The base moves on after the branch: its change is not the PR's.
    git(repo, "switch", "-q", "main")
    (repo / "rules.toml").write_text("a = 2\n")
    git(repo, "commit", "-qam", "base moves")
    git(repo, "switch", "-q", "feature")
    assert run_main(repo, tmp_path, monkeypatch, body()) == 0


def test_main_fails_closed_when_git_cannot_read_the_head(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    event = {
        "pull_request": {
            "number": 7,
            "body": "",
            "user": {"login": "someone"},
            "base": {"sha": git(repo, "rev-parse", "HEAD")},
            "head": {"sha": "0" * 40},
        }
    }
    (tmp_path / "event.json").write_text(json.dumps(event), encoding="utf-8")
    (tmp_path / "team.toml").write_text(CONFIG_TEXT, encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert main(["agent_gate.py", str(tmp_path / "team.toml")]) == 1
    assert "could not judge the PR" in capsys.readouterr().out


def test_the_script_runs_isolated_with_only_the_standard_library(
    repo: Path, tmp_path: Path
) -> None:
    """As the workflow runs it: `-I`, from a folder with nothing else in it."""
    script = tmp_path / "isolated" / "agent_gate.py"
    script.parent.mkdir()
    shutil.copy(ROOT / ".github" / "scripts" / "agent_gate.py", script)
    head = git(repo, "rev-parse", "HEAD")
    event = {
        "pull_request": {
            "number": 1,
            "body": "",
            "user": {"login": "x"},
            "base": {"sha": head},
            "head": {"sha": head},
        }
    }
    (tmp_path / "event.json").write_text(json.dumps(event), encoding="utf-8")
    (tmp_path / "team.toml").write_text(CONFIG_TEXT, encoding="utf-8")
    environment = {**os.environ, "GITHUB_EVENT_PATH": str(tmp_path / "event.json")}
    environment.pop("GITHUB_STEP_SUMMARY", None)
    result = subprocess.run(  # noqa: S603 - this interpreter on a copied script
        [sys.executable, "-I", str(script), str(tmp_path / "team.toml")],
        cwd=repo,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
