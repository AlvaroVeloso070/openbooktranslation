"""Instrumented fake engines for pipeline tests."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from openbooktranslation.engines.base import TranslationRequest, TranslationResult
from openbooktranslation.engines.fake import FakeEngine

Hook = Callable[[int, TranslationRequest], Awaitable[None]]


class HookEngine(FakeEngine):
    """A :class:`FakeEngine` (``prefix`` mode by default) that logs every call and runs an
    async ``hook(call_number, request)`` before answering. The hook may raise an engine error,
    wait on an event (to hold a call in flight) or act on the job manager."""

    def __init__(self, hook: Hook | None = None, *, mode: Any = "prefix", **kwargs: Any) -> None:
        super().__init__(mode, **kwargs)
        self.hook = hook
        self.log: list[TranslationRequest] = []
        """Every request received, including the ones whose hook raised."""
        self.in_flight = 0
        self.peak = 0

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        self.log.append(req)
        call = len(self.log)
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        try:
            if self.hook is not None:
                await self.hook(call, req)
            return await super().translate(req)
        finally:
            self.in_flight -= 1

    def sent_ids(self) -> list[str]:
        return [block.id for req in self.log for block in req.blocks]
