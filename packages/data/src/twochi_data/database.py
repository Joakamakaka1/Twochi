"""The `Database` port on Postgres with asyncpg, through Supabase's transaction pooler.

Every transaction runs as `authenticated` with the caller's JWT claims (option B of
Datos y vectores): the same RLS policies guard the browser and the API, and a query that
forgets its filter still cannot cross couples. Nothing here runs outside a transaction.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from twochi_application.actors import Actor, SystemActor
from twochi_application.ports import DatabaseUnavailableError
from twochi_data.affinities import PostgresAffinityRepository
from twochi_data.chat import PostgresChatRepository, PostgresPersonaVersionRepository
from twochi_data.events import PostgresPetEventRepository
from twochi_data.feedback import PostgresFeedbackRepository
from twochi_data.history import PostgresMessageHistoryRepository
from twochi_data.memories import PostgresMemoryRepository
from twochi_data.persona import PostgresPersonaTraitRepository
from twochi_data.pets import PostgresPetRepository
from twochi_data.recollections import PostgresRecollectionRepository
from twochi_data.screenings import PostgresScreeningRepository
from twochi_data.sessions import PostgresSessionRepository
from twochi_data.sql import (
    CONNECT_ERRORS,
    Connection,
    Transaction,
    connect,
    connection_lost,
)
from twochi_data.style_samples import PostgresStyleSampleRepository

_log = logging.getLogger(__name__)


class PostgresTransaction:
    """The repositories bound to one open connection and transaction."""

    def __init__(self, connection: Connection) -> None:
        self._pets = PostgresPetRepository(connection)
        self._events = PostgresPetEventRepository(connection)
        self._affinities = PostgresAffinityRepository(connection)
        self._traits = PostgresPersonaTraitRepository(connection)
        self._style_samples = PostgresStyleSampleRepository(connection)
        self._persona_versions = PostgresPersonaVersionRepository(connection)
        self._chat = PostgresChatRepository(connection)
        self._sessions = PostgresSessionRepository(connection)
        self._screenings = PostgresScreeningRepository(connection)
        self._history = PostgresMessageHistoryRepository(connection)
        self._memories = PostgresMemoryRepository(connection)
        self._feedback = PostgresFeedbackRepository(connection)
        self._recollections = PostgresRecollectionRepository(connection)

    @property
    def pets(self) -> PostgresPetRepository:
        return self._pets

    @property
    def events(self) -> PostgresPetEventRepository:
        return self._events

    @property
    def affinities(self) -> PostgresAffinityRepository:
        return self._affinities

    @property
    def traits(self) -> PostgresPersonaTraitRepository:
        return self._traits

    @property
    def style_samples(self) -> PostgresStyleSampleRepository:
        return self._style_samples

    @property
    def persona_versions(self) -> PostgresPersonaVersionRepository:
        return self._persona_versions

    @property
    def chat(self) -> PostgresChatRepository:
        return self._chat

    @property
    def sessions(self) -> PostgresSessionRepository:
        return self._sessions

    @property
    def screenings(self) -> PostgresScreeningRepository:
        return self._screenings

    @property
    def memories(self) -> PostgresMemoryRepository:
        return self._memories

    @property
    def history(self) -> PostgresMessageHistoryRepository:
        return self._history

    @property
    def feedback(self) -> PostgresFeedbackRepository:
        return self._feedback

    @property
    def recollections(self) -> PostgresRecollectionRepository:
        return self._recollections


class PostgresDatabase:
    """One connection per Lambda container, opened on first use and reopened if lost.

    Without a `dsn` every transaction fails as unavailable, never trying libpq's
    defaults: the API still starts and answers the routes that need no game data.
    TLS is required unless `require_tls` is turned off, which only local Postgres needs.
    """

    def __init__(self, dsn: str | None, *, require_tls: bool = True) -> None:
        self._dsn = dsn
        self._require_tls = require_tls
        self._connection: Connection | None = None
        # Requests queue for the single connection instead of interleaving on it.
        self._lock = asyncio.Lock()

    async def _connected(self) -> Connection:
        if self._dsn is None:
            raise DatabaseUnavailableError
        if self._connection is None or self._connection.is_closed():
            try:
                self._connection = await connect(
                    self._dsn, require_tls=self._require_tls
                )
            except CONNECT_ERRORS as error:
                # Only the type: it tells a refused certificate from an outage, and
                # asyncpg's messages can name the role or the host.
                _log.error("database connect failed: %s", type(error).__name__)
                raise DatabaseUnavailableError from error
        return self._connection

    @asynccontextmanager
    async def transaction(self, actor: Actor) -> AsyncGenerator[PostgresTransaction]:
        """Open a transaction that applies RLS for the actor.

        A person's runs as `authenticated` with the claims of their token. A job's
        keeps the role the connection logged in with, the worker's, which has its own
        policies.

        A connection lost while beginning is replaced once, since nothing ran yet. One
        lost later is unavailable and never retried: what ran is unknown.
        """
        async with self._lock:
            connection, transaction = await self._begin(actor)
            try:
                yield PostgresTransaction(connection)
            except Exception as error:
                await _rollback_quietly(transaction)
                await self._raise_if_lost(connection, error)
                raise
            except BaseException:
                # Cancellation and exits pass through untouched, after the rollback.
                await _rollback_quietly(transaction)
                raise
            try:
                await transaction.commit()
            except Exception as error:
                await self._raise_if_lost(connection, error)
                raise

    async def _begin(self, actor: Actor) -> tuple[Connection, Transaction]:
        for attempt in range(2):
            connection = await self._connected()
            transaction = connection.begin()
            try:
                await transaction.start()
                if not isinstance(actor, SystemActor):
                    # Both are `local`: they end with the transaction, as the pooler
                    # needs.
                    await connection.execute("set local role authenticated")
                    await connection.execute(
                        "select set_config('request.jwt.claims', $1, true)",
                        json.dumps(dict(actor.claims)),
                    )
            except Exception as error:
                if not connection_lost(connection, error):
                    await _rollback_quietly(transaction)
                    raise
                await self._forget(connection, error)
                if attempt == 1:
                    raise DatabaseUnavailableError from error
            else:
                return connection, transaction
        raise AssertionError("unreachable")  # pragma: no cover

    async def _raise_if_lost(self, connection: Connection, error: Exception) -> None:
        if connection_lost(connection, error):
            await self._forget(connection, error)
            raise DatabaseUnavailableError from error

    async def _forget(self, connection: Connection, error: Exception) -> None:
        # The next transaction opens a new connection. A timed-out one is still open,
        # so it is closed; a dead one is left to asyncpg, since closing a socket the
        # server already reset only raises again.
        self._connection = None
        if isinstance(error, TimeoutError):
            with contextlib.suppress(Exception):
                await connection.close()

    async def close(self) -> None:
        """Close the connection, if one is open."""
        if self._connection is not None:
            await self._connection.close()
            self._connection = None


async def _rollback_quietly(transaction: Transaction) -> None:
    # On a lost connection the rollback fails too; the original error is what matters.
    with contextlib.suppress(Exception):
        await transaction.rollback()
