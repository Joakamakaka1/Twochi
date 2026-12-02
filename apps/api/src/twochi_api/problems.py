"""The one place where failures become HTTP: application/problem+json (RFC 9457)
with a stable `code`.
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from twochi_api.auth import AuthUnavailableError, MfaRequiredError, UnauthenticatedError
from twochi_api.chat import ChatUnavailableError
from twochi_application.care import IdempotencyKeyReusedError, PetNotFoundError
from twochi_application.chat import TurnInProgressError
from twochi_application.history import MessageNotFoundError
from twochi_application.persona import (
    CategoryNotAllowedError,
    StyleSampleNotFoundError,
    StyleSamplesFullError,
    TraitChangeRefusedError,
    TraitNotFoundError,
    TraitsFullError,
)
from twochi_application.ports import DatabaseUnavailableError
from twochi_application.recollections import MemoryNotFoundError
from twochi_application.tastes import NoPetYetError
from twochi_domain.catalog import InvalidItemError

PROBLEM_JSON = "application/problem+json"


def documented_problem(description: str, *codes: str) -> dict[str, Any]:
    """The OpenAPI entry of a response that is one of these problems, for a route's
    `responses`. The document says what the handlers send: the shape of `problem` and
    the stable `code`s the front may tell apart."""
    schema = {
        "type": "object",
        "properties": {
            "type": {"type": "string"},
            "title": {"type": "string"},
            "status": {"type": "integer"},
            "code": {"type": "string", "enum": list(codes)},
        },
        "required": ["type", "title", "status", "code"],
    }
    return {"description": description, "content": {PROBLEM_JSON: {"schema": schema}}}


def problem(status: int, code: str, title: str) -> JSONResponse:
    """Build a problem response; the body never echoes request content."""
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status, "code": code},
        status_code=status,
        media_type=PROBLEM_JSON,
    )


async def _unauthenticated(_request: Request, _error: Exception) -> JSONResponse:
    return problem(401, "unauthenticated", "Authentication required")


async def _mfa_required(_request: Request, _error: Exception) -> JSONResponse:
    return problem(403, "mfa_required", "Second factor required")


async def _auth_unavailable(_request: Request, _error: Exception) -> JSONResponse:
    return problem(503, "auth_unavailable", "Authentication temporarily unavailable")


async def _database_unavailable(_request: Request, _error: Exception) -> JSONResponse:
    return problem(503, "database_unavailable", "Game data temporarily unavailable")


async def _pet_not_found(_request: Request, _error: Exception) -> JSONResponse:
    # The same answer for an unknown pet and another couple's: nothing leaks.
    return problem(404, "not_found", "Request failed")


async def _idempotency_key_reused(_request: Request, _error: Exception) -> JSONResponse:
    # A key names one request: reusing it for another is a client error, not a retry.
    return problem(422, "idempotency_key_reused", "Idempotency key already used")


async def _trait_not_found(_request: Request, _error: Exception) -> JSONResponse:
    # Unknown, deleted, another couple's or a partner's sensitive topic: one answer.
    return problem(404, "not_found", "Request failed")


async def _trait_change_refused(_request: Request, _error: Exception) -> JSONResponse:
    # The caller sees the trait, so a 404 would lie: they may not change it.
    return problem(403, "trait_change_refused", "This change is not yours to make")


async def _category_not_allowed(_request: Request, _error: Exception) -> JSONResponse:
    return problem(422, "category_not_allowed", "Category not allowed here")


async def _traits_full(_request: Request, _error: Exception) -> JSONResponse:
    return problem(422, "traits_full", "No room for another trait")


async def _message_not_found(_request: Request, _error: Exception) -> JSONResponse:
    # Unknown, not an answer, or anyone else's: only who talked ever sees a message.
    return problem(404, "not_found", "Request failed")


async def _memory_not_found(_request: Request, _error: Exception) -> JSONResponse:
    # Unknown, retired, told by the partner or another couple's: one answer.
    return problem(404, "not_found", "Request failed")


async def _style_sample_not_found(_request: Request, _error: Exception) -> JSONResponse:
    # Unknown or anyone else's: only its author ever sees a sample.
    return problem(404, "not_found", "Request failed")


async def _style_samples_full(_request: Request, _error: Exception) -> JSONResponse:
    return problem(422, "style_samples_full", "No room for another style sample")


async def _turn_in_progress(_request: Request, _error: Exception) -> JSONResponse:
    # The first request with this key is still waiting for the voice: retry later.
    return problem(409, "turn_in_progress", "The pet is still answering this message")


async def _no_pet_yet(_request: Request, _error: Exception) -> JSONResponse:
    # Tastes belong to the caller's pet, born when both people have signed up.
    return problem(409, "no_pet_yet", "The pet has not been born yet")


async def _invalid_item(_request: Request, _error: Exception) -> JSONResponse:
    return _invalid_item_problem()


def _invalid_item_problem() -> JSONResponse:
    # Missing, unknown, of the other kind or given to an action that takes none.
    return problem(422, "invalid_item", "Item does not fit the action")


async def _invalid_request(_request: Request, error: Exception) -> JSONResponse:
    # An item the catalogue does not know fails the schema's enum before reaching the
    # use case: it is the same problem as an item the use case refuses.
    if isinstance(error, RequestValidationError) and _only_item_key(error):
        return _invalid_item_problem()
    # A message to the pet past its length has its own code: the front tells the person.
    if isinstance(error, RequestValidationError) and _only_too_long_text(error):
        return problem(422, "message_too_long", "Message too long")
    return problem(422, "invalid_request", "Invalid request")


def _only_too_long_text(error: RequestValidationError) -> bool:
    details = error.errors()
    return bool(details) and all(
        tuple(detail.get("loc", ())) == ("body", "text")
        and detail.get("type") == "string_too_long"
        for detail in details
    )


def _only_item_key(error: RequestValidationError) -> bool:
    # In a care action's body, or in the path of a taste.
    item_key = {("body", "item_key"), ("path", "item_key")}
    locations = [tuple(detail.get("loc", ())) for detail in error.errors()]
    return bool(locations) and all(loc[:2] in item_key for loc in locations)


async def _chat_unavailable(_request: Request, _error: Exception) -> JSONResponse:
    return problem(503, "chat_unavailable", "The chat is not available")


async def _http_error(_request: Request, error: Exception) -> JSONResponse:
    status = error.status_code if isinstance(error, HTTPException) else 500
    codes = {404: "not_found", 405: "method_not_allowed"}
    return problem(status, codes.get(status, "http_error"), "Request failed")


async def _internal_error(_request: Request, _error: Exception) -> JSONResponse:
    return problem(500, "internal_error", "Unexpected error")


def install(app: FastAPI) -> None:
    """Register every exception handler on the app."""
    app.add_exception_handler(UnauthenticatedError, _unauthenticated)
    app.add_exception_handler(MfaRequiredError, _mfa_required)
    app.add_exception_handler(AuthUnavailableError, _auth_unavailable)
    app.add_exception_handler(DatabaseUnavailableError, _database_unavailable)
    app.add_exception_handler(PetNotFoundError, _pet_not_found)
    app.add_exception_handler(IdempotencyKeyReusedError, _idempotency_key_reused)
    app.add_exception_handler(NoPetYetError, _no_pet_yet)
    app.add_exception_handler(TurnInProgressError, _turn_in_progress)
    app.add_exception_handler(ChatUnavailableError, _chat_unavailable)
    app.add_exception_handler(TraitNotFoundError, _trait_not_found)
    app.add_exception_handler(TraitChangeRefusedError, _trait_change_refused)
    app.add_exception_handler(CategoryNotAllowedError, _category_not_allowed)
    app.add_exception_handler(TraitsFullError, _traits_full)
    app.add_exception_handler(MessageNotFoundError, _message_not_found)
    app.add_exception_handler(MemoryNotFoundError, _memory_not_found)
    app.add_exception_handler(StyleSampleNotFoundError, _style_sample_not_found)
    app.add_exception_handler(StyleSamplesFullError, _style_samples_full)
    app.add_exception_handler(InvalidItemError, _invalid_item)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(HTTPException, _http_error)
    # Anything else: a problem without details; Starlette still logs the traceback.
    app.add_exception_handler(Exception, _internal_error)
