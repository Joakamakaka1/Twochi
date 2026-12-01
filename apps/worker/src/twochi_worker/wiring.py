"""Composition: the only module of the worker that reads configuration."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from twochi_agent.haiku_session_summarizer import HaikuSessionSummarizer
from twochi_data.database import PostgresDatabase
from twochi_domain.errors import TwochiError
from twochi_messaging.sqs import SqsClient, sqs_client
from twochi_worker.handler import handle_body

# A long poll waits this long; the SDK's read timeout must outlast it.
WAIT_SECONDS = 20
_READ_TIMEOUT_SECONDS = WAIT_SECONDS + 10.0


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TWOCHI_")

    # twochi_worker through the transaction pooler. Locally it comes from `just worker`
    # and the seed's dev password; in production from SSM with TWO-78.
    database_url: SecretStr | None = None
    # Only local Postgres, which serves no TLS, turns this off.
    database_require_tls: bool = True
    # The queue to read, a URL and not a secret.
    jobs_queue_url: str | None = None
    # The key of Anthropic's workspace: `dev` on a local machine, from the gitignored
    # .env; production gets it with TWO-78.
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias="ANTHROPIC_API_KEY"
    )


class WorkerConfigError(TwochiError):
    """A setting the worker cannot run without is missing."""


@dataclass(frozen=True, slots=True)
class Worker:
    """What the process runs: the queue to read and what handles each message."""

    client: SqsClient
    queue_url: str
    handle: Callable[[str], Awaitable[None]]
    database: PostgresDatabase


def build_worker() -> Worker:
    """Read the settings and build the worker. Without its settings it stops at once,
    saying which: what is queued stays queued."""
    settings = WorkerSettings()
    queue_url = (settings.jobs_queue_url or "").strip()
    if not queue_url:
        raise WorkerConfigError("TWOCHI_JOBS_QUEUE_URL is not set")
    url = settings.database_url
    dsn = (url.get_secret_value() or None) if url is not None else None
    if dsn is None:
        raise WorkerConfigError("TWOCHI_DATABASE_URL is not set")
    key = settings.anthropic_api_key
    api_key = key.get_secret_value().strip() if key is not None else ""
    if not api_key:
        raise WorkerConfigError("ANTHROPIC_API_KEY is not set")
    database = PostgresDatabase(dsn, require_tls=settings.database_require_tls)
    summarizer = HaikuSessionSummarizer(api_key)

    async def handle(body: str) -> None:
        await handle_body(body, db=database, summarizer=summarizer)

    return Worker(
        client=sqs_client(read_timeout=_READ_TIMEOUT_SECONDS),
        queue_url=queue_url,
        handle=handle,
        database=database,
    )
