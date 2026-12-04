"""Mocks of the third-party engine boundaries: ``claude_agent_sdk.query`` and the
``anthropic`` async client. Messages and exceptions are the SDKs' real types, so the engines'
mapping code runs against the real shapes; only the I/O is faked.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anthropic
import httpx2
from anthropic.types.beta import BetaMessage
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    Message,
    RateLimitEvent,
    RateLimitInfo,
    ResultMessage,
    TextBlock,
)

MODEL = "claude-opus-5-5"


def translations_json(translations: dict[str, str]) -> str:
    return json.dumps(
        {"translations": [{"id": key, "text": value} for key, value in translations.items()]},
        ensure_ascii=False,
    )


# ---------------------------------------------------------------- claude-agent-sdk


def assistant(text: str, *, error: Any = None, model: str = MODEL) -> AssistantMessage:
    return AssistantMessage(content=[TextBlock(text=text)], model=model, error=error)


def result(
    text: str | None,
    *,
    is_error: bool = False,
    subtype: str = "success",
    api_error_status: int | None = None,
    usage: dict[str, Any] | None = None,
    cost: float | None = 0.0123,
    errors: list[str] | None = None,
) -> ResultMessage:
    return ResultMessage(
        subtype=subtype,
        duration_ms=10,
        duration_api_ms=8,
        is_error=is_error,
        num_turns=1,
        session_id="session",
        result=text,
        usage=usage
        if usage is not None
        else {
            "input_tokens": 120,
            "output_tokens": 45,
            "cache_read_input_tokens": 7,
            "cache_creation_input_tokens": 3,
        },
        total_cost_usd=cost,
        api_error_status=api_error_status,
        errors=errors,
    )


def rate_limit_event(resets_at: int | None, status: Any = "rejected") -> RateLimitEvent:
    return RateLimitEvent(
        rate_limit_info=RateLimitInfo(
            status=status, resets_at=resets_at, rate_limit_type="five_hour"
        ),
        uuid="uuid",
        session_id="session",
    )


def success_messages(text: str) -> list[Message]:
    return [assistant(text), result(text)]


def _is_dir(path: str | Path | None) -> bool:
    return path is not None and Path(path).is_dir()


@dataclass
class FakeQuery:
    """Stands in for ``claude_agent_sdk.query``.

    Each call is one simulated CLI process: it yields ``messages`` then optionally raises
    ``error``. With ``hang=True`` it waits forever; with ``spawn=True`` it starts a real
    child process that its ``finally`` terminates, like the SDK's transport does on close.
    """

    messages: list[Message] = field(default_factory=list[Message])
    error: BaseException | None = None
    hang: bool = False
    spawn: bool = False
    gate: asyncio.Event | None = None
    calls: list[tuple[str, ClaudeAgentOptions]] = field(
        default_factory=list[tuple[str, ClaudeAgentOptions]]
    )
    started: asyncio.Event = field(default_factory=asyncio.Event)
    active: int = 0
    max_active: int = 0
    closed: int = 0
    processes: list[asyncio.subprocess.Process] = field(
        default_factory=list[asyncio.subprocess.Process]
    )
    cwd_existed: list[bool] = field(default_factory=list[bool])

    def __call__(self, *, prompt: str, options: ClaudeAgentOptions) -> AsyncIterator[Message]:
        self.calls.append((prompt, options))
        return self._run(options)

    async def _run(self, options: ClaudeAgentOptions) -> AsyncIterator[Message]:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        process: asyncio.subprocess.Process | None = None
        try:
            self.cwd_existed.append(_is_dir(options.cwd))
            if self.spawn:
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-c", "import time; time.sleep(600)"
                )
                self.processes.append(process)
            self.started.set()
            if self.gate is not None:
                await self.gate.wait()
            if self.hang:
                await asyncio.Event().wait()
            for message in self.messages:
                yield message
            if self.error is not None:
                raise self.error
        finally:
            self.active -= 1
            self.closed += 1
            if process is not None and process.returncode is None:
                process.terminate()
                await process.wait()

    @property
    def options(self) -> ClaudeAgentOptions:
        return self.calls[-1][1]


def which_found(name: str) -> str | None:
    return f"/usr/local/bin/{name}"


def which_missing(name: str) -> str | None:
    return None


# ---------------------------------------------------------------- anthropic

_REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def api_status_error(
    cls: type[anthropic.APIStatusError],
    status: int,
    *,
    headers: dict[str, str] | None = None,
    message: str = "error",
) -> anthropic.APIStatusError:
    response = httpx2.Response(status, headers=headers or {}, request=_REQUEST)
    body = {"type": "error", "error": {"type": "error", "message": message}}
    return cls(message, response=response, body=body)


def connection_error() -> anthropic.APIConnectionError:
    return anthropic.APIConnectionError(request=_REQUEST)


def beta_message(
    text: str,
    *,
    stop_reason: str = "end_turn",
    stop_details: dict[str, Any] | None = None,
    model: str = MODEL,
    usage: dict[str, Any] | None = None,
) -> BetaMessage:
    return BetaMessage.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": text}] if text else [],
            "stop_reason": stop_reason,
            "stop_details": stop_details,
            "stop_sequence": None,
            "usage": usage
            or {
                "input_tokens": 200,
                "output_tokens": 50,
                "cache_read_input_tokens": 150,
                "cache_creation_input_tokens": 20,
            },
        }
    )


class _FakeStream:
    def __init__(self, owner: FakeMessages) -> None:
        self._owner = owner

    async def __aenter__(self) -> _FakeStream:
        self._owner.open_streams += 1
        return self

    async def __aexit__(self, *exc: object) -> None:
        self._owner.open_streams -= 1

    async def get_final_message(self) -> BetaMessage:
        owner = self._owner
        owner.started.set()
        if owner.hang:
            await asyncio.Event().wait()
        item = owner.responses.pop(0) if len(owner.responses) > 1 else owner.responses[0]
        if isinstance(item, BaseException):
            raise item
        return item


@dataclass
class FakeMessages:
    responses: list[BetaMessage | BaseException]
    hang: bool = False
    calls: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    open_streams: int = 0
    started: asyncio.Event = field(default_factory=asyncio.Event)

    def stream(self, **params: Any) -> _FakeStream:
        self.calls.append(params)
        return _FakeStream(self)


@dataclass
class FakeModels:
    error: BaseException | None = None
    calls: list[str] = field(default_factory=list[str])

    async def retrieve(self, model: str) -> dict[str, str]:
        self.calls.append(model)
        if self.error is not None:
            raise self.error
        return {"id": model}


class _Beta:
    def __init__(self, messages: FakeMessages) -> None:
        self.messages = messages


class FakeAnthropicClient:
    """Stands in for ``anthropic.AsyncAnthropic``."""

    def __init__(
        self,
        responses: Iterable[BetaMessage | BaseException] = (),
        *,
        hang: bool = False,
        models_error: BaseException | None = None,
    ) -> None:
        self.beta = _Beta(FakeMessages(list(responses), hang=hang))
        self.models = FakeModels(error=models_error)

    @property
    def messages_api(self) -> FakeMessages:
        return self.beta.messages
