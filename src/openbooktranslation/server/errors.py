"""The API's uniform error format and the mapping from domain exceptions to HTTP statuses.

Every error response has the body ``{"error": {"code": ..., "message": ...}}``. Validation
errors add ``fields`` (one entry per invalid field, with a dotted ``path``) and placeholder
problems add ``problems``.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails
from starlette.exceptions import HTTPException as StarletteHTTPException

from openbooktranslation.engines.errors import AuthRequired, RateLimited
from openbooktranslation.engines.registry import UnknownEngineError
from openbooktranslation.formats.errors import BookError, MissingExtraError
from openbooktranslation.formats.pdf_export import PdfRenderError
from openbooktranslation.pipeline.config import ConfigError, UnknownPresetError
from openbooktranslation.pipeline.jobs import (
    BlockEditedError,
    JobAlreadyRunning,
    JobNotRunning,
    RetranslateTimeout,
)
from openbooktranslation.pipeline.stages.metadata import MetadataEditedError
from openbooktranslation.pipeline.stages.rebuild import ExportError
from openbooktranslation.placeholders import PlaceholderProblem
from openbooktranslation.storage.errors import (
    InvalidTransition,
    ProjectLockedError,
    ProjectNotFoundError,
    UnknownBlockError,
    UnknownJobError,
)
from openbooktranslation.storage.paths import InvalidSlugError

logger = logging.getLogger(__name__)


class FieldError(BaseModel):
    """One invalid field of a request."""

    path: str
    """Dotted path of the field in the request body, e.g. ``stages.translate.chunk_tokens``."""
    message: str
    type: str
    """The pydantic error type, e.g. ``greater_than_equal`` or ``extra_forbidden``."""


class ErrorInfo(BaseModel):
    code: str
    """Stable, machine-readable error code (``project_not_found``, ``job_running``, ...)."""
    message: str
    """Human-readable message, safe to show in the UI."""
    fields: list[FieldError] | None = None
    problems: list[PlaceholderProblem] | None = None
    resume_after: str | None = None
    """For ``rate_limited``: when the engine said it can be used again (ISO 8601), if known."""
    hint: str | None = None
    """What the user can do about it (e.g. how to sign in), when there is something."""
    addon: str | None = None
    """For ``missing_extra``: the add-on that would fix it (``pdf``, ``embed``); the UI offers
    to install it (``POST /api/system/addons/{name}/install``)."""


class ErrorResponse(BaseModel):
    error: ErrorInfo


class ApiError(Exception):
    """An error with an HTTP status and a code, raised by routes."""

    def __init__(self, status: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra


def error_response(status: int, code: str, message: str, **extra: Any) -> JSONResponse:
    info = ErrorInfo(code=code, message=message, **extra)
    body = ErrorResponse(error=info).model_dump(mode="json", exclude_none=True)
    return JSONResponse(body, status_code=status)


def field_errors(errors: Sequence[ErrorDetails], *, strip: int = 0) -> list[FieldError]:
    """``FieldError`` entries from pydantic errors; ``strip`` drops leading location parts
    (FastAPI prefixes body errors with ``body``)."""
    result: list[FieldError] = []
    for error in errors:
        location = [str(part) for part in error["loc"][strip:]]
        message = error["msg"]
        if error["type"] == "extra_forbidden":
            message = "unknown key"
        result.append(FieldError(path=".".join(location), message=message, type=error["type"]))
    return result


def validation_error(exc: ValidationError, message: str = "invalid request") -> ApiError:
    return ApiError(422, "validation_error", message, fields=field_errors(exc.errors()))


def _summary(fields: list[FieldError]) -> str:
    shown = "; ".join(f"{f.path or '<body>'}: {f.message}" for f in fields[:3])
    more = f" (and {len(fields) - 3} more)" if len(fields) > 3 else ""
    return f"invalid request: {shown}{more}"


# Domain exception → (status, code). The first matching class wins, so subclasses come first.
_DOMAIN_ERRORS: list[tuple[type[Exception], int, str]] = [
    (ProjectNotFoundError, 404, "project_not_found"),
    (UnknownBlockError, 404, "block_not_found"),
    (UnknownJobError, 404, "job_not_found"),
    (UnknownEngineError, 404, "engine_not_found"),
    (InvalidSlugError, 400, "invalid_slug"),
    (JobAlreadyRunning, 409, "job_running"),
    (JobNotRunning, 409, "job_not_running"),
    (ProjectLockedError, 409, "project_locked"),
    (BlockEditedError, 409, "block_edited"),
    (MetadataEditedError, 409, "metadata_edited"),
    (InvalidTransition, 409, "invalid_transition"),
    (RetranslateTimeout, 504, "timeout"),
    (ExportError, 400, "export_error"),
    (ConfigError, 400, "invalid_config"),
    (UnknownPresetError, 422, "unknown_preset"),
    (MissingExtraError, 415, "missing_extra"),
    (BookError, 422, "invalid_book"),
    (PdfRenderError, 500, "pdf_failed"),
]


async def _api_error(_request: Request, exc: Exception) -> JSONResponse:
    error = cast(ApiError, exc)
    return error_response(error.status, error.code, error.message, **error.extra)


async def _request_validation(_request: Request, exc: Exception) -> JSONResponse:
    error = cast(RequestValidationError, exc)
    errors: Sequence[ErrorDetails] = error.errors()
    fields: list[FieldError] = []
    for error in errors:
        loc = error["loc"]
        strip = 1 if loc and loc[0] in ("body", "query", "path", "header") else 0
        fields.extend(field_errors([error], strip=strip))
    return error_response(422, "validation_error", _summary(fields), fields=fields)


async def _http_exception(_request: Request, exc: Exception) -> JSONResponse:
    error = cast(StarletteHTTPException, exc)
    codes = {404: "not_found", 405: "method_not_allowed", 400: "bad_request", 413: "too_large"}
    code = codes.get(error.status_code, "http_error")
    response = error_response(error.status_code, code, str(error.detail))
    if error.headers:
        response.headers.update(error.headers)
    return response


async def _domain_error(_request: Request, exc: Exception) -> JSONResponse:
    for cls, status, code in _DOMAIN_ERRORS:
        if isinstance(exc, cls):
            if status >= 500:
                logger.error("%s: %s", code, exc)
            if isinstance(exc, MissingExtraError):
                return error_response(status, code, str(exc), addon=exc.extra)
            return error_response(status, code, str(exc))
    raise exc  # pragma: no cover - only registered for the classes above


async def _rate_limited(_request: Request, exc: Exception) -> JSONResponse:
    error = cast(RateLimited, exc)
    headers: dict[str, str] = {}
    response = error_response(429, "rate_limited", error.message)
    if error.retry_after is not None:
        headers["Retry-After"] = str(max(0, round(error.retry_after)))
    response.headers.update(headers)
    return response


async def _auth_required(_request: Request, exc: Exception) -> JSONResponse:
    error = cast(AuthRequired, exc)
    return error_response(503, "auth_required", error.message, hint=error.hint)


async def _unexpected(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unexpected error", exc_info=exc)
    return error_response(500, "internal_error", "internal error; see the server log")


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(RequestValidationError, _request_validation)
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RateLimited, _rate_limited)
    app.add_exception_handler(AuthRequired, _auth_required)
    for cls, _status, _code in _DOMAIN_ERRORS:
        app.add_exception_handler(cls, _domain_error)
    app.add_exception_handler(Exception, _unexpected)


ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorResponse, "description": description}
    for status, description in (
        (400, "Bad request"),
        (404, "Not found"),
        (409, "Conflict"),
        (422, "Validation error"),
    )
}
"""Documented on every route, so the generated client knows the error body."""
