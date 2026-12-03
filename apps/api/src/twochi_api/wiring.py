"""Composition: the only module that reads configuration. Runs once per Lambda start."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import FastAPI
from jwt import PyJWKClient
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from twochi_agent.dev_voice import DevPetVoice
from twochi_agent.pydantic_ai_voice import PydanticAiPetVoice
from twochi_agent.voyage_embedder import VoyageEmbedder
from twochi_api.app import NoJobQueue, create_app
from twochi_api.auth import TokenVerifier
from twochi_application.ports import Clock, Embedder, JobQueue, PetVoice
from twochi_data.database import PostgresDatabase
from twochi_messaging.sqs import SqsJobQueue, sqs_client


class ApiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TWOCHI_")

    # Project URL, such as https://<ref>.supabase.co. Not a secret.
    supabase_url: str
    jwt_audience: str = "authenticated"
    # twochi_api through the transaction pooler, for local development. Production
    # must not set it in the Lambda environment, which CI roles read (ADR 0003, 0005):
    # it comes from SSM with TWO-32. Without it, the routes that read the game answer
    # 503 database_unavailable and the rest still work.
    database_url: SecretStr | None = None
    # Only local Postgres, which serves no TLS, turns this off.
    database_require_tls: bool = True
    # Where the API runs. Production is the default, so a deployment that forgets it
    # never gets what only a local machine may have, such as the development voice.
    environment: Literal["local", "production"] = "production"
    # The key of Anthropic's workspace: `dev` on a local machine, from the gitignored
    # .env through uvicorn's --env-file; production gets it with TWO-78. Without it,
    # there is no real voice.
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias="ANTHROPIC_API_KEY"
    )
    # Voyage's key, for the pet to recall what it was told: `dev` on a local machine,
    # from the same .env; production gets it with TWO-78. Without it, the pet answers
    # with no memories.
    voyage_api_key: SecretStr | None = Field(
        default=None, validation_alias="VOYAGE_API_KEY"
    )
    # The worker's queue (a URL, not a secret). Locally `just up` makes it in the AWS
    # emulator and `just api` reads it; production gets it with TWO-78. Without it, the
    # jobs a turn leaves behind are dropped.
    jobs_queue_url: str | None = None


class SystemClock:
    """The `Clock` port on the system clock: the only place that reads it."""

    def now(self) -> datetime:
        return datetime.now(UTC)


def build_voice(settings: ApiSettings, clock: Clock) -> PetVoice | None:
    """The pet's voice: the real one with Anthropic's key; without it, the development
    one on a local machine, and none in production, which leaves the chat answering
    503."""
    key = settings.anthropic_api_key
    if key is not None and key.get_secret_value().strip():
        return PydanticAiPetVoice(key.get_secret_value().strip(), clock=clock)
    # Two signals, not one: a deployment that sets `local` by mistake still talks to
    # Supabase over verified TLS, and the development voice stays off.
    if settings.environment == "local" and not settings.database_require_tls:
        return DevPetVoice(environment=settings.environment)
    return None


def build_embedder(settings: ApiSettings) -> Embedder | None:
    """What embeds the pet's query to recall: Voyage with its key, and none without it,
    which leaves the pet answering with no memories."""
    key = settings.voyage_api_key
    if key is not None and key.get_secret_value().strip():
        return VoyageEmbedder(key.get_secret_value().strip())
    return None


def build_queue(settings: ApiSettings) -> JobQueue:
    """The worker's queue, or one that drops every job when none is configured."""
    url = (settings.jobs_queue_url or "").strip()
    if not url:
        return NoJobQueue()
    # The client finds its endpoint and credentials where AWS tells: in the cloud its
    # role, locally the emulator's variables.
    return SqsJobQueue(sqs_client(), url)


def build_app() -> FastAPI:
    """Read the settings and build the app with the JWKS client cached in memory."""
    settings = ApiSettings()  # pyright: ignore[reportCallIssue]
    auth_url = f"{settings.supabase_url.rstrip('/')}/auth/v1"
    # Keys are cached for the life of the process; an unknown kid refetches the set.
    jwks = PyJWKClient(f"{auth_url}/.well-known/jwks.json", lifespan=3600, timeout=2)
    verifier = TokenVerifier(
        issuer=auth_url,
        audience=settings.jwt_audience,
        signing_key=jwks.get_signing_key_from_jwt,
    )
    # The connection opens on first use, so a missing or wrong URL never stops startup.
    # A blank value counts as unset: an empty DSN would make asyncpg try libpq's
    # defaults (localhost:5432) instead of answering unavailable.
    url = settings.database_url
    dsn = (url.get_secret_value() or None) if url is not None else None
    db = PostgresDatabase(dsn, require_tls=settings.database_require_tls)
    clock = SystemClock()
    return create_app(
        verifier,
        db=db,
        clock=clock,
        voice=build_voice(settings, clock),
        queue=build_queue(settings),
        embedder=build_embedder(settings),
    )
