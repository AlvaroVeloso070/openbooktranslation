"""``anthropic-api``: the user's own API access, through the official ``anthropic`` SDK.

Credentials (ADR 0010, :mod:`.credentials`):

1. ``ANTHROPIC_API_KEY`` set: the client is built with **no arguments** (only the variable's
   presence is checked);
2. else a key the user saved in the OS keychain: ``AsyncAnthropic(api_key=...)``;
3. else no arguments again, so the SDK's own resolution applies (``ANTHROPIC_AUTH_TOKEN``, an
   ``ant auth login`` profile, ...).

The client is rebuilt when a key is saved or removed. The key is never logged.

Requests (Messages API, via ``client.beta.messages.stream`` so the server-side refusal
fallback can be enabled):

- streamed, collected with the ``get_final_message()`` helper
- the system prompt (which carries the glossary) is a cached block
  (``cache_control: {"type": "ephemeral"}``)
- structured output via ``output_config.format`` (JSON schema); effort via
  ``output_config.effort``
- default model ``claude-opus-5-5``
- for models that support it, ``fallbacks="default"`` with the
  ``server-side-fallback-2026-07-01`` beta: on a policy refusal the API re-runs the request
  on a fallback model chosen per refusal category. A refusal of the whole chain still raises
  :class:`~openbooktranslation.engines.errors.ContentRefused`.
"""

from __future__ import annotations

import asyncio
import email.utils
import time
from collections.abc import Callable
from typing import Any, ClassVar

import anthropic
from anthropic.types.beta import BetaMessage
from pydantic import BaseModel

from openbooktranslation.engines import credentials
from openbooktranslation.engines.base import (
    DEFAULT_CLAUDE_MODEL,
    TRANSLATION_OUTPUT_SCHEMA,
    Effort,
    EngineCapabilities,
    EngineHealth,
    HealthStatus,
    TranslationRequest,
    TranslationResult,
    Usage,
    render_user_message,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    ContentRefused,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.output import parse_json_output, parse_translation_output

AUTH_HINT = (
    "Save your Anthropic API key in the settings (it is kept in your OS keychain), set "
    "ANTHROPIC_API_KEY in the environment, or run `ant auth login` (browser sign-in)."
)
DEFAULT_MAX_TOKENS = 64_000
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = frozenset(
    {
        "claude-fable-5-2",
        "claude-fable-5-1",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-sonnet-5-5",
    }
)
"""Models for which the server-side refusal fallback (``fallbacks="default"``) is enabled."""

ClientFactory = Callable[..., anthropic.AsyncAnthropic]
"""Called with no arguments, or with ``api_key=`` (a key from the keychain)."""


def _default_client(api_key: str | None = None) -> anthropic.AsyncAnthropic:
    if api_key is None:
        # Zero arguments on purpose: the SDK resolves credentials on its own.
        return anthropic.AsyncAnthropic()
    return anthropic.AsyncAnthropic(api_key=api_key)


class AnthropicApiEngine:
    """Translate with the Anthropic API (credentials: environment, keychain, then the SDK)."""

    id: ClassVar[str] = "anthropic-api"
    capabilities: ClassVar[EngineCapabilities] = EngineCapabilities(
        structured_output=True,
        reports_usage=True,
        supports_effort=True,
        subscription_based=False,
    )

    def __init__(
        self,
        *,
        concurrency: int = 4,
        default_model: str = DEFAULT_CLAUDE_MODEL,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        refusal_fallback: bool = True,
        client_factory: ClientFactory | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self.concurrency = concurrency
        self.default_model = default_model
        self.max_tokens = max_tokens
        self.refusal_fallback = refusal_fallback
        self._client_factory: ClientFactory = client_factory or _default_client
        self._client: anthropic.AsyncAnthropic | None = None
        self._client_generation = -1
        self._clock = clock
        self._semaphore = asyncio.Semaphore(concurrency)

    # ---------------------------------------------------------------- protocol

    def configured(self) -> bool:
        """Whether an API key is available: ``ANTHROPIC_API_KEY`` is set or a key is saved in
        the keychain (ADR 0010). Only presence is checked; nothing is sent. A setup that only
        the SDK resolves (an ``ant auth login`` profile) counts as not configured until
        :meth:`health` says otherwise."""
        return credentials.has_api_key(self.id)

    async def health(self) -> EngineHealth:
        """Check credentials and the default model with a models lookup (no tokens used)."""
        try:
            client = self._get_client()
            await client.models.retrieve(self.default_model)
        except AuthRequired as exc:
            return EngineHealth(
                status=HealthStatus.AUTH_REQUIRED, message=exc.message, hint=exc.hint
            )
        except anthropic.AnthropicError as exc:
            error = self._map_error(exc)
            if isinstance(error, AuthRequired):
                return EngineHealth(
                    status=HealthStatus.AUTH_REQUIRED, message=error.message, hint=error.hint
                )
            return EngineHealth(status=HealthStatus.ERROR, message=error.message)
        return EngineHealth.ok(f"API access works; model {self.default_model} is available.")

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        message = await self._stream(
            system=req.system,
            user=render_user_message(req),
            model=req.model,
            effort=req.effort,
            schema=TRANSLATION_OUTPUT_SCHEMA,
        )
        translations = parse_translation_output(_text(message), req)
        return TranslationResult(
            translations=translations, usage=_usage(message), model=message.model
        )

    async def complete_json[M: BaseModel](
        self,
        system: str,
        user: str,
        schema: type[M],
        *,
        model: str | None = None,
        effort: Effort | None = None,
    ) -> M:
        message = await self._stream(
            system=system,
            user=user,
            model=model or self.default_model,
            effort=effort,
            schema=anthropic.transform_schema(schema),
        )
        return parse_json_output(_text(message), schema)

    # ---------------------------------------------------------------- internals

    def _get_client(self) -> anthropic.AsyncAnthropic:
        current = credentials.generation()
        if self._client is None or self._client_generation != current:
            # A key saved or removed since the client was built: build it again.
            self._client = None
            api_key = credentials.resolve_api_key(self.id)
            try:
                if api_key is None:
                    self._client = self._client_factory()
                else:
                    self._client = self._client_factory(api_key=api_key)
            except anthropic.AnthropicError as exc:
                raise AuthRequired(
                    f"No Anthropic API credentials found ({type(exc).__name__}).", hint=AUTH_HINT
                ) from None
            self._client_generation = current
        return self._client

    def build_params(
        self, *, system: str, user: str, model: str, effort: Effort | None, schema: dict[str, Any]
    ) -> dict[str, Any]:
        """The keyword arguments passed to ``client.beta.messages.stream``."""
        output_config: dict[str, Any] = {"format": {"type": "json_schema", "schema": schema}}
        if effort is not None:
            output_config["effort"] = effort
        params: dict[str, Any] = {
            "model": model,
            "max_tokens": self.max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user}],
            "output_config": output_config,
        }
        if self.refusal_fallback and model in FALLBACK_MODELS:
            params["betas"] = [FALLBACK_BETA]
            params["fallbacks"] = "default"
        return params

    async def _stream(
        self, *, system: str, user: str, model: str, effort: Effort | None, schema: dict[str, Any]
    ) -> BetaMessage:
        params = self.build_params(
            system=system, user=user, model=model, effort=effort, schema=schema
        )
        async with self._semaphore:
            client = self._get_client()
            try:
                async with client.beta.messages.stream(**params) as stream:
                    message: BetaMessage = await stream.get_final_message()
            except anthropic.AnthropicError as exc:
                raise self._map_error(exc) from exc
        if message.stop_reason == "refusal":
            details = message.stop_details
            explanation = details.explanation if details is not None else None
            raise ContentRefused(
                explanation or "The model declined the request",
                category=details.category if details is not None else None,
            )
        if message.stop_reason == "max_tokens":
            raise InvalidOutput(
                InvalidOutputReason.TRUNCATED,
                f"output hit max_tokens ({self.max_tokens}); use a smaller chunk",
            )
        return message

    def _map_error(self, exc: anthropic.AnthropicError) -> EngineError:
        """Map typed SDK exceptions to our errors (most specific first)."""
        if isinstance(exc, anthropic.RateLimitError):
            return RateLimited(
                f"Anthropic API rate limit: {_api_message(exc)}",
                retry_after=self._retry_after(exc.response.headers.get("retry-after")),
            )
        if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
            return AuthRequired(
                f"The Anthropic API rejected the credentials: {_api_message(exc)}", hint=AUTH_HINT
            )
        if isinstance(exc, anthropic.CredentialsError):
            return AuthRequired(f"No usable Anthropic API credentials: {exc}", hint=AUTH_HINT)
        if isinstance(exc, anthropic.InternalServerError):
            return EngineUnavailable(
                f"Anthropic API unavailable ({exc.status_code}): {_api_message(exc)}"
            )
        if isinstance(exc, anthropic.APIConnectionError):
            return EngineUnavailable(f"Could not reach the Anthropic API: {type(exc).__name__}")
        if isinstance(exc, anthropic.APIStatusError):
            return EngineError(f"Anthropic API error ({exc.status_code}): {_api_message(exc)}")
        return EngineError(f"Anthropic SDK error: {type(exc).__name__}: {exc}")

    def _retry_after(self, header: str | None) -> float | None:
        if not header:
            return None
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
        try:
            when = email.utils.parsedate_to_datetime(header)
        except (TypeError, ValueError):
            return None
        return max(0.0, when.timestamp() - self._clock())


def _api_message(exc: anthropic.APIStatusError) -> str:
    return exc.api_message or exc.message


def _text(message: BetaMessage) -> str:
    return "".join(block.text for block in message.content if block.type == "text")


def _usage(message: BetaMessage) -> Usage:
    usage = message.usage
    return Usage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_input_tokens or 0,
        cache_write_tokens=usage.cache_creation_input_tokens or 0,
    )
