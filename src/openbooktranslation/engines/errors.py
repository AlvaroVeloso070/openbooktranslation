"""Typed errors raised by every engine.

The pipeline only ever catches these, never vendor exceptions:

- :class:`RateLimited`: usage or rate limit hit; the job pauses until ``retry_after``.
- :class:`AuthRequired`: the user must sign in (``claude`` + ``/login``, or an API key).
- :class:`EngineUnavailable`: the engine cannot be reached (not installed, process crash,
  network failure, server overloaded). Retrying later may help.
- :class:`InvalidOutput`: the model answered, but not with what we asked for. The chunk is
  retried, then marked ``failed``.
- :class:`ContentRefused`: the model declined the request (``refusal`` stop reason).
- :class:`EngineError`: the base class, also used for anything else.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum


class EngineError(Exception):
    """Base class for every engine error."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class RateLimited(EngineError):
    """A usage or rate limit was hit.

    ``retry_after`` is the number of seconds to wait, when the vendor reports it.
    """

    def __init__(self, message: str = "Rate limited", *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class AuthRequired(EngineError):
    """The engine needs the user to sign in. ``hint`` says how (shown in the UI)."""

    def __init__(self, message: str = "Authentication required", *, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


class EngineUnavailable(EngineError):
    """The engine cannot be reached right now (not installed, crashed, network, 5xx)."""


class InvalidOutputReason(StrEnum):
    """Why an engine's output was rejected."""

    NOT_JSON = "not_json"
    BAD_SHAPE = "bad_shape"
    DUPLICATE_IDS = "duplicate_ids"
    MISSING_IDS = "missing_ids"
    EXTRA_IDS = "extra_ids"
    PLACEHOLDERS = "placeholders"
    SCHEMA = "schema"
    TRUNCATED = "truncated"
    NO_OUTPUT = "no_output"


class InvalidOutput(EngineError):
    """The model's output failed validation.

    ``valid`` holds the translations of the blocks that did pass (block id → text), when the
    answer had the right shape but some blocks broke their placeholders; the pipeline saves
    those and retries only the others. Engines never return a partial result otherwise.
    """

    def __init__(
        self,
        reason: InvalidOutputReason,
        details: str,
        *,
        valid: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(f"Invalid engine output ({reason.value}): {details}")
        self.reason = reason
        self.details = details
        self.valid: dict[str, str] = dict(valid or {})


class ContentRefused(EngineError):
    """The model declined the request. ``category`` is the vendor's refusal category."""

    def __init__(self, message: str = "The model declined the request", *, category: str | None):
        super().__init__(message if category is None else f"{message} (category: {category})")
        self.category = category


__all__ = [
    "AuthRequired",
    "ContentRefused",
    "EngineError",
    "EngineUnavailable",
    "InvalidOutput",
    "InvalidOutputReason",
    "RateLimited",
]
