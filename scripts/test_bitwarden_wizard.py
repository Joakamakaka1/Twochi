"""Tests for scripts/bitwarden_wizard.sh: its helpers run in bash with fake gh and bws.

Nothing here reaches GitHub, Bitwarden or AWS: fake commands on a minimal PATH answer
instead, and they record their arguments so a test can tell that no value went there.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

WIZARD = Path(__file__).with_name("bitwarden_wizard.sh")
TOKEN = "good-token-value"  # noqa: S105 - a fake token the fake bws accepts

FAKE_GH = r"""#!/usr/bin/env bash
printf 'ARGS: %s\n' "$*" >> "$FAKE_LOG"
case "$1 $2" in
  "secret set") cat >> "$FAKE_STDIN" ;;
  "secret list")
    [[ -z "${FAKE_GH_LIST_FAILS:-}" ]] || exit 1
    q=""; while (($#)); do [[ "$1" == --jq ]] && q="$2"; shift; done
    printf '%s' "${FAKE_LIST:-[]}" | jq -r "$q" ;;
esac
exit 0
"""

FAKE_BWS = r"""#!/usr/bin/env bash
printf 'BWS: %s\n' "$*" >> "$FAKE_LOG"
if [[ "$1" == config ]]; then [[ -z "${FAKE_BWS_CONFIG_FAILS:-}" ]]; exit; fi
[[ "${BWS_ACCESS_TOKEN:-}" == good* ]] || exit 1
case "$1 $2" in
  "project list") printf '%s' "${FAKE_PROJECTS:-[]}" ;;
  "secret list") printf '[{"key":"BACKUP_DB_PASSWORD","value":"%s"}]' "${FAKE_PW:-}" ;;
esac
"""


def find_bash() -> str | None:
    """Git's bash on Windows (System32's would start WSL), any bash elsewhere."""
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")
    if git is None:
        return None
    exec_path = subprocess.run(  # noqa: S603 - git resolved on PATH, fixed arguments
        [git, "--exec-path"], capture_output=True, text=True, check=True
    ).stdout.strip()
    bash = Path(exec_path).parents[2] / "bin" / "bash.exe"
    return str(bash) if bash.exists() else None


BASH = find_bash()
JQ = shutil.which("jq")
pytestmark = pytest.mark.skipif(
    BASH is None or JQ is None, reason="needs bash and jq on PATH"
)


@dataclass(frozen=True)
class Result:
    returncode: int
    output: str
    log: str
    stdin: str


def run(
    tmp_path: Path,
    script: str,
    *,
    stdin: str = "",
    env: dict[str, str] | None = None,
    with_bws: bool = True,
    bash_flags: tuple[str, ...] = (),
) -> Result:
    """Source the wizard without running it, then run SCRIPT with the fakes on PATH."""
    assert BASH is not None
    assert JQ is not None
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fakes = {"gh": FAKE_GH, **({"bws": FAKE_BWS} if with_bws else {})}
    for name, body in fakes.items():
        fake = bin_dir / name
        fake.write_bytes(body.encode("utf-8"))
        fake.chmod(0o755)
    log, stdin_log = tmp_path / "log", tmp_path / "stdin"
    log.write_bytes(b"")
    stdin_log.write_bytes(b"")
    # Only the fakes, jq and the system's own tools: never a real gh or bws.
    path = [str(bin_dir), str(Path(JQ).parent)]
    if os.name != "nt":
        path += ["/usr/bin", "/bin"]
    full_env = {
        **{k: v for k, v in os.environ.items() if k in ("SYSTEMROOT", "TEMP", "TMP")},
        "PATH": os.pathsep.join(path),
        "HOME": tmp_path.as_posix(),
        "FAKE_LOG": log.as_posix(),
        "FAKE_STDIN": stdin_log.as_posix(),
        "WIZARD": WIZARD.as_posix(),
        **(env or {}),
    }
    done = subprocess.run(  # noqa: S603 - Git's bash on the script and fakes written here
        [BASH, *bash_flags, "-c", f'source "$WIZARD"\nopen_url() {{ :; }}\n{script}'],
        # Bytes, not text: on Windows, text mode would end each line of stdin in CRLF.
        input=stdin.encode("utf-8"),
        capture_output=True,
        env=full_env,
        check=False,
    )
    return Result(
        done.returncode,
        (done.stdout + done.stderr).decode("utf-8", errors="replace"),
        log.read_text(encoding="utf-8"),
        stdin_log.read_text(encoding="utf-8"),
    )


def test_put_secret_sends_the_value_through_stdin_only(tmp_path: Path) -> None:
    result = run(tmp_path, f"put_secret prod BWS_CI_PROD_TOKEN {TOKEN}")

    assert result.returncode == 0, result.output
    assert result.stdin == TOKEN
    assert (
        "ARGS: secret set BWS_CI_PROD_TOKEN --repo Joakamakaka1/Twochi --env prod"
        in result.log
    )
    assert TOKEN not in result.log
    assert TOKEN not in result.output


def test_put_secret_refuses_a_blank_value(tmp_path: Path) -> None:
    result = run(tmp_path, "put_secret backup X '   ' || true")

    assert "secret set" not in result.log


def test_bws_setup_needs_bws_installed(tmp_path: Path) -> None:
    result = run(tmp_path, "bws_setup", with_bws=False)

    assert result.returncode != 0
    assert "scoop install bws" in result.output


def test_bws_setup_tells_a_failed_config_apart(tmp_path: Path) -> None:
    result = run(tmp_path, "bws_setup", env={"FAKE_BWS_CONFIG_FAILS": "1"})

    assert result.returncode != 0
    assert "configuración" in result.output
    assert "scoop install bws" not in result.output


def test_a_token_is_never_stored_untested_without_bws(tmp_path: Path) -> None:
    result = run(tmp_path, f"token_sees_only {TOKEN} twochi-ci-pr", with_bws=False)

    assert result.returncode != 0


def test_token_check_passes_when_the_token_sees_only_its_project(
    tmp_path: Path,
) -> None:
    projects = '[{"name":"twochi-ci-pr","organizationId":"org-private-id"}]'
    result = run(
        tmp_path,
        f"bws_setup\ntoken_sees_only {TOKEN} twochi-ci-pr",
        env={"FAKE_PROJECTS": projects},
    )

    assert result.returncode == 0, result.output
    assert "org-private-id" not in result.output


@pytest.mark.parametrize(
    ("token", "projects"),
    [
        (TOKEN, '[{"name":"twochi-ci-pr"},{"name":"twochi-prod"}]'),
        (TOKEN, '[{"name":"twochi-prod"}]'),
        ("revoked-token", '[{"name":"twochi-ci-pr"}]'),
    ],
)
def test_token_check_fails_on_another_project_or_a_rejected_token(
    tmp_path: Path, token: str, projects: str
) -> None:
    result = run(
        tmp_path,
        f"bws_setup\ntoken_sees_only {token} twochi-ci-pr",
        env={"FAKE_PROJECTS": projects},
    )

    assert result.returncode != 0


def test_bws_runs_with_a_throwaway_config_without_state(tmp_path: Path) -> None:
    result = run(
        tmp_path,
        f"bws_setup\ntoken_sees_only {TOKEN} twochi-ci-pr",
        env={"FAKE_PROJECTS": '[{"name":"twochi-ci-pr"}]'},
    )

    config_call = next(
        line for line in result.log.splitlines() if line.startswith("BWS: config")
    )
    assert config_call.startswith("BWS: config state-opt-out true --config-file ")
    config = config_call.rsplit(" ", 1)[1]
    assert f"BWS: project list --config-file {config} " in result.log
    if os.name == "nt":
        assert config[1:3] == ":/", "bws.exe needs a Windows path, not /tmp/..."


def test_should_write_asks_when_it_cannot_list_the_secrets(tmp_path: Path) -> None:
    result = run(
        tmp_path,
        "should_write repo BWS_CI_PR_TOKEN && echo WRITE || echo KEEP",
        stdin="n\n",
        env={"FAKE_GH_LIST_FAILS": "1"},
    )

    assert "KEEP" in result.output


def test_replacing_a_token_asks_to_revoke_the_old_one(tmp_path: Path) -> None:
    listing = '[{"name":"BWS_CI_PR_TOKEN","updatedAt":"2026-11-28T10:00:00Z"}]'
    result = run(
        tmp_path,
        "bws_setup\n"
        "token_stage repo BWS_CI_PR_TOKEN ci-pr twochi-ci-pr CI_PR_TOKEN\n"
        'printf "TODO: %s\\n" "${SKIPPED[@]}"',
        stdin=f"y\n{TOKEN}\n",
        env={"FAKE_LIST": listing, "FAKE_PROJECTS": '[{"name":"twochi-ci-pr"}]'},
    )

    assert result.stdin == TOKEN, result.output
    assert "TODO: revocar en Bitwarden el access token antiguo de ci-pr" in (
        result.output
    )


def test_a_new_token_needs_no_revocation(tmp_path: Path) -> None:
    result = run(
        tmp_path,
        "bws_setup\n"
        "token_stage repo BWS_CI_PR_TOKEN ci-pr twochi-ci-pr CI_PR_TOKEN\n"
        'printf "TODO: %s\\n" "${SKIPPED[@]}"',
        stdin=f"{TOKEN}\n",
        env={"FAKE_PROJECTS": '[{"name":"twochi-ci-pr"}]'},
    )

    assert result.stdin == TOKEN, result.output
    assert "revocar" not in result.output


def test_xtrace_never_prints_a_secret(tmp_path: Path) -> None:
    result = run(
        tmp_path, f"put_secret repo BWS_CI_PR_TOKEN {TOKEN}", bash_flags=("-x",)
    )

    assert result.stdin == TOKEN
    assert result.output.count(TOKEN) == 0


def test_hidden_input_keeps_spaces_at_both_ends(tmp_path: Path) -> None:
    result = run(
        tmp_path,
        'ask_secret VALUE "Valor:"\nprintf "[%s]" "$VALUE"',
        stdin="  spaced value  \n",
    )

    assert "[  spaced value  ]" in result.output


@pytest.mark.parametrize(
    ("host", "valid"),
    [
        ("aws-0-eu-west-1.pooler.supabase.com", True),
        ("aws-1-eu-west-1.pooler.supabase.co", True),
        ("aws-0-eu-west-1.pooler.supabase.com.example.org", False),
        ("db.abcdefghijklmnopqrst.supabase.co", False),
    ],
)
def test_pooler_host_accepts_both_supabase_domains(
    tmp_path: Path, host: str, valid: bool
) -> None:
    result = run(tmp_path, f"valid_pooler_host {host} && echo VALID || echo INVALID")

    assert ("VALID" if valid else "INVALID") in result.output.split()


def test_pooler_stage_can_be_skipped(tmp_path: Path) -> None:
    result = run(tmp_path, 'pooler_stage\nprintf "TODO: %s\\n" "${SKIPPED[@]}"')

    assert result.returncode == 0, result.output
    assert "variable set" not in result.log
    assert "TODO: variable SUPABASE_POOLER_HOST" in result.output


def test_pooler_stage_stores_a_valid_host(tmp_path: Path) -> None:
    result = run(tmp_path, "pooler_stage", stdin="aws-1-eu-west-1.pooler.supabase.co\n")

    assert (
        "ARGS: variable set SUPABASE_POOLER_HOST --body "
        "aws-1-eu-west-1.pooler.supabase.co --repo Joakamakaka1/Twochi"
    ) in result.log
