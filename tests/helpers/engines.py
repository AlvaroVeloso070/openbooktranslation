"""Instrumented fake engines for pipeline tests."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel

from openbooktranslation.engines.base import Effort, TranslationRequest, TranslationResult
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.output import parse_json_output, validate_json_payload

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


JsonResponder = Callable[[str, str, type[BaseModel]], Any]


class JsonEngine(HookEngine):
    """A :class:`HookEngine` (``prefix`` translations) whose :meth:`complete_json` answers
    with ``respond(system, user, schema)``: a dict (validated like real output), a raw string
    (parsed), a model instance, or an exception to raise. Every call is logged in
    ``json_log`` as ``(system, user payload decoded from JSON when possible, schema)``.

    :meth:`hold_json` holds the JSON calls in flight until the test lets them go."""

    def __init__(self, respond: JsonResponder, hook: Hook | None = None, **kwargs: Any) -> None:
        super().__init__(hook, **kwargs)
        self.respond = respond
        self.json_log: list[tuple[str, Any, type[BaseModel]]] = []
        self.json_gate: asyncio.Event | None = None
        self.json_waiting = asyncio.Event()
        """Set once a JSON call waits on the gate."""

    def hold_json(self) -> asyncio.Event:
        """Make the next JSON calls wait until the returned event is set."""
        self.json_gate = asyncio.Event()
        self.json_waiting = asyncio.Event()
        return self.json_gate

    async def complete_json[M: BaseModel](
        self,
        system: str,
        user: str,
        schema: type[M],
        *,
        model: str | None = None,
        effort: Effort | None = None,
    ) -> M:
        try:
            payload: Any = json.loads(user)
        except ValueError:
            payload = user
        self.json_log.append((system, payload, schema))
        if self.json_gate is not None:
            self.json_waiting.set()
            await self.json_gate.wait()
        answer = self.respond(system, user, schema)
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, schema):
            return answer
        if isinstance(answer, str):
            return parse_json_output(answer, schema)
        return validate_json_payload(answer, schema)
