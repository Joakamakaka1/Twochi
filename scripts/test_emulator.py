"""`just up`'s AWS emulator (TWO-69): which port each checkout gets, the container it
runs in and the variables that point an SDK at it. Docker itself is not run here."""

from pathlib import Path

import pytest
from emulator import (
    CONTAINER_PREFIX,
    DEFAULT_PORT,
    aws_environment,
    clean_environment,
    container_name,
    docker_run_command,
    emulator_port,
    state_directory,
)

HOME = Path("/home/dev")
MAIN = Path("/work/twochi")


def test_the_main_folder_uses_the_emulators_default_port() -> None:
    assert emulator_port(MAIN) == DEFAULT_PORT == 9297


@pytest.mark.parametrize("slot", range(1, 10))
def test_each_slot_has_a_port_of_its_own_a_hundred_further(slot: int) -> None:
    checkout = MAIN / ".claude" / "worktrees" / f"slot-{slot}"

    assert emulator_port(checkout) == 9297 + 100 * slot


def test_a_folder_inside_a_slot_gets_the_slots_port() -> None:
    checkout = MAIN / ".claude" / "worktrees" / "slot-3" / "packages" / "data"

    assert emulator_port(checkout) == 9597


def test_the_container_is_named_by_its_port() -> None:
    assert container_name(9297) == f"{CONTAINER_PREFIX}9297"


def test_the_sdk_is_pointed_at_the_emulators_own_files_and_no_real_credentials() -> (
    None
):
    environment = aws_environment(9397, HOME)

    base = HOME / ".aws" / "emulator" / "9397"
    assert environment["AWS_ENDPOINT_URL"] == "https://127.0.0.1:9397"
    assert Path(environment["AWS_CA_BUNDLE"]) == base / "ca.pem"
    assert Path(environment["AWS_SHARED_CREDENTIALS_FILE"]) == (
        base / "emulator_credentials"
    )
    assert environment["AWS_REGION"] == environment["AWS_DEFAULT_REGION"]
    assert environment["AWS_EC2_METADATA_DISABLED"] == "true"
    assert environment["AWS_DISABLE_HOST_PREFIX_INJECTION"] == "true"
    # What could sign with a real account is never inherited.
    assert "AWS_ACCESS_KEY_ID" not in environment
    assert "AWS_PROFILE" not in environment


def test_the_jobs_queue_of_the_workers_is_named_in_the_environment() -> None:
    environment = aws_environment(9297, HOME)

    assert environment["TWOCHI_JOBS_QUEUE_URL"].endswith("/twochi-worker")


def test_the_container_publishes_its_port_on_the_loopback_only() -> None:
    command = docker_run_command(9497, HOME, windows=False, user=(1000, 1000))

    assert "127.0.0.1:9497:9497" in command
    assert not any(part.startswith("9497:") for part in command)
    assert "--rm" in command
    assert "--memory=2g" in command
    assert f"{CONTAINER_PREFIX}9497" in command
    # Authentication stays on and telemetry off; the port goes to the emulator too.
    assert "--auth" not in command
    assert command[-2:] == ["-p", "9497"]


def test_on_linux_the_files_belong_to_the_user_and_keep_the_hosts_paths() -> None:
    command = docker_run_command(9297, HOME, windows=False, user=(1001, 118))

    assert command[command.index("--user") + 1] == "1001:118"
    assert "HOME=/home/dev" in command
    assert "/home/dev/.aws/emulator:/home/dev/.aws/emulator" in command


def test_on_windows_the_files_are_shared_with_the_containers_home() -> None:
    windows_home = Path("C:/Users/dev")

    command = docker_run_command(9297, windows_home, windows=True, user=None)

    assert "--user" not in command
    mount = command[command.index("-v") + 1]
    assert mount.endswith(":/home/emulator/.aws/emulator")
    assert ".aws" in mount


def test_nothing_of_a_real_aws_account_survives_in_the_environment() -> None:
    inherited = {
        "PATH": "/bin",
        "ANTHROPIC_API_KEY": "k",
        "AWS_ACCESS_KEY_ID": "AKIA",
        "AWS_SESSION_TOKEN": "t",
        "AWS_DEFAULT_PROFILE": "work",
        "AWS_ROLE_ARN": "arn:aws:iam::1:role/x",
        "AWS_ENDPOINT_URL_SQS": "https://sqs.eu-west-1.amazonaws.com",
        "aws_web_identity_token_file": "token-file",
    }

    environment = clean_environment(inherited, 9297, HOME)

    assert environment["PATH"] == "/bin"
    assert environment["ANTHROPIC_API_KEY"] == "k"
    assert environment["AWS_ENDPOINT_URL"] == "https://127.0.0.1:9297"
    # Neither the real credentials file nor the real config file is read.
    assert environment["AWS_SHARED_CREDENTIALS_FILE"].startswith(
        str(state_directory(HOME, 9297))
    )
    assert environment["AWS_CONFIG_FILE"].startswith(str(state_directory(HOME, 9297)))
    survivors = {name for name in environment if name.upper().startswith("AWS_")}
    assert survivors == set(aws_environment(9297, HOME)) - {"TWOCHI_JOBS_QUEUE_URL"}
