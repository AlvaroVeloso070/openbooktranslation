"""A deterministic engine for tests, the e2e suite and UI development.

Modes:

- ``identity``: returns every source text unchanged.
- ``prefix``: returns ``prefix + source`` (default prefix ``"[xx] "``).
- ``scripted``: pops one item per call from a queue. An item can be a
  :class:`~openbooktranslation.engines.base.TranslationResult`, a ``dict`` (block id → text,
  validated like real output), a ``str`` (raw model output, parsed like real output), a
  pydantic model (for :meth:`FakeEngine.complete_json`) or an exception to raise.
- ``fail``: always raises the given error.

Latency is optional and goes through an injectable ``sleep`` so tests can use a fake clock.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, ClassVar, Literal

from pydantic import BaseModel

from openbooktranslation.engines.base import (
    Effort,
    EngineCapabilities,
    EngineHealth,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from openbooktranslation.engines.errors import EngineError, EngineUnavailable
from openbooktranslation.engines.output import (
    parse_json_output,
    parse_translation_output,
    validate_json_payload,
    validate_translation_payload,
)

FakeMode = Literal["identity", "prefix", "scripted", "fail"]
ScriptItem = TranslationResult | dict[str, str] | str | BaseModel | BaseException
SleepFn = Callable[[float], Awaitable[None]]


def _estimate_tokens(text: str) -> int:
    """Rough synthetic token count (about four characters per token)."""
    return max(1, len(text) // 4) if text else 0


class FakeEngine:
    """Deterministic, offline engine. See the module docstring for the modes."""

    id: ClassVar[str] = "fake"
    capabilities: ClassVar[EngineCapabilities] = EngineCapabilities(
        structured_output=True,
        reports_usage=True,
        supports_effort=False,
        subscription_based=False,
    )

    def __init__(
        self,
        mode: FakeMode = "identity",
        *,
        prefix: str = "[xx] ",
        script: Iterable[ScriptItem] = (),
        error: BaseException | None = None,
        latency: float = 0.0,
        sleep: SleepFn | None = None,
        health: EngineHealth | None = None,
        concurrency: int | None = None,
        configured: bool | None = False,
    ) -> None:
        if latency < 0:
            raise ValueError("latency must be >= 0")
        if concurrency is not None and concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self.mode: FakeMode = mode
        self.prefix = prefix
        self.script: deque[ScriptItem] = deque(script)
        self.error: BaseException = error or EngineUnavailable("fake engine failure")
        self.latency = latency
        self._sleep: SleepFn = sleep or asyncio.sleep
        self._health = health or EngineHealth.ok()
        self._configured = configured
        self.concurrency = concurrency
        """Like the real engines, an optional bound on parallel calls (``None``: unbounded)."""
        self._semaphore = asyncio.Semaphore(concurrency) if concurrency is not None else None
        self.requests: list[TranslationRequest] = []
        """Every translate request received, in order (for assertions in tests)."""
        self.json_calls: list[tuple[str, str]] = []
        """Every ``(system, user)`` pair passed to :meth:`complete_json`."""

    # ---------------------------------------------------------------- protocol

    def configured(self) -> bool | None:
        """``False`` by default: a test engine is never offered as set up. The server's fake
        mode (``--engine-override fake``) reports it set up on its own."""
        return self._configured

    async def health(self) -> EngineHealth:
        return self._health

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        if self._semaphore is None:
            return await self._translate(req)
        async with self._semaphore:
            return await self._translate(req)

    async def _translate(self, req: TranslationRequest) -> TranslationResult:
        self.requests.append(req)
        await self._delay()
        if self.mode == "fail":
            raise self.error
        if self.mode == "scripted":
            return self._scripted_translation(req)
        translations = {
            block.id: (block.text if self.mode == "identity" else self.prefix + block.text)
            for block in req.blocks
        }
        return TranslationResult(
            translations=translations,
            usage=self._usage(req, translations),
            model=req.model,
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
        self.json_calls.append((system, user))
        await self._delay()
        if self.mode == "fail":
            raise self.error
        if self.mode != "scripted":
            # identity / prefix: the schema's defaults, if it has them.
            return validate_json_payload({}, schema)
        item = self._next_item()
        if isinstance(item, schema):
            return item
        if isinstance(item, str):
            return parse_json_output(item, schema)
        if isinstance(item, dict):
            return validate_json_payload(item, schema)
        raise EngineError(f"scripted item {type(item).__name__} is not a {schema.__name__}")

    # ---------------------------------------------------------------- helpers

    async def _delay(self) -> None:
        if self.latency > 0:
            await self._sleep(self.latency)

    def _next_item(self) -> ScriptItem:
        if not self.script:
            raise EngineError("fake engine script is exhausted")
        item = self.script.popleft()
        if isinstance(item, BaseException):
            raise item
        return item

    def _scripted_translation(self, req: TranslationRequest) -> TranslationResult:
        item = self._next_item()
        if isinstance(item, TranslationResult):
            return item
        if isinstance(item, str):
            translations = parse_translation_output(item, req)
        elif isinstance(item, dict):
            payload: dict[str, Any] = {
                "translations": [{"id": key, "text": value} for key, value in item.items()]
            }
            translations = validate_translation_payload(payload, req)
        else:
            raise EngineError(f"scripted item {type(item).__name__} is not a translation")
        return TranslationResult(
            translations=translations,
            usage=self._usage(req, translations),
            model=req.model,
        )

    @staticmethod
    def _usage(req: TranslationRequest, translations: dict[str, str]) -> Usage:
        input_tokens = _estimate_tokens(req.system) + sum(
            _estimate_tokens(block.text) for block in req.blocks
        )
        output_tokens = sum(_estimate_tokens(text) for text in translations.values())
        return Usage(input_tokens=input_tokens, output_tokens=output_tokens)
