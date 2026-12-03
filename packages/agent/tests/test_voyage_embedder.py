"""The embedder's real model, Voyage's `voyage-4-large`, against a fake Voyage API on
the HTTP transport: the request it sends, how it reads the answer and what it does when
Voyage fails. No real call."""

import asyncio
import json
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx2
import pytest

from twochi_agent.voyage_embedder import DIMENSIONS, MODEL, VoyageEmbedder
from twochi_application.ports import EmbedderError

pytestmark = pytest.mark.anyio

KEY = "pa-secret-test-key"


def vector(seed: float) -> list[float]:
    return [seed] * DIMENSIONS


def answer(
    *vectors: list[float], tokens: int = 40, order: list[int] | None = None
) -> httpx2.Response:
    indexes = order if order is not None else list(range(len(vectors)))
    return httpx2.Response(
        200,
        json={
            "object": "list",
            "data": [
                {"object": "embedding", "embedding": v, "index": i}
                for v, i in zip(vectors, indexes, strict=True)
            ],
            "model": "voyage-4-large",
            "usage": {"total_tokens": tokens},
        },
    )


class FakeVoyage:
    """Answers every request with the same reply and keeps every request."""

    def __init__(self, reply: httpx2.Response | None = None, *, slow: bool = False):
        self.reply = reply if reply is not None else answer(vector(0.5))
        self.slow = slow
        self.requests: list[httpx2.Request] = []

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.slow:
            await asyncio.sleep(5)
        return self.reply

    def embedder(self, *, timeout: timedelta = timedelta(seconds=20)) -> VoyageEmbedder:
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(self.handle))
        return VoyageEmbedder(KEY, timeout=timeout, http_client=client)

    def body(self) -> dict[str, Any]:
        return json.loads(self.requests[0].content)


async def test_the_request_embeds_documents_in_one_batch_with_the_large_model() -> None:
    voyage = FakeVoyage(answer(vector(0.1), vector(0.2)))

    await voyage.embedder().embed_documents(
        ["Bruno tiene un perro.", "Le gusta el mar."]
    )

    (request,) = voyage.requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.voyageai.com/v1/embeddings"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert voyage.body() == {
        "input": ["Bruno tiene un perro.", "Le gusta el mar."],
        "model": "voyage-4-large",
        "input_type": "document",
        "output_dimension": 1024,
        "truncation": False,
    }
    assert MODEL == "voyage-4-large"


async def test_the_vectors_come_back_in_the_order_of_the_texts() -> None:
    voyage = FakeVoyage(answer(vector(0.2), vector(0.1), order=[1, 0]))

    reply = await voyage.embedder().embed_documents(["a", "b"])

    assert reply.vectors == (tuple(vector(0.1)), tuple(vector(0.2)))
    assert reply.model == "voyage-4-large"


async def test_the_reply_says_what_it_cost() -> None:
    voyage = FakeVoyage(answer(vector(0.1), tokens=2_000_000))

    reply = await voyage.embedder().embed_documents(["a"])

    assert reply.tokens == 2_000_000
    # $0.12 per million tokens.
    assert reply.cost_usd == Decimal("0.24")


async def test_no_texts_is_no_request() -> None:
    voyage = FakeVoyage()

    reply = await voyage.embedder().embed_documents([])

    assert reply.vectors == ()
    assert voyage.requests == []


@pytest.mark.parametrize("status", [400, 401, 429, 500, 503])
async def test_an_api_error_is_a_failure_of_the_port_without_retries(
    status: int,
) -> None:
    voyage = FakeVoyage(
        httpx2.Response(status, json={"detail": f"Provided API key is {KEY}"})
    )

    with pytest.raises(EmbedderError) as raised:
        await voyage.embedder().embed_documents(["Bruno tiene un perro."])

    assert len(voyage.requests) == 1
    # Neither the key nor the text nor the provider's words travel in the error.
    assert KEY not in repr(raised.value)
    assert "perro" not in repr(raised.value)


@pytest.mark.parametrize(
    "reply",
    [
        httpx2.Response(200, text="not json"),
        httpx2.Response(200, json={}),
        httpx2.Response(200, json={"data": [], "usage": {"total_tokens": 1}}),
        httpx2.Response(
            200,
            json={
                "data": [{"embedding": [0.1] * 3, "index": 0}],
                "usage": {"total_tokens": 1},
            },
        ),
        httpx2.Response(
            200,
            json={
                "data": [{"embedding": ["x"] * DIMENSIONS, "index": 0}],
                "usage": {"total_tokens": 1},
            },
        ),
        httpx2.Response(
            200,
            json={
                "data": [{"embedding": [0.1] * DIMENSIONS, "index": 5}],
                "usage": {"total_tokens": 1},
            },
        ),
        httpx2.Response(
            200,
            json={"data": [{"embedding": [0.1] * DIMENSIONS, "index": 0}]},
        ),
    ],
)
async def test_an_answer_that_is_not_one_vector_of_1024_per_text_is_a_failure(
    reply: httpx2.Response,
) -> None:
    voyage = FakeVoyage(reply)

    with pytest.raises(EmbedderError):
        await voyage.embedder().embed_documents(["a"])


async def test_a_vector_with_a_number_that_is_not_finite_is_a_failure() -> None:
    body = (
        '{"data": [{"embedding": [NaN%s], "index": 0}], "usage": {"total_tokens": 1}}'
    )
    voyage = FakeVoyage(httpx2.Response(200, text=body % ", 0.1" * (DIMENSIONS - 1)))

    with pytest.raises(EmbedderError):
        await voyage.embedder().embed_documents(["a"])


async def test_an_answer_with_another_number_of_vectors_than_texts_is_a_failure() -> (
    None
):
    voyage = FakeVoyage(answer(vector(0.1)))

    with pytest.raises(EmbedderError):
        await voyage.embedder().embed_documents(["a", "b"])


async def test_a_call_that_takes_too_long_is_a_failure() -> None:
    voyage = FakeVoyage(slow=True)

    with pytest.raises(EmbedderError):
        await voyage.embedder(timeout=timedelta(seconds=0.1)).embed_documents(["a"])


# The query of a turn (TWO-75): one text, the same model, `input_type` `query`, and two
# seconds to answer, since the pet's answer waits for it.


def query_embedder(voyage: FakeVoyage, **options: Any) -> VoyageEmbedder:
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(voyage.handle))
    return VoyageEmbedder(KEY, http_client=client, **options)


async def test_the_query_is_one_text_with_the_query_input_type() -> None:
    voyage = FakeVoyage(answer(vector(0.3)))

    reply = await query_embedder(voyage).embed_query("¿Cómo se llamaba mi perro?")

    (request,) = voyage.requests
    assert str(request.url) == "https://api.voyageai.com/v1/embeddings"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert voyage.body() == {
        "input": ["¿Cómo se llamaba mi perro?"],
        "model": "voyage-4-large",
        "input_type": "query",
        "output_dimension": 1024,
        "truncation": False,
    }
    assert reply.vectors == (tuple(vector(0.3)),)
    assert reply.model == "voyage-4-large"
    assert reply.tokens == 40


async def test_a_query_that_takes_more_than_two_seconds_is_a_failure() -> None:
    voyage = FakeVoyage(slow=True)
    embedder = query_embedder(voyage, timeout=timedelta(seconds=20))

    started = asyncio.get_running_loop().time()
    with pytest.raises(EmbedderError):
        await embedder.embed_query("hola")

    # Within the query's own two seconds, not the twenty of the documents.
    assert asyncio.get_running_loop().time() - started < 3


async def test_the_time_a_query_has_can_be_set() -> None:
    voyage = FakeVoyage(slow=True)

    with pytest.raises(EmbedderError):
        await query_embedder(voyage, query_timeout=timedelta(seconds=0.1)).embed_query(
            "hola"
        )


@pytest.mark.parametrize("status", [401, 429, 500])
async def test_a_failed_query_is_a_failure_of_the_port_that_says_nothing_of_it(
    status: int,
) -> None:
    voyage = FakeVoyage(httpx2.Response(status, json={"detail": f"key {KEY}"}))

    with pytest.raises(EmbedderError) as raised:
        await query_embedder(voyage).embed_query("Mi perro se llama Lúa")

    assert len(voyage.requests) == 1
    assert KEY not in repr(raised.value)
    assert "Lúa" not in repr(raised.value)


async def test_a_query_answered_with_two_vectors_is_a_failure() -> None:
    voyage = FakeVoyage(answer(vector(0.1), vector(0.2)))

    with pytest.raises(EmbedderError):
        await query_embedder(voyage).embed_query("hola")
