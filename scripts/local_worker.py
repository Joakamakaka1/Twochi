"""`just worker` (TWO-69): the worker as a local process, wired to this checkout's
Supabase and AWS emulator. The Anthropic key comes in the environment, from the
gitignored .env that `just worker` hands to uv; this never reads or prints it."""

import os
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path

from emulator import aws_environment, emulator_port

ROOT = Path(__file__).resolve().parent.parent
# The seed's dev password for twochi_worker: only local Postgres has it.
_LOCAL_LOGIN = "twochi_worker:twochi-worker-local"


def worker_environment(
    checkout: Path, config: str, home: Path, base: Mapping[str, str]
) -> dict[str, str]:
    """The environment the worker runs in: `base` (where the key is), the AWS emulator
    of `checkout`, and the local database of the port `config` (a supabase/config.toml)
    gives, without TLS, which local Postgres does not serve."""
    port = tomllib.loads(config)["db"]["port"]
    return {
        **base,
        **aws_environment(emulator_port(checkout), home),
        "TWOCHI_DATABASE_URL": f"postgresql://{_LOCAL_LOGIN}@127.0.0.1:{port}/postgres",
        "TWOCHI_DATABASE_REQUIRE_TLS": "false",
    }


def main() -> int:
    config = (ROOT / "supabase" / "config.toml").read_text(encoding="utf-8")
    environment = worker_environment(ROOT, config, Path.home(), os.environ)
    return subprocess.run(
        [sys.executable, "-m", "twochi_worker"], env=environment, check=False
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
