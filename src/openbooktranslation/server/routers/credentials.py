"""The Anthropic API key in the OS keychain (ADR 0010): status, save, remove.

These routes sit behind the usual local-only protections (loopback bind, ``Host`` check,
same-origin ``Origin`` check). The key is never returned, logged or echoed in an error: the
status carries only its last four characters, and a malformed key is refused without
repeating it (the app's 422 handler never includes the submitted input).
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Response

from openbooktranslation.engines import credentials
from openbooktranslation.engines.credentials import (
    CredentialNotSupported,
    CredentialStatus,
    InvalidApiKey,
    KeychainError,
    KeychainUnavailable,
)
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, ErrorResponse, FieldError
from openbooktranslation.server.schemas import ApiKeyIn
from openbooktranslation.server.state import AppState, StateDep

router = APIRouter(tags=["engines"], responses=ERROR_RESPONSES)

KEYCHAIN_ERRORS: dict[int | str, dict[str, object]] = {
    409: {"model": ErrorResponse, "description": "No secure keychain is available"},
    503: {"model": ErrorResponse, "description": "The keychain failed (locked, refused)"},
}


def _check_engine(state: AppState, engine_id: str) -> None:
    state.registry.get(engine_id)  # 404 engine_not_found
    if not credentials.supports_keychain(engine_id):
        raise ApiError(404, "credential_not_supported", str(CredentialNotSupported(engine_id)))


def _keychain_error(exc: KeychainUnavailable | KeychainError) -> ApiError:
    if isinstance(exc, KeychainUnavailable):
        return ApiError(409, "keychain_unavailable", str(exc), hint=exc.hint)
    return ApiError(
        503,
        "keychain_error",
        str(exc),
        hint="Unlock your keychain (or allow OpenBookTranslation to use it), then try again.",
    )


@router.get("/engines/{engine_id}/credential")
async def get_credential(engine_id: str, state: StateDep) -> CredentialStatus:
    """Where the engine's credentials come from: ``environment`` (``ANTHROPIC_API_KEY``,
    which wins), ``keychain`` (the saved key), or ``sdk`` (neither: the SDK resolves its own,
    e.g. an ``ant auth login`` profile). Only ``anthropic-api`` supports this."""
    _check_engine(state, engine_id)
    return await asyncio.to_thread(credentials.credential_status, engine_id)


@router.put(
    "/engines/{engine_id}/key",
    status_code=204,
    response_class=Response,
    responses=KEYCHAIN_ERRORS,
)
async def put_api_key(engine_id: str, body: ApiKeyIn, state: StateDep) -> Response:
    """Save the API key in the OS keychain. It is used from the next request on, unless
    ``ANTHROPIC_API_KEY`` is set (the environment wins). 409 ``keychain_unavailable`` when
    there is no secure keychain."""
    _check_engine(state, engine_id)
    try:
        await asyncio.to_thread(credentials.save_api_key, engine_id, body.key.get_secret_value())
    except InvalidApiKey as exc:
        raise ApiError(
            422,
            "validation_error",
            str(exc),
            fields=[FieldError(path="key", message=str(exc), type="value_error")],
        ) from None
    except (KeychainUnavailable, KeychainError) as exc:
        raise _keychain_error(exc) from None
    state.health.invalidate(engine_id)
    return Response(status_code=204)


@router.delete(
    "/engines/{engine_id}/key",
    status_code=204,
    response_class=Response,
    responses=KEYCHAIN_ERRORS,
)
async def delete_api_key(engine_id: str, state: StateDep) -> Response:
    """Remove the saved key (nothing happens when there is none)."""
    _check_engine(state, engine_id)
    try:
        await asyncio.to_thread(credentials.delete_api_key, engine_id)
    except KeychainError as exc:
        raise _keychain_error(exc) from None
    state.health.invalidate(engine_id)
    return Response(status_code=204)
