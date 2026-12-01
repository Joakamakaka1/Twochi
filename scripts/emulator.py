"""The AWS emulator beside local Supabase (TWO-69): SQS, Scheduler and SSM without an
AWS account, to test locally and in CI the code that calls them. It serves one HTTPS
endpoint and checks nothing of IAM, so it proves the code, never the permissions.

AWS publishes no image, only a recipe: `infra/emulator/Dockerfile` builds one, with the
version and the package's hash pinned. This builds it, runs it as a container named by
its port, and points an SDK at it. The main folder uses the emulator's default port;
each slot a hundred further per slot number, as its Supabase does, so two checkouts
never share one.

Usage:
  python emulator.py up            build the image, start it, make the worker's queue
  python emulator.py down [--slot N]   stop the emulator of this checkout, or of slot N
  python emulator.py exec -- CMD...    run CMD with an SDK pointed at the emulator
"""

import argparse
import json
import os
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path

from slot import MAX_SLOT, slot_of

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE_DIR = ROOT / "infra" / "emulator"

IMAGE = "twochi-aws-emulator"
CONTAINER_PREFIX = "twochi-emulator-"
# The emulator's own default, which the main folder keeps.
DEFAULT_PORT = 9297
REGION = "us-east-1"
# One account in the emulator, whatever the request says.
ACCOUNT = "000000000000"
JOBS_QUEUE_NAME = "twochi-worker"
# A job gets this long before the queue shows it again: the longest a job may run.
JOBS_VISIBILITY_TIMEOUT = 60

# A job is tried this many times before the queue sets it aside, as the cloud's will.
JOBS_MAX_RECEIVES = 3
JOBS_DEAD_LETTER_NAME = "twochi-worker-dead"
_HEALTH_ATTEMPTS = 60


class EmulatorError(Exception):
    """The emulator cannot be started, stopped or reached as asked."""


# --- Decisions, on plain values -------------------------------------------------------


def emulator_port(checkout: Path) -> int:
    """The port of the emulator of `checkout`: the default in the main folder, a hundred
    further per slot number inside a slot."""
    return port_of_slot(slot_of(checkout))


def port_of_slot(slot: int | None) -> int:
    """The port of slot `slot`'s emulator; the main folder's for None."""
    return DEFAULT_PORT + 100 * (slot or 0)


def container_name(port: int) -> str:
    """The container of the emulator on `port`."""
    return f"{CONTAINER_PREFIX}{port}"


def state_directory(home: Path, port: int) -> Path:
    """Where the emulator writes its credentials and certificate for `port`."""
    return home / ".aws" / "emulator" / str(port)


def jobs_queue_url(port: int) -> str:
    """The URL SQS gives the worker's queue. The SDK sends to the emulator's endpoint
    whatever its host says."""
    return f"https://sqs.{REGION}.amazonaws.com/{ACCOUNT}/{JOBS_QUEUE_NAME}"


def aws_environment(port: int, home: Path) -> dict[str, str]:
    """The variables that point an SDK at the emulator on `port`: its endpoint, the
    credentials and certificate it made for this run, and no real credentials."""
    state = state_directory(home, port)
    return {
        "AWS_ENDPOINT_URL": f"https://127.0.0.1:{port}",
        "AWS_SHARED_CREDENTIALS_FILE": str(state / "emulator_credentials"),
        # The emulator's own config, never ~/.aws/config: a default profile there (SSO,
        # `role_arn`) would send real credentials here.
        "AWS_CONFIG_FILE": str(state / "config"),
        "AWS_CA_BUNDLE": str(state / "ca.pem"),
        "AWS_EC2_METADATA_DISABLED": "true",
        "AWS_DISABLE_HOST_PREFIX_INJECTION": "true",
        "AWS_REGION": REGION,
        "AWS_DEFAULT_REGION": REGION,
        "TWOCHI_JOBS_QUEUE_URL": jobs_queue_url(port),
    }


def docker_run_command(
    port: int, home: Path, *, windows: bool, user: tuple[int, int] | None
) -> list[str]:
    """`docker run` for the emulator on `port`, as AWS documents it for Docker: its port
    open to this machine only, memory capped, and the folder where it writes the files
    an SDK reads shared with `home`. Telemetry is off in the image."""
    shared = home / ".aws" / "emulator"
    command = [
        "docker",
        "run",
        "-d",
        "--rm",
        "--name",
        container_name(port),
        "--memory=2g",
        "--memory-swap=2g",
        "-p",
        f"127.0.0.1:{port}:{port}",
    ]
    if windows:
        # On Windows the files are the container's paths, and an SDK reads the mount.
        command += ["-v", f"{shared}:/home/emulator/.aws/emulator"]
    else:
        # The same paths inside and outside, so the emulator's `config` is right here.
        if user is not None:
            command += ["--user", f"{user[0]}:{user[1]}"]
        command += [
            "-e",
            f"HOME={home.as_posix()}",
            "-v",
            f"{shared.as_posix()}:{shared.as_posix()}",
        ]
    return [*command, IMAGE, "-p", str(port)]


# --- The shell around them ------------------------------------------------------------


def _docker(*args: str, quiet: bool = False) -> subprocess.CompletedProcess[str]:
    docker = shutil.which("docker")
    if docker is None:
        raise EmulatorError("`docker` is not on PATH: start Docker Desktop.")
    return subprocess.run(  # noqa: S603 - fixed arguments, docker resolved on PATH
        [docker, *args],
        stdout=subprocess.PIPE if quiet else None,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _is_running(port: int) -> bool:
    found = _docker(
        "ps", "--filter", f"name=^{container_name(port)}$", "--format", "{{.ID}}",
        quiet=True,
    )  # fmt: skip
    return found.returncode == 0 and bool(found.stdout.strip())


def _wait_until_ready(port: int, home: Path) -> None:
    """Wait for the health route, over the certificate the emulator made this run."""
    state = state_directory(home, port)
    url = f"https://127.0.0.1:{port}/__admin/health"
    for _ in range(_HEALTH_ATTEMPTS):
        ca = state / "ca.pem"
        if ca.exists():
            context = ssl.create_default_context(cafile=str(ca))
            try:
                with urllib.request.urlopen(url, context=context, timeout=2) as reply:
                    if reply.status == 200:
                        return
            except urllib.error.URLError, OSError:
                pass
        time.sleep(1)
    raise EmulatorError(
        f"The emulator on port {port} did not answer: see `docker logs "
        f"{container_name(port)}`."
    )


def clean_environment(base: Mapping[str, str], port: int, home: Path) -> dict[str, str]:
    """`base` with the emulator's variables and nothing else of AWS's: any other `AWS_`
    variable (keys, a profile, a role, another endpoint) could send what runs here to a
    real account."""
    kept = {k: v for k, v in base.items() if not k.upper().startswith("AWS_")}
    return {**kept, **aws_environment(port, home)}


def _create_jobs_queue(port: int, home: Path) -> None:
    """The worker's queue and the one that keeps the jobs it gave up on; in the cloud,
    Terraform makes them. Making them twice changes nothing."""
    cleaned = clean_environment(os.environ, port, home)
    os.environ.clear()
    os.environ.update(cleaned)
    from twochi_messaging.sqs import sqs_client

    client = sqs_client()
    dead_url = client.create_queue(QueueName=JOBS_DEAD_LETTER_NAME)["QueueUrl"]
    dead = client.get_queue_attributes(QueueUrl=dead_url, AttributeNames=["QueueArn"])[
        "Attributes"
    ]["QueueArn"]
    client.create_queue(
        QueueName=JOBS_QUEUE_NAME,
        Attributes={
            "VisibilityTimeout": str(JOBS_VISIBILITY_TIMEOUT),
            "RedrivePolicy": json.dumps(
                {"deadLetterTargetArn": dead, "maxReceiveCount": JOBS_MAX_RECEIVES}
            ),
        },
    )


def up(checkout: Path = ROOT) -> None:
    """Build the image, start the emulator of this checkout if it is not running, and
    create the worker's queue."""
    port, home = emulator_port(checkout), Path.home()
    built = _docker("build", "-t", IMAGE, str(DOCKERFILE_DIR))
    if built.returncode != 0:
        raise EmulatorError("`docker build` of the emulator failed: see above.")
    if not _is_running(port):
        (home / ".aws" / "emulator").mkdir(parents=True, exist_ok=True)
        user = None if sys.platform == "win32" else (os.getuid(), os.getgid())
        command = docker_run_command(
            port, home, windows=sys.platform == "win32", user=user
        )
        started = _docker(*command[1:], quiet=True)
        if started.returncode != 0:
            raise EmulatorError(
                f"The emulator did not start on port {port}: see above."
            )
    _wait_until_ready(port, home)
    _create_jobs_queue(port, home)
    sys.stdout.write(
        f"AWS emulator up on https://127.0.0.1:{port} (container "
        f"{container_name(port)}); the worker's queue is {JOBS_QUEUE_NAME}.\n"
    )


def down(port: int) -> None:
    """Stop the emulator on `port`, if it runs. It keeps everything in memory."""
    if _is_running(port):
        _docker("stop", container_name(port), quiet=True)
        sys.stdout.write(f"AWS emulator on port {port} stopped.\n")


def run_with(command: Sequence[str], checkout: Path = ROOT) -> int:
    """Run `command` with an SDK pointed at this checkout's emulator."""
    environment = clean_environment(os.environ, emulator_port(checkout), Path.home())
    executable = shutil.which(command[0])
    if executable is None:
        raise EmulatorError(f"`{command[0]}` is not on PATH.")
    return subprocess.run(  # noqa: S603 - the caller's own command
        [executable, *command[1:]], env=dict(environment), check=False
    ).returncode


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("up")
    stop = commands.add_parser("down")
    stop.add_argument("--slot", type=int, choices=range(1, MAX_SLOT + 1))
    run = commands.add_parser("exec")
    run.add_argument("words", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        if args.command == "up":
            up()
        elif args.command == "down":
            down(port_of_slot(args.slot) if args.slot else emulator_port(ROOT))
        else:
            words: list[str] = [w for w in args.words if w != "--"][:]
            if not words:
                raise EmulatorError("`exec` needs a command after `--`.")
            return run_with(words)
    except EmulatorError as error:
        sys.stderr.write(f"emulator: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
