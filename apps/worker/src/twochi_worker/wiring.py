"""Composition: the only module of the worker that reads configuration."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from twochi_agent.haiku_memory_extractor import HaikuMemoryExtractor
from twochi_agent.haiku_session_summarizer import HaikuSessionSummarizer
from twochi_agent.voyage_embedder import VoyageEmbedder
from twochi_application.memories import sweep
from twochi_application.ports import InputScreen
from twochi_data.database import PostgresDatabase
from twochi_domain.errors import TwochiError
from twochi_guardrails.bedrock import BedrockInputScreen, bedrock_runtime_client
from twochi_messaging.sqs import SqsClient, SqsJobQueue, sqs_client
from twochi_worker.handler import handle_body

# A long poll waits this long; the SDK's read timeout must outlast it.
WAIT_SECONDS = 20
_READ_TIMEOUT_SECONDS = WAIT_SECONDS + 10.0
# The cloud sweeps every fifteen minutes (TWO-78); the local worker does the same.
SWEEP_EVERY_SECONDS = 15 * 60.0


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
    # Voyage's `dev` key, from the same .env; production gets it with TWO-78.
    voyage_api_key: SecretStr | None = Field(
        default=None, validation_alias="VOYAGE_API_KEY"
    )
    # Whether to screen what people say with Bedrock Guardrails, in shadow. Off until
    # the worker's role may call it (TWO-78); locally it needs real AWS credentials.
    screening_enabled: bool = False
    # Seconds between sweeps; only a local run changes it, to see memories sooner.
    sweep_every_seconds: float = SWEEP_EVERY_SECONDS


class WorkerConfigError(TwochiError):
    """A setting the worker cannot run without is missing."""


class SystemClock:
    """The `Clock` port on the system clock: the only place that reads it."""

    def now(self) -> datetime:
        return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Worker:
    """What the process runs: the queue to read, what handles each message and the
    sweep that enqueues the extraction of the conversations left alone."""

    client: SqsClient
    queue_url: str
    handle: Callable[[str], Awaitable[None]]
    sweep: Callable[[], Awaitable[int]]
    sweep_every_seconds: float
    database: PostgresDatabase


def build_screen(settings: WorkerSettings) -> InputScreen | None:
    """The screen of the messages of the person, or None while screening is off."""
    if not settings.screening_enabled:
        return None
    return BedrockInputScreen(bedrock_runtime_client())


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
    voyage = settings.voyage_api_key
    voyage_key = voyage.get_secret_value().strip() if voyage is not None else ""
    if not voyage_key:
        raise WorkerConfigError("VOYAGE_API_KEY is not set")
    database = PostgresDatabase(dsn, require_tls=settings.database_require_tls)
    summarizer = HaikuSessionSummarizer(api_key)
    extractor = HaikuMemoryExtractor(api_key)
    embedder = VoyageEmbedder(voyage_key)
    clock = SystemClock()
    screen = build_screen(settings)
    client = sqs_client(read_timeout=_READ_TIMEOUT_SECONDS)
    queue = SqsJobQueue(client, queue_url)

    async def handle(body: str) -> None:
        await handle_body(
            body,
            db=database,
            summarizer=summarizer,
            extractor=extractor,
            embedder=embedder,
            clock=clock,
            screen=screen,
        )

    async def run_sweep() -> int:
        return await sweep(db=database, queue=queue, clock=clock)

    return Worker(
        client=client,
        queue_url=queue_url,
        handle=handle,
        sweep=run_sweep,
        sweep_every_seconds=settings.sweep_every_seconds,
        database=database,
    )
