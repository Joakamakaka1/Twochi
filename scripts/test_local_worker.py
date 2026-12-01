"""`just worker`'s environment: this checkout's database and emulator, and nothing of
a real AWS account."""

from pathlib import Path

from local_worker import worker_environment

CONFIG = "[db]\nport = 55422\n"
MAIN = Path("/work/twochi")
HOME = Path("/home/dev")


def test_the_worker_logs_in_to_the_checkouts_database_as_its_own_role() -> None:
    environment = worker_environment(MAIN, CONFIG, HOME, {})

    assert environment["TWOCHI_DATABASE_URL"] == (
        "postgresql://twochi_worker:twochi-worker-local@127.0.0.1:55422/postgres"
    )
    assert environment["TWOCHI_DATABASE_REQUIRE_TLS"] == "false"


def test_the_worker_reads_the_queue_of_the_checkouts_emulator() -> None:
    slot = MAIN / ".claude" / "worktrees" / "slot-4"

    environment = worker_environment(slot, CONFIG, HOME, {"ANTHROPIC_API_KEY": "k"})

    assert environment["AWS_ENDPOINT_URL"] == "https://127.0.0.1:9697"
    assert environment["TWOCHI_JOBS_QUEUE_URL"].endswith("/twochi-worker")
    # What the caller brought stays, such as the key `just worker` loads from .env.
    assert environment["ANTHROPIC_API_KEY"] == "k"
