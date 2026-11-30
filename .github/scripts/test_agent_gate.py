import ast
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import flujo
import pytest
from agent_gate import (
    ApiError,
    Config,
    ConfigError,
    FileChange,
    LockfileError,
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
special_files_mark = "control"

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
    mode: str = "100644",
    old_mode: str = "100644",
    binary: bool = False,
    texts: tuple[str | None, str | None] = (None, None),
) -> FileChange:
    return FileChange(
        path=path,
        status=status,
        added=lines,
        deleted=0,
        added_lines=tuple(added),
        removed_lines=tuple(removed),
        mode=mode,
        old_mode=old_mode,
        binary=binary,
        texts=texts,
    )


def pr(
    *changes: FileChange,
    text: str | None = None,
    author: str = "someone",
    lockfiles: dict[str, tuple[str | None, str | None]] | None = None,
    base_ref: str = "main",
    commit_authors: tuple[str, ...] | None = None,
) -> PullRequest:
    return PullRequest(
        body=body() if text is None else text,
        author=author,
        head=HEAD,
        changes=changes,
        lockfiles=lockfiles or {},
        base_ref=base_ref,
        default_branch="main",
        commit_authors=(author,) if commit_authors is None else commit_authors,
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
    # ADR 0021: the approval points at a mark that no diff raises.
    assert config.approval_mark == "aprobacion"
    assert config.owners


def test_only_the_gate_workflow_can_write_statuses_and_none_writes_checks() -> None:
    """Another workflow with either permission could paint `gate` green (ADR 0020)."""
    workflows = ROOT / ".github" / "workflows"
    for workflow in workflows.glob("*.y*ml"):
        text = workflow.read_text(encoding="utf-8")
        assert "checks: write" not in text, workflow.name
        assert "write-all" not in text, workflow.name
        if workflow.name != "gate.yml":
            assert "statuses: write" not in text, workflow.name


def test_the_gate_publishes_a_commit_status_and_no_check_named_gate() -> None:
    """Branch rules never saw the check runs the API made; a job named `gate` would
    make one."""
    text = (ROOT / ".github" / "workflows" / "gate.yml").read_text(encoding="utf-8")
    assert "statuses: write" in text
    assert "check-runs" not in text
    assert re.search(r"(?m)^  gate:", text) is None
    posts = re.findall(
        r'statuses/\$HEAD_SHA" \\\n\s+-f state=(\S+) -f context=gate', text
    )
    assert posts == ["pending", '"$state"']


def _gate_jobs() -> dict[str, str]:
    """Each job of gate.yml by name, with its block of text: no YAML parser in CI."""
    text = (ROOT / ".github" / "workflows" / "gate.yml").read_text(encoding="utf-8")
    jobs = text.split("\njobs:\n", 1)[1]
    blocks = re.split(r"(?m)^  ([\w-]+):\n", jobs)
    return dict(zip(blocks[1::2], blocks[2::2], strict=True))


def _steps(job: str) -> list[str]:
    return re.split(r"(?m)^      - ", job)[1:]


def test_flujo_runs_apart_from_the_jobs_that_can_write_statuses() -> None:
    """flujo.py runs where no token can set `gate`, so the status holds even if it
    stopped being a control path; the job that sets the verdict runs no file of the
    repository."""
    jobs = _gate_jobs()
    assert set(jobs) == {"judge", "flujo", "verdict"}
    writers = {name for name, job in jobs.items() if "statuses: write" in job}
    assert writers == {"judge", "verdict"}
    assert [name for name, job in jobs.items() if "flujo.py" in job] == ["flujo"]

    flujo_steps = _steps(jobs["flujo"])
    runs_flujo = [step for step in flujo_steps if "python3" in step]
    assert len(runs_flujo) == 1
    assert "token" not in runs_flujo[0].lower()

    verdict = jobs["verdict"]
    assert "needs: [judge, flujo]" in verdict
    assert re.search(r"\b(python3?|git|cat-file|bash \S|sh \S)\b", verdict) is None
    assert '[ "$FLUJO" = success ]' in verdict
    assert '[ "$AGENT_GATE" = success ]' in verdict
    assert re.search(r"-f state=pending", jobs["judge"])
    assert re.search(r'-f state="\$state"', verdict)


def test_the_control_mark_still_lists_the_gate_and_the_agents_configuration() -> None:
    """The list is no longer a CODEOWNERS file's twin (ADR 0021), but it is still what
    makes the PR «control», so the orchestrator looks at it: the gate's own files and
    the agent's configuration have to be on it."""
    config = project_config()
    control = next(mark for mark in config.marks if mark.name == "control")
    for path in (
        ".github/workflows/gate.yml",
        ".github/scripts/agent_gate.py",
        ".claude/team.toml",
        "CLAUDE.md",
        "supabase/migrations/1.sql",
        "infra/stack/main.tf",
    ):
        assert matches(path, control.paths), path


def test_no_code_owners_file_asks_the_owner_for_reviews() -> None:
    """Without the ruleset's rule it would only make GitHub ask for reviews by mail:
    ADR 0021 retired it, and a PR that brings it back is a PR to read twice."""
    for folder in (".github", "docs", "."):
        assert not (ROOT / folder / "CODEOWNERS").exists(), folder


def test_the_pr_template_has_every_section_the_checks_and_the_docs_ask_for() -> None:
    """A section the template lacks is one the author forgets: the gate's and flujo's
    sections, and «Decisiones», where the agent records what it decided (ADR 0020)."""
    config = load_config((ROOT / ".claude" / "team.toml").read_text(encoding="utf-8"))
    template = (ROOT / ".github" / "pull_request_template.md").read_text(
        encoding="utf-8"
    )
    headings = set(re.findall(r"(?m)^## (.+?)\s*$", template))
    wanted = {
        config.size_section,
        config.tests_section,
        config.deps_section,
        flujo.SIZE_SECTION,
        flujo.REVIEW_SECTION,
        *flujo.REQUIRED_SECTIONS,
        "Decisiones",
    }
    assert wanted <= headings, wanted - headings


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


def test_bots_skip_the_size_and_dependency_declarations() -> None:
    pull = pr(
        change("src/a.py", lines=500),
        change("uv.lock"),
        text="",
        author="Robot[bot]",
        lockfiles={"uv.lock": (UV_BEFORE, UV_BEFORE + NEW_WHEEL)},
    )
    assert errors(pull) == ()


def test_bots_still_need_their_marks_declared() -> None:
    """Anyone who can push to a bot's branch adds to its PR."""
    found = errors(pr(change("db/a.sql"), text="", author="robot[bot]"))
    assert any("make the PR «sensitive»" in e for e in found)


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
    pull = pr(change(".ci/a.yml"), text=body("small, control"), author="robot[bot]")
    assert any("needs a review APPROVED" in e for e in errors(pull))


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        ".claude/team.toml",
        "justfile",
        "infra/stack/api.tf",
        "supabase/migrations/20261201000100_add_x.sql",
    ],
)
def test_the_projects_control_pr_waits_for_no_review(path: str) -> None:
    """ADR 0021: «control» is still raised and declared, but no approval follows it.
    The orchestrator reads the PR and warns the person in the chat when the change is
    sensitive; GitHub holds nothing."""

    def explode() -> list[Review]:
        raise AssertionError("the gate read the reviews of a PR with no approval rule")

    declared_marks = "## Tamaño\n\ncomplejo, delicado, control\n"
    pull = pr(change(path), text=declared_marks)
    config = project_config()
    verdict = check(pull, config, explode)
    assert "control" in verdict.marks
    assert verdict.errors == ()


def test_the_projects_approval_mark_can_never_be_raised() -> None:
    """The gate needs an approval mark and an owner, so ADR 0021 points it at a mark
    with no paths and no content rules, which no diff raises."""
    config = project_config()
    mark = next(mark for mark in config.marks if mark.name == config.approval_mark)
    assert mark.paths == ()
    assert mark.content == ()
    assert config.approval_mark not in {config.special_mark, config.install_script_mark}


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


def git(repo: Path, *args: str, stdin: str | None = None) -> str:
    executable = shutil.which("git")
    assert executable is not None
    result = subprocess.run(  # noqa: S603 - git on PATH, arguments from the test
        [executable, "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=repo,
        input=stdin,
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
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pr_body: str,
    base_ref: str = "main",
) -> int:
    base = git(repo, "rev-parse", "main")
    head = git(repo, "rev-parse", "HEAD")
    event = {
        "pull_request": {
            "number": 7,
            "body": pr_body,
            "user": {"login": "someone"},
            "base": {"sha": base, "ref": base_ref},
            "head": {"sha": head},
        },
        "repository": {"default_branch": "main"},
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
            "base": {"sha": head, "ref": "main"},
            "head": {"sha": head},
        },
        "repository": {"default_branch": "main"},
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


def test_main_never_passes_a_pr_into_another_branch(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The check sits on the head commit, shared by every PR from that head."""
    git(repo, "switch", "-q", "-c", "feature")
    (repo / "src" / "app.py").write_text("x = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "feature")
    assert run_main(repo, tmp_path, monkeypatch, body()) == 0
    assert run_main(repo, tmp_path, monkeypatch, body(), base_ref="evil") == 1
    assert "not into the default branch main" in capsys.readouterr().out


def test_a_pr_with_no_known_default_branch_fails() -> None:
    pull = PullRequest(body=body(), author="x", head=HEAD, changes=(), base_ref="main")
    assert any("default branch" in e for e in check(pull, CONFIG, no_reviews).errors)


def test_a_bot_pr_with_someone_elses_commit_is_judged_like_any_other() -> None:
    pull = pr(
        change("src/a.py", lines=500),
        text="",
        author="robot[bot]",
        commit_authors=("robot[bot]", "agent[bot]"),
    )
    assert any("The diff is large" in e for e in errors(pull))


# --- Holes the reviews found ---------------------------------------------------------


@pytest.mark.parametrize(
    "added",
    [
        '[project.entry-points.pytest11]\nskip = "x.plugin"\n',
        '[build-system]\nrequires = []\nbuild-backend = "b"\nbackend-path = ["."]\n',
    ],
)
def test_code_a_pyproject_runs_on_install_or_under_tests_is_control(added: str) -> None:
    before = '[project]\nname = "x"\n'
    after = before + added
    pull = pr(change("packages/x/pyproject.toml", texts=(before, after)), text=body())
    assert "control" in check(pull, project_config(), no_reviews).marks


def project_config() -> Config:
    return load_config((ROOT / ".claude" / "team.toml").read_text(encoding="utf-8"))


def test_a_path_with_a_control_character_fails_and_still_matches_globs() -> None:
    assert matches("infra/bootstrap/x\ny.tf", ["infra/**"])
    found = errors(pr(change("src/a\nb.py")))
    assert any("Paths with control characters (src/a\\nb.py)" in e for e in found)


def test_listings_escape_control_characters() -> None:
    found = errors(pr(change("db/x\n::stop-commands::y.sql")))
    assert all("\n" not in e for e in found)


def test_a_symlink_or_submodule_is_control() -> None:
    for mode in ("120000", "160000"):
        pull = pr(change("src/link", mode=mode), text=body("small, control"))
        verdict = check(pull, CONFIG, owner_approves)
        assert "control" in verdict.marks


def test_binary_content_under_a_content_rule_raises_the_mark() -> None:
    pull = pr(change("db/migrations/1.sql", binary=True), text=body("small, sensitive"))
    assert "control" in check(pull, CONFIG, owner_approves).marks


def test_a_listed_path_must_match_exactly() -> None:
    path = "src/test_old.py"
    text = body(changed_tests=f"- `{path}.bak`: no.")
    assert errors(pr(change(path), text=text))
    text = body(changed_tests=f"- {path}: the rule changed.")
    assert errors(pr(change(path), text=text)) == ()


def test_a_new_source_for_an_existing_package_is_control() -> None:
    after = UV_BEFORE.replace(
        'source = { registry = "https://pypi.org/simple" }',
        'source = { git = "https://example.com/requests?rev=x" }',
    )
    verdict = check(
        lock_pr(UV_BEFORE, after, body("small, control")), CONFIG, no_reviews
    )
    assert "control" in verdict.marks


def test_the_same_version_with_another_hash_is_control() -> None:
    before = UV_BEFORE.replace(
        'wheels = [{ url = "x" }]',
        'sdist = { hash = "sha256:a" }\nwheels = [{ url = "x" }]',
    )
    after = before.replace("sha256:a", "sha256:b")
    verdict = check(lock_pr(before, after, body("small, control")), CONFIG, no_reviews)
    assert "control" in verdict.marks


def test_changing_uv_lock_options_is_control() -> None:
    before = '[options]\nexclude-newer = "2026-11-14T00:00:00Z"\n' + UV_BEFORE.replace(
        "version = 1\n", ""
    )
    after = before.replace("2026-11-14", "2026-11-28")
    verdict = check(lock_pr(before, after, body("small, control")), CONFIG, no_reviews)
    assert "control" in verdict.marks


def test_invalid_uv_lock_fails_the_gate_with_a_reason() -> None:
    with pytest.raises(LockfileError, match="invalid TOML"):
        check(lock_pr(UV_BEFORE, "[[package", body()), CONFIG, no_reviews)


def test_pnpm_entries_are_read_at_any_indentation() -> None:
    after = (
        "lockfileVersion: '9.0'\n\npackages:\n\n"
        "    '@scope/kept@1.0.0':\n      resolution: {integrity: sha512-a}\n\n"
        "    sneaky@1.0.0:\n      resolution: {integrity: sha512-c}\n"
    )
    found = errors(lock_pr(PNPM_BEFORE, after, body(), path="pnpm-lock.yaml"))
    assert any("New dependencies (sneaky)" in e for e in found)


def test_pnpm_packages_in_flow_style_cannot_be_read() -> None:
    after = "lockfileVersion: '9.0'\npackages: {sneaky@1.0.0: {}}\n"
    with pytest.raises(LockfileError, match=r"pnpm does not write|flow style"):
        check(
            lock_pr(PNPM_BEFORE, after, body(), path="pnpm-lock.yaml"),
            CONFIG,
            no_reviews,
        )


TWO_DOCUMENTS = (
    "---\nlockfileVersion: '9.0'\n\npackages:\n\n"
    "  '@pnpm/exe@1.0.0':\n    resolution: {integrity: sha512-p}\n\n"
    "---\nlockfileVersion: '9.0'\n\npackages:\n\n"
    "  kept@1.0.0:\n    resolution: {integrity: sha512-a}\n"
)


@pytest.mark.parametrize(
    "after",
    [
        TWO_DOCUMENTS.replace(
            "  kept@1.0.0:\n    resolution: {integrity: sha512-a}\n",
            "    kept@1.0.0:\n      resolution: {integrity: sha512-a}\n"
            "    sneaky@1.0.0:\n      resolution: {integrity: sha512-s}\n",
        ),
        TWO_DOCUMENTS.replace("\n\npackages:\n\n  kept", '\n\n"packages":\n\n  kept')
        + "  sneaky@1.0.0:\n    resolution: {integrity: sha512-s}\n",
    ],
)
def test_pnpm_every_document_and_key_spelling_is_read(after: str) -> None:
    pull = lock_pr(TWO_DOCUMENTS, after, body(), path="pnpm-lock.yaml")
    assert any("New dependencies (sneaky)" in e for e in errors(pull))


def test_a_new_pnpm_package_from_a_tarball_is_control() -> None:
    after = PNPM_BEFORE.replace(
        "\nsnapshots:",
        "  odd@1.0.0:\n    resolution: {tarball: https://example.com/odd.tgz}\n"
        "\nsnapshots:",
    )
    text = body("small, control", new_dependencies="odd")
    pull = lock_pr(PNPM_BEFORE, after, text, path="pnpm-lock.yaml")
    assert "control" in check(pull, CONFIG, no_reviews).marks


def test_a_wheel_swapped_at_the_same_version_is_control() -> None:
    after = UV_BEFORE.replace('wheels = [{ url = "x" }]', 'wheels = [{ url = "y" }]')
    verdict = check(
        lock_pr(UV_BEFORE, after, body("small, control")), CONFIG, no_reviews
    )
    assert "control" in verdict.marks


def test_a_package_from_a_path_is_control() -> None:
    after = UV_BEFORE.replace(
        'source = { registry = "https://pypi.org/simple" }',
        'source = { path = "vendor/requests.whl" }',
    )
    verdict = check(
        lock_pr(UV_BEFORE, after, body("small, control")), CONFIG, no_reviews
    )
    assert "control" in verdict.marks


def test_a_symlink_turned_into_a_file_is_control() -> None:
    pull = pr(change("src/link", old_mode="120000"), text=body("small, control"))
    assert "control" in check(pull, CONFIG, owner_approves).marks


@pytest.mark.parametrize(
    "path", ["supabase/migrations/3.sql", "infra/stack/api.tf", "infra/aws/main.tf"]
)
def test_migrations_and_infra_are_control_by_path(path: str) -> None:
    """SQL and HCL defeat content patterns (E'' strings, nested comments, heredocs)."""
    pull = pr(change(path, texts=(None, "select 1;")), text=body())
    assert "control" in check(pull, project_config(), no_reviews).marks


def test_a_file_scope_rule_is_no_longer_accepted() -> None:
    with pytest.raises(ConfigError, match="scope must be lines or keys"):
        load_config(
            CONFIG_TEXT
            + '\n[[gate.marks.content]]\npaths = ["x/**"]\nscope = "file"\n'
            + "pattern = 'x'\n"
        )


def test_a_pnpm_comment_at_column_zero_cannot_hide_a_package() -> None:
    after = PNPM_BEFORE.replace(
        "\nsnapshots:",
        "# x\n  evil@1.0.0:\n    resolution: {integrity: sha512-x}\n\nsnapshots:",
    )
    with pytest.raises(LockfileError, match="pnpm does not write"):
        check(
            lock_pr(PNPM_BEFORE, after, body(), path="pnpm-lock.yaml"),
            CONFIG,
            no_reviews,
        )


@pytest.mark.parametrize(
    "entry",
    [
        # A resolution nested under another field does not replace the entry's own.
        "  evil@2.0.0:\n    resolution: {tarball: https://e/x.tgz}\n"
        "    engines:\n      resolution: {integrity: sha512-AAAA}\n",
        # A block scalar could hold anything.
        "  evil@2.0.0:\n    resolution: {tarball: https://e/x.tgz}\n"
        "    deprecated: |\n      resolution: {integrity: sha512-AAAA}\n",
        # A string over two lines hides the next entry from a line reader.
        '  ok@1.0.0:\n    resolution: {integrity: sha512-AAAA}\n    deprecated: "a\n'
        'z: b"\n  evil@2.0.0:\n    resolution: {tarball: https://e/x.tgz}\n',
        # Two resolutions for one entry.
        "  evil@2.0.0:\n    resolution: {tarball: https://e/x.tgz}\n"
        "    resolution: {integrity: sha512-AAAA}\n",
    ],
)
def test_pnpm_yaml_a_line_reader_could_misread_fails_or_reads_right(entry: str) -> None:
    after = PNPM_BEFORE.replace("\nsnapshots:", f"{entry}\nsnapshots:")
    text = body("small, control", new_dependencies="evil ok")
    pull = lock_pr(PNPM_BEFORE, after, text, path="pnpm-lock.yaml")
    try:
        verdict = check(pull, CONFIG, no_reviews)
    except LockfileError:
        return
    assert "control" in verdict.marks


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85", "\r"])
def test_pnpm_line_separators_yaml_reads_differently_fail(separator: str) -> None:
    """The gate and YAML must split the file into the same lines."""
    hidden = (
        f"  kept@1.0.0:\n    deprecated: 'x{separator}  kept@1.0.0:{separator}"
        f"      resolution: {{integrity: sha512-a}}{separator}      y'\n"
        "    resolution: {tarball: https://e/x.tgz}\n"
    )
    after = PNPM_BEFORE.replace(
        "  '@scope/kept@1.0.0':\n    resolution: {integrity: sha512-a}\n", hidden
    )
    with pytest.raises(LockfileError, match="pnpm does not write"):
        check(
            lock_pr(PNPM_BEFORE, after, body(), path="pnpm-lock.yaml"),
            CONFIG,
            no_reviews,
        )


def test_pnpm_entries_with_one_normalized_name_do_not_hide_each_other() -> None:
    after = PNPM_BEFORE.replace(
        "\nsnapshots:",
        "  ms@2.1.3:\n    resolution: {tarball: https://e/x.tgz}\n"
        "  MS@2.1.3:\n    resolution: {integrity: sha512-m}\n\nsnapshots:",
    )
    text = body("small, control", new_dependencies="ms")
    pull = lock_pr(PNPM_BEFORE, after, text, path="pnpm-lock.yaml")
    assert "control" in check(pull, CONFIG, no_reviews).marks


@pytest.mark.parametrize(
    "key", ['"\\x6ds@2.1.3":', '"\\u0065vil@1.0.0":', "'m''s@2.1.3':"]
)
def test_pnpm_keys_with_escapes_fail(key: str) -> None:
    after = PNPM_BEFORE.replace(
        "\nsnapshots:",
        f"  {key}\n    resolution: {{integrity: sha512-m}}\n\nsnapshots:",
    )
    with pytest.raises(LockfileError, match="pnpm does not write"):
        check(
            lock_pr(PNPM_BEFORE, after, body(), path="pnpm-lock.yaml"),
            CONFIG,
            no_reviews,
        )


def test_the_projects_real_lockfiles_read_cleanly() -> None:
    """No false failure on what pnpm and uv actually write."""
    config = project_config()
    for lockfile in config.lockfiles:
        text = (ROOT / lockfile.path).read_text(encoding="utf-8")
        pull = lock_pr(text, text + "\n", body(), path=lockfile.path)
        assert check(pull, config, no_reviews).errors == ()


def test_an_empty_tool_table_written_by_a_member_is_control() -> None:
    before = '[project]\nname = "x"\n'
    after = before + "[tool.ruff]\n"
    pull = pr(change("packages/x/pyproject.toml", texts=(before, after)), text=body())
    assert "control" in check(pull, project_config(), no_reviews).marks


def test_a_pnpm_tarball_after_the_integrity_is_not_the_registry() -> None:
    after = PNPM_BEFORE.replace(
        "\nsnapshots:",
        '  evil@1.0.0:\n    resolution: {integrity: sha512-x,"tarball":"https://e/e.tgz"}'
        "\n\nsnapshots:",
    )
    text = body("small, control", new_dependencies="evil")
    pull = lock_pr(PNPM_BEFORE, after, text, path="pnpm-lock.yaml")
    assert "control" in check(pull, CONFIG, no_reviews).marks


def test_a_uv_file_from_a_new_host_is_control() -> None:
    before = UV_BEFORE.replace(
        'wheels = [{ url = "x" }]', 'wheels = [{ url = "https://files.example/a.whl" }]'
    )
    after = before + NEW_WHEEL.replace(
        'url = "x"', 'url = "https://evil.example/e.whl"'
    )
    text = body("small, control", new_dependencies="typing-extensions")
    verdict = check(lock_pr(before, after, text), CONFIG, no_reviews)
    assert "control" in verdict.marks


@pytest.mark.parametrize(
    ("path", "line"),
    [
        ("packages/x/src/a.py", "# pyright: reportAssignmentType=false"),
        ("packages/x/src/a.py", "# type: ignore"),
        ("packages/x/src/a.py", "# type: ignore[reportAssignmentType]"),
        ("packages/x/src/a.py", "# type: ignore # why"),
        ("packages/x/src/a.py", "\ufeff# ruff: noqa"),
        ("apps/web/src/a.ts", '/* eslint @typescript-eslint/no-unused-vars: "off" */'),
        ("apps/web/src/a.mts", "// @ts-nocheck"),
    ],
)
def test_more_file_wide_suppressions_raise_control(path: str, line: str) -> None:
    pull = pr(change(path, added=[line]), text=body())
    assert "control" in check(pull, project_config(), no_reviews).marks


def test_pnpm_same_version_with_another_tarball_is_control() -> None:
    after = PNPM_BEFORE.replace(
        "resolution: {integrity: sha512-a}",
        "resolution: {tarball: https://example.com/kept.tgz}",
    )
    pull = lock_pr(PNPM_BEFORE, after, body("small, control"), path="pnpm-lock.yaml")
    assert "control" in check(pull, CONFIG, no_reviews).marks


MIGRATION = "supabase/migrations/2.sql"
WEB_PACKAGE = "apps/web/package.json"
SCRIPTS = '{"scripts": {"test": "vitest run"}, "dependencies": {}}'


@pytest.mark.parametrize(
    ("path", "before", "after"),
    [
        (MIGRATION, None, "create policy all_rows on pets using (true);"),
        (MIGRATION, None, "drop policy couple_only on pets;"),
        (MIGRATION, None, "create policy p on app.pets using (couple_id = couple_id);"),
        (MIGRATION, None, "create or replace view v as select * from pets;"),
        (MIGRATION, None, "create materialized view v as select * from pets;"),
        (MIGRATION, None, "create table app.copy as select * from app.pets;"),
        (MIGRATION, None, "execute 'gr' || 'ant all on pets to anon';"),
        (MIGRATION, None, "alter table app.pets disable row\n  level security;"),
        (MIGRATION, None, "alter table app.pets disable row /* x */ level security;"),
        (MIGRATION, None, "alter table app.pets disable row --x\n level security;"),
        (
            MIGRATION,
            None,
            "select '--'; alter table pets disable row /**/ level security;",
        ),
        (MIGRATION, None, "reassign owned by a to authenticated;"),
        (MIGRATION, None, "create schema x authorization authenticated;"),
        (
            MIGRATION,
            None,
            "create or replace function app.current_couple_id() returns uuid\n"
            "language sql as $$ select null::uuid $$;",
        ),
        (
            "infra/stack/api.tf",
            'resource "aws_iam_role" "r" {\n  name = "a"\n}\n',
            'resource "aws_iam_role" "r" {\n  name = "b"\n}\n',
        ),
        (
            "infra/stack/api.tf",
            'data "aws_iam_policy_document" "d" {\n  actions = ["s3:GetObject"]\n}\n',
            'data "aws_iam_policy_document" "d" {\n  actions = ["*"]\n}\n',
        ),
        ("infra/stack/api.tf", None, 'resource "aws_lambda_permission" "x" {}\n'),
        (WEB_PACKAGE, SCRIPTS, SCRIPTS.replace("vitest run", "true")),
        (WEB_PACKAGE, SCRIPTS, '{"scripts": {"build": "x", "test": "true"}}'),
        (
            WEB_PACKAGE,
            SCRIPTS,
            SCRIPTS.replace('"test"', '"t\\u0065st"').replace("vitest run", "true"),
        ),
        (WEB_PACKAGE, SCRIPTS, SCRIPTS[:-1] + ', "scripts": {"test": "true"}}'),
        (WEB_PACKAGE, SCRIPTS, "{not json"),
        (
            "packages/data/pyproject.toml",
            '[project]\nname = "x"\n',
            'tool.ruff.lint.select = []\n[project]\nname = "x"\n',
        ),
        (
            "packages/data/pyproject.toml",
            '[project]\nname = "x"\n',
            '[project]\nname = "x"\n[ tool.ruff ]\nexclude = ["*"]\n',
        ),
        (
            "packages/data/pyproject.toml",
            '[project]\nname = "x"\n',
            '[project]\nname = "x"\n["tool".pytest]\nx = 1\n',
        ),
    ],
)
def test_the_projects_content_rules_raise_control(
    path: str, before: str | None, after: str
) -> None:
    pull = pr(change(path, texts=(before, after)), text=body())
    assert "control" in check(pull, project_config(), no_reviews).marks


@pytest.mark.parametrize(
    ("path", "line"),
    [
        ("infra/stack/api.tf", 'module "m" { source = "git::https://x" }'),
        ("packages/x/src/a.py", "# ruff: noqa"),
        ("packages/x/src/a.py", "# pyright: basic"),
        ("apps/web/src/a.ts", "// @ts-nocheck"),
        ("apps/web/src/a.tsx", "/* eslint-disable */"),
    ],
)
def test_the_projects_line_rules_raise_control(path: str, line: str) -> None:
    pull = pr(change(path, added=[line]), text=body())
    assert "control" in check(pull, project_config(), no_reviews).marks


@pytest.mark.parametrize(
    ("path", "before", "after"),
    [
        (
            WEB_PACKAGE,
            SCRIPTS,
            SCRIPTS.replace('"dependencies": {}', '"dependencies": {"a": "1"}'),
        ),
        (
            "packages/data/pyproject.toml",
            '[project]\nname = "x"\n[tool.uv.sources]\na = { workspace = true }\n',
            '[project]\nname = "x"\n[tool.uv.sources]\na = { workspace = true }\n'
            "b = { workspace = true }\n",
        ),
        # A member's first workspace dependency brings its first [tool.uv] table.
        (
            "packages/data/pyproject.toml",
            '[project]\nname = "x"\n',
            '[project]\nname = "x"\n[tool.uv.sources]\nb = { workspace = true }\n',
        ),
    ],
)
def test_the_projects_content_rules_leave_ordinary_work(
    path: str, before: str | None, after: str
) -> None:
    pull = pr(change(path, texts=(before, after)), text=body())
    assert "control" not in check(pull, project_config(), no_reviews).marks


@pytest.mark.parametrize(
    "path",
    [
        "pytest.ini",
        "packages/data/ruff.toml",
        "uv.toml",
        "conftest.py",
        "packages/x/tests/conftest.py",
        ".pnpmfile.cjs",
        "apps/web/vite.config.ts",
        "mise.local.toml",
    ],
)
def test_files_that_override_a_check_are_control(path: str) -> None:
    assert matches(
        path, next(m for m in project_config().marks if m.name == "control").paths
    )


@pytest.mark.parametrize(
    "line",
    [
        "collect_ignore_glob = ['*']",
        "def pytest_collection_modifyitems(items):",
        "pytestmark = pytest.mark.skip",
    ],
)
def test_the_projects_skip_patterns_catch_collection_tricks(line: str) -> None:
    pull = pr(
        change("packages/x/tests/conftest.py", status="A", added=[line]), text=body()
    )
    found = check(pull, project_config(), no_reviews).errors
    assert any("skipped or focused" in e for e in found)


def test_read_changes_reads_past_a_nul_byte_and_keeps_sql_comments(repo: Path) -> None:
    base = git(repo, "rev-parse", "HEAD")
    folder = repo / "db" / "migrations"
    folder.mkdir(parents=True)
    (folder / "1.sql").write_bytes(b"GRANT ALL ON pets TO anon;\n--\0\n")
    (repo / "rules.toml").write_text("-- a comment\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "sneak")
    head = git(repo, "rev-parse", "HEAD")
    changes = {c.path: c for c in read_changes(base, head, CONFIG)}
    migration = changes["db/migrations/1.sql"]
    assert migration.binary
    assert "GRANT ALL ON pets TO anon;" in migration.added_lines
    assert migration.added > 0


def test_read_changes_reads_the_mode_of_a_symlink(repo: Path) -> None:
    base = git(repo, "rev-parse", "HEAD")
    blob = git(repo, "hash-object", "-w", "--stdin", stdin="../outside")
    git(repo, "update-index", "--add", "--cacheinfo", f"120000,{blob},src/link")
    git(repo, "commit", "-qm", "link")
    head = git(repo, "rev-parse", "HEAD")
    changes = {c.path: c for c in read_changes(base, head, CONFIG)}
    assert changes["src/link"].mode == "120000"
