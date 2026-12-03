"""The embedder's real model: Voyage's `voyage-4-large` over its HTTP API. Documents are
embedded in the worker with nobody waiting: a failure is a failure of the job and the
queue gives it its next try, so there are no retries here. A turn's query is embedded in
the API with the pet's answer waiting: it has two seconds, and a failure is no memories
for that turn. An error carries only its reason, never the text that was sent, the key
or the provider's words, which can repeat either.
"""

import asyncio
import math
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal
from typing import cast

import httpx2

from twochi_application.ports import EmbedderError, EmbeddingReply
from twochi_domain.memory import EMBEDDING_DIMENSIONS, RECALL_QUERY_TIMEOUT

__all__ = ["DIMENSIONS", "MODEL", "VoyageEmbedder"]

MODEL = "voyage-4-large"
DIMENSIONS = EMBEDDING_DIMENSIONS
_URL = "https://api.voyageai.com/v1/embeddings"
# Dollars per million tokens, after the free allowance of the account.
_PRICE = Decimal("0.12")
_MILLION = Decimal(1_000_000)


class VoyageEmbedder:
    """The `Embedder` port on Voyage: documents in one batch and a turn's query alone,
    at the model's default 1024 dimensions. A query has its own, much shorter time: the
    pet's answer waits for it."""

    def __init__(
        self,
        api_key: str,
        *,
        timeout: timedelta = timedelta(seconds=20),
        query_timeout: timedelta = RECALL_QUERY_TIMEOUT,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._timeout = timeout.total_seconds()
        self._query_timeout = query_timeout.total_seconds()
        self._client = http_client or httpx2.AsyncClient()

    async def embed_documents(self, texts: Sequence[str]) -> EmbeddingReply:
        """The vectors of the texts, in their order; EmbedderError if they did not
        come."""
        if not texts:
            return EmbeddingReply((), MODEL, 0, Decimal(0))
        return await self._embed(texts, "document", self._timeout)

    async def embed_query(self, text: str) -> EmbeddingReply:
        """The vector of one text as a search; EmbedderError if it did not come in
        time."""
        return await self._embed([text], "query", self._query_timeout)

    async def _embed(
        self, texts: Sequence[str], input_type: str, limit: float
    ) -> EmbeddingReply:
        try:
            async with asyncio.timeout(limit):
                response = await self._client.post(
                    _URL,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={
                        "input": list(texts),
                        "model": MODEL,
                        "input_type": input_type,
                        "output_dimension": DIMENSIONS,
                        "truncation": False,
                    },
                )
        except TimeoutError:
            raise EmbedderError("timed out") from None
        except httpx2.HTTPError as error:
            raise EmbedderError(type(error).__name__) from None
        if response.status_code != 200:
            raise EmbedderError(f"status {response.status_code}")
        vectors, tokens = _read(response, len(texts))
        return EmbeddingReply(
            vectors=vectors,
            model=MODEL,
            tokens=tokens,
            cost_usd=tokens * _PRICE / _MILLION,
        )


def _read(
    response: httpx2.Response, expected: int
) -> tuple[tuple[tuple[float, ...], ...], int]:
    """The vectors by their index and the tokens used, or EmbedderError if the answer
    is not one vector of the right size per text."""
    try:
        body: object = response.json()
    except ValueError:
        raise EmbedderError("not json") from None
    if not isinstance(body, dict):
        raise EmbedderError("unexpected answer")
    fields = cast(dict[str, object], body)
    data, usage = fields.get("data"), fields.get("usage")
    if not isinstance(data, list) or not isinstance(usage, dict):
        raise EmbedderError("unexpected answer")
    tokens = cast(dict[str, object], usage).get("total_tokens")
    if not isinstance(tokens, int) or isinstance(tokens, bool):
        raise EmbedderError("unexpected answer")
    found: dict[int, tuple[float, ...]] = {}
    for item in cast(list[object], data):
        if not isinstance(item, dict):
            raise EmbedderError("unexpected answer")
        entry = cast(dict[str, object], item)
        index, vector = entry.get("index"), entry.get("embedding")
        if (
            not isinstance(index, int)
            or not 0 <= index < expected
            or index in found
            or not isinstance(vector, list)
            or len(cast(list[object], vector)) != DIMENSIONS
            or not all(_is_number(x) for x in cast(list[object], vector))
        ):
            raise EmbedderError("unexpected answer")
        found[index] = tuple(float(cast(float, x)) for x in cast(list[object], vector))
    if len(found) != expected:
        raise EmbedderError("unexpected answer")
    return tuple(found[i] for i in range(expected)), tokens


def _is_number(value: object) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
    )
