"""The database the routes need: `ports.Database` and the history's, one transaction."""

from contextlib import AbstractAsyncContextManager
from typing import Protocol

from twochi_application.actors import UserActor
from twochi_application.history import HistoryTransaction
from twochi_application.ports import Transaction


class ApiTransaction(Transaction, HistoryTransaction, Protocol):
    """A transaction with the repositories of every use case a route calls."""


class ApiDatabase(Protocol):
    """A unit of work with RLS for the actor, handing out `ApiTransaction`s; both
    `ports.Database` and `history.HistoryDatabase` accept it."""

    def transaction(
        self, actor: UserActor
    ) -> AbstractAsyncContextManager[ApiTransaction]:
        """Open a transaction that applies RLS with the actor's role and claims."""
        ...
