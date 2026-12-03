"""Routes. Each one translates the request, calls one function and translates back."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, Path, Query, Request, Response
from fastapi.sse import EventSourceResponse
from pydantic import BaseModel, Field

from twochi_api import problems
from twochi_api.auth import AUTH_HEADER, Principal, TokenVerifier
from twochi_api.care import CareActionIn, CareActionOut, care_command, care_out
from twochi_api.chat import (
    MAX_MESSAGE_ID,
    ChatUnavailableError,
    FeedbackIn,
    FeedbackOut,
    MessageExchangeOut,
    MessagesOut,
    TurnIn,
    TurnOut,
    exchange_out,
    feedback_command,
    feedback_out,
    messages_out,
    turn_command,
    turn_out,
)
from twochi_api.home import HomeOut, home_out
from twochi_api.memories import (
    MemoriesOut,
    MemoryOut,
    VisibilityIn,
    forget_command,
    memories_out,
    memory_out,
    visibility_command,
)
from twochi_api.persona import (
    PersonaOut,
    StyleSampleIn,
    StyleSampleOut,
    TraitChangeIn,
    TraitIn,
    TraitOut,
    add_command,
    change_command,
    persona_out,
    sample_command,
    sample_out,
    trait_out,
)
from twochi_api.problems import documented_problem
from twochi_api.sse import serve_events
from twochi_api.tastes import (
    TasteIn,
    TasteOut,
    TastesOut,
    rate_command,
    taste_out,
    tastes_out,
)
from twochi_application.actors import UserActor
from twochi_application.care import apply_care_action
from twochi_application.chat import stream_turn, take_turn
from twochi_application.history import (
    get_message,
    give_feedback,
    list_messages,
)
from twochi_application.home import get_home
from twochi_application.jobs import Job
from twochi_application.persona import (
    DeletePersonaTrait,
    DeleteStyleSample,
    add_persona_trait,
    add_style_sample,
    change_persona_trait,
    delete_persona_trait,
    delete_style_sample,
    get_persona,
)
from twochi_application.ports import Clock, Database, Embedder, JobQueue, PetVoice
from twochi_application.recollections import (
    change_memory_visibility,
    forget_memory,
    list_recollections,
)
from twochi_application.tastes import get_my_tastes, rate_taste
from twochi_domain.catalog import ActivityKey, FoodKey
from twochi_domain.ids import PetId, StyleSampleId, TraitId, UserId

# How often a turn that is streaming says it is still there while the pet thinks: well
# under what a proxy or a gateway waits before it takes a connection for dead.
STREAM_HEARTBEAT_SECONDS = 10.0


class NoJobQueue:
    """The `JobQueue` of an API with no worker wired: it drops every job."""

    async def enqueue(self, job: Job) -> None:
        """Do nothing."""
        del job


class Health(BaseModel):
    status: str


class PingRequest(BaseModel):
    nonce: str = Field(min_length=1, max_length=64)


class PingResponse(BaseModel):
    user_id: UUID
    nonce: str


def create_app(
    verifier: TokenVerifier,
    *,
    db: Database,
    clock: Clock,
    voice: PetVoice | None = None,
    queue: JobQueue | None = None,
    embedder: Embedder | None = None,
    stream_heartbeat: float = STREAM_HEARTBEAT_SECONDS,
) -> FastAPI:
    """Build the API around a configured token verifier and the adapters it needs.

    Without a voice, the chat answers 503 and every other route still works. Without a
    queue, the slow work a turn leaves behind is dropped: no worker is wired yet.
    Without an embedder, the pet answers with no memories.
    `stream_heartbeat` is the seconds between the heartbeats of a streamed turn.
    """
    jobs: JobQueue = queue if queue is not None else NoJobQueue()
    app = FastAPI(
        title="Twochi API",
        openapi_url="/api/openapi.json",
        docs_url=None,
        redoc_url=None,
    )
    problems.install(app)

    def principal(
        auth: Annotated[str | None, Header(alias=AUTH_HEADER)] = None,
    ) -> Principal:
        return verifier.verify(auth)

    # The decorators register the routes; pyright cannot see that use.
    @app.get("/api/health")
    def health() -> Health:  # pyright: ignore[reportUnusedFunction]
        return Health(status="ok")

    # Edge probe: an authenticated POST with a body proves the CloudFront to Lambda
    # path (OAC signature, body hash, JWT header) end to end. The smoke test uses it.
    @app.post("/api/pings")
    def ping(  # pyright: ignore[reportUnusedFunction]
        body: PingRequest, who: Annotated[Principal, Depends(principal)]
    ) -> PingResponse:
        return PingResponse(user_id=who.user_id, nonce=body.nonce)

    # Casa is one view per caller: `me` keeps the collection noun plural.
    @app.get("/api/homes/me")
    async def home(  # pyright: ignore[reportUnusedFunction]
        who: Annotated[Principal, Depends(principal)],
    ) -> HomeOut:
        home = await get_home(_actor(who), db=db, clock=clock)
        return home_out(home, chat_available=voice is not None)

    # A refusal is a 200 with `applied: false`: the front animates it.
    @app.post("/api/pets/{pet_id}/care-actions")
    async def care_action(  # pyright: ignore[reportUnusedFunction]
        pet_id: UUID,
        body: CareActionIn,
        who: Annotated[Principal, Depends(principal)],
    ) -> CareActionOut:
        command = care_command(_actor(who), pet_id, body)
        return care_out(await apply_care_action(command, db=db, clock=clock))

    # Only the caller's own tastes: no route reads those of the pet they care for,
    # which they discover by caring (ADR 0015).
    @app.get("/api/tastes/me")
    async def my_tastes(  # pyright: ignore[reportUnusedFunction]
        who: Annotated[Principal, Depends(principal)],
    ) -> TastesOut:
        return tastes_out(await get_my_tastes(_actor(who), db=db))

    @app.put("/api/tastes/me/{item_key}")
    async def rate(  # pyright: ignore[reportUnusedFunction]
        item_key: FoodKey | ActivityKey,
        body: TasteIn,
        who: Annotated[Principal, Depends(principal)],
    ) -> TasteOut:
        command = rate_command(_actor(who), item_key, body)
        return taste_out(await rate_taste(command, db=db, clock=clock))

    # The Ficha: both tabs as the caller sees them. Their own tastes stay in
    # /api/tastes/me, and a partner's sensitive topics never come.
    @app.get("/api/personas/me")
    async def my_persona(  # pyright: ignore[reportUnusedFunction]
        who: Annotated[Principal, Depends(principal)],
    ) -> PersonaOut:
        return persona_out(await get_persona(_actor(who), db=db))

    # The perspective is the one the caller has on the pet: `self` on the pet that
    # represents them, `partner` on the one they care for.
    @app.post(
        "/api/pets/{pet_id}/persona-traits",
        status_code=201,
        responses={
            422: documented_problem(
                "The trait is not accepted: `traits_full` when its author already has "
                "as many on this pet as fit.",
                "invalid_request",
                "category_not_allowed",
                "idempotency_key_reused",
                "traits_full",
            )
        },
    )
    async def add_trait(  # pyright: ignore[reportUnusedFunction]
        pet_id: UUID,
        body: TraitIn,
        who: Annotated[Principal, Depends(principal)],
    ) -> TraitOut:
        command = add_command(_actor(who), pet_id, body)
        return trait_out(await add_persona_trait(command, db=db, clock=clock))

    # Edit (the author) or switch (the person the trait is about), by who calls.
    @app.patch("/api/persona-traits/{trait_id}")
    async def change_trait(  # pyright: ignore[reportUnusedFunction]
        trait_id: UUID,
        body: TraitChangeIn,
        who: Annotated[Principal, Depends(principal)],
    ) -> TraitOut:
        command = change_command(_actor(who), trait_id, body)
        return trait_out(await change_persona_trait(command, db=db))

    @app.delete("/api/persona-traits/{trait_id}", status_code=204)
    async def delete_trait(  # pyright: ignore[reportUnusedFunction]
        trait_id: UUID,
        who: Annotated[Principal, Depends(principal)],
    ) -> Response:
        command = DeletePersonaTrait(actor=_actor(who), trait_id=TraitId(trait_id))
        await delete_persona_trait(command, db=db, clock=clock)
        return Response(status_code=204)

    # Only on the pet that represents the caller; nobody else ever sees them.
    @app.post("/api/pets/{pet_id}/style-samples", status_code=201)
    async def add_sample(  # pyright: ignore[reportUnusedFunction]
        pet_id: UUID,
        body: StyleSampleIn,
        who: Annotated[Principal, Depends(principal)],
    ) -> StyleSampleOut:
        command = sample_command(_actor(who), pet_id, body)
        return sample_out(await add_style_sample(command, db=db, clock=clock))

    @app.delete("/api/style-samples/{sample_id}", status_code=204)
    async def delete_sample(  # pyright: ignore[reportUnusedFunction]
        sample_id: UUID,
        who: Annotated[Principal, Depends(principal)],
    ) -> Response:
        command = DeleteStyleSample(
            actor=_actor(who), sample_id=StyleSampleId(sample_id)
        )
        await delete_style_sample(command, db=db, clock=clock)
        return Response(status_code=204)

    # One turn of the chat: in JSON, or by events when the caller accepts
    # `text/event-stream` (TWO-71). A retry with the key gets the stored turn, or a 409
    # while the first is still in flight; what refuses the message is a problem in both,
    # as it is raised before the first event.
    @app.post(
        "/api/pets/{pet_id}/turns",
        response_model=TurnOut,
        responses={
            200: {
                "description": "The turn in JSON, or with `Accept: text/event-stream` "
                "a stream of events: `estado` (emotion and clip, before the text), "
                "`texto` (the text so far, whole words), then `fin` (the turn, with "
                "its buttons) or `reemplazo` (the fixed phrase in place of what was "
                "shown). Both carry the JSON turn. Comments are the open connection "
                "and a heartbeat every 10 s.",
                "content": {"text/event-stream": {"schema": {"type": "string"}}},
            }
        },
    )
    async def turn(  # pyright: ignore[reportUnusedFunction]
        pet_id: UUID,
        body: TurnIn,
        who: Annotated[Principal, Depends(principal)],
        request: Request,
    ) -> Response | TurnOut:
        if voice is None:
            raise ChatUnavailableError
        command = turn_command(_actor(who), pet_id, body)
        if accepts_stream(request):
            events = await stream_turn(
                command,
                db=db,
                voice=voice,
                queue=jobs,
                clock=clock,
                embedder=embedder,
            )
            return EventSourceResponse(
                serve_events(events, heartbeat=stream_heartbeat),
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
        return turn_out(
            await take_turn(
                command,
                db=db,
                voice=voice,
                queue=jobs,
                clock=clock,
                embedder=embedder,
            )
        )

    # The caller's whole history with the pet, a page at a time: the newest, or the one
    # before the message `before`. Only their own conversations are ever readable.
    @app.get("/api/pets/{pet_id}/messages")
    async def messages(  # pyright: ignore[reportUnusedFunction]
        pet_id: UUID,
        who: Annotated[Principal, Depends(principal)],
        before: Annotated[int | None, Query(ge=1, le=MAX_MESSAGE_ID)] = None,
    ) -> MessagesOut:
        page = await list_messages(
            _actor(who), PetId(pet_id), before=before, db=db, clock=clock
        )
        return messages_out(page)

    # A message by the key it was sent with, to recover the pet's answer after a cut.
    @app.get(
        "/api/pets/{pet_id}/messages/{client_message_id}",
        responses={
            404: documented_problem(
                "No such message of the caller's on this pet.", "not_found"
            )
        },
    )
    async def message(  # pyright: ignore[reportUnusedFunction]
        pet_id: UUID,
        client_message_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")],
        who: Annotated[Principal, Depends(principal)],
    ) -> MessageExchangeOut:
        found = await get_message(
            _actor(who), PetId(pet_id), client_message_id, db=db, clock=clock
        )
        return exchange_out(found)

    # «Eso no lo diría» or «me encanta», one per answer and person: again replaces.
    @app.post(
        "/api/messages/{message_id}/feedback",
        responses={
            404: documented_problem(
                "No such answer of the caller's: unknown, not a pet's or someone "
                "else's.",
                "not_found",
            )
        },
    )
    async def feedback(  # pyright: ignore[reportUnusedFunction]
        message_id: Annotated[int, Path(ge=1, le=MAX_MESSAGE_ID)],
        body: FeedbackIn,
        who: Annotated[Principal, Depends(principal)],
    ) -> FeedbackOut:
        command = feedback_command(_actor(who), message_id, body)
        return feedback_out(
            message_id, await give_feedback(command, db=db, clock=clock)
        )

    # Recuerdos: what the caller told the pet they care for, and apart from it, in
    # read only, what their partner shared with their own pet. Never the partner's
    # private ones.
    @app.get("/api/memories")
    async def memories(  # pyright: ignore[reportUnusedFunction]
        who: Annotated[Principal, Depends(principal)],
    ) -> MemoriesOut:
        return memories_out(await list_recollections(_actor(who), db=db))

    # Share a memory with the couple or take it back: only who told it, while it is
    # active. Setting what it already is changes nothing.
    @app.patch(
        "/api/memories/{memory_id}",
        responses={
            404: documented_problem(
                "No such memory of the caller's to change: unknown, retired, told by "
                "their partner or of another couple.",
                "not_found",
            )
        },
    )
    async def share_memory(  # pyright: ignore[reportUnusedFunction]
        memory_id: UUID,
        body: VisibilityIn,
        who: Annotated[Principal, Depends(principal)],
    ) -> MemoryOut:
        command = visibility_command(_actor(who), memory_id, body)
        return memory_out(await change_memory_visibility(command, db=db))

    # «Olvida esto»: only who told the memory, while it is active. It is retired with
    # what it came from and what cites it; the messages stay in the caller's history.
    @app.delete(
        "/api/memories/{memory_id}",
        status_code=204,
        responses={
            404: documented_problem(
                "No such memory of the caller's to forget: unknown, retired, told by "
                "their partner or of another couple.",
                "not_found",
            )
        },
    )
    async def forget(  # pyright: ignore[reportUnusedFunction]
        memory_id: UUID,
        who: Annotated[Principal, Depends(principal)],
    ) -> Response:
        await forget_memory(forget_command(_actor(who), memory_id), db=db)
        return Response(status_code=204)

    return app


def accepts_stream(request: Request) -> bool:
    """Whether the caller asked for the turn as a stream of events."""
    accepted = request.headers.get("accept", "")
    return any(
        kind.split(";")[0].strip().lower() == "text/event-stream"
        for kind in accepted.split(",")
    )


def _actor(who: Principal) -> UserActor:
    return UserActor(user_id=UserId(who.user_id), claims=who.claims)
