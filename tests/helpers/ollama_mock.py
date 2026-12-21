"""A mocked Ollama server: an ``httpx2.MockTransport`` answering ``/api/tags``,
``/api/chat``, ``/api/show``, ``/api/pull`` and ``/api/generate`` (unloading a model). No
socket is ever opened (the default network guard stays on)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx2

Answer = httpx2.Response | Callable[["OllamaMock", httpx2.Request], Any]


def chat_response(
    content: str,
    *,
    model: str = "gemma3:latest",
    done_reason: str = "stop",
    prompt_eval_count: int | None = 812,
    eval_count: int | None = 143,
) -> httpx2.Response:
    body: dict[str, Any] = {
        "model": model,
        "created_at": "2026-12-04T12:00:00.000000Z",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": done_reason,
        "total_duration": 174560334,
    }
    if prompt_eval_count is not None:
        body["prompt_eval_count"] = prompt_eval_count
    if eval_count is not None:
        body["eval_count"] = eval_count
    return httpx2.Response(200, json=body)


def unload_response(model: str = "gemma3") -> httpx2.Response:
    """What ``/api/generate`` answers to ``keep_alive: 0`` (the model is unloaded)."""
    return httpx2.Response(
        200,
        json={
            "model": model,
            "created_at": "2026-12-06T12:00:00.000000Z",
            "response": "",
            "done": True,
            "done_reason": "unload",
        },
    )


def tags_response(names: list[str]) -> httpx2.Response:
    models = [
        {
            "name": name,
            "model": name,
            "modified_at": "2026-10-03T23:34:03.409490317-07:00",
            "size": 9608350245,
            "digest": "c6eb396dbd5992bbe3f5cdb947e8bbc0ee413d7c17e2beaae69f5d569cf982eb",
            "details": {"format": "gguf", "family": "gemma3", "parameter_size": "8.0B"},
        }
        for name in names
    ]
    return httpx2.Response(200, json={"models": models})


def show_response(
    context_length: int,
    *,
    family: str = "gemma3",
    capabilities: tuple[str, ...] = ("completion",),
) -> httpx2.Response:
    """A ``/api/show`` answer with the model's context length in ``model_info``."""
    return httpx2.Response(
        200,
        json={
            "details": {"format": "gguf", "family": family, "parameter_size": "4.3B"},
            "model_info": {
                "general.architecture": family,
                f"{family}.attention.sliding_window": 1024,
                f"{family}.context_length": context_length,
            },
            "capabilities": list(capabilities),
        },
    )


EMBEDDING_SHOW = show_response(8192, family="bert", capabilities=("embedding",))
"""What ``/api/show`` says about an embedding model such as ``bge-m3`` (it cannot chat)."""


def show_by_model(
    answers: dict[str, httpx2.Response],
) -> Callable[[OllamaMock, httpx2.Request], httpx2.Response]:
    """A ``/api/show`` answer per model (the request's ``model``); 404 for any other model."""

    def answer(_: OllamaMock, request: httpx2.Request) -> httpx2.Response:
        found = answers.get(json.loads(request.content)["model"])
        if found is None:
            return httpx2.Response(404, json={"error": "model not found"})
        return httpx2.Response(found.status_code, headers=found.headers, content=found.content)

    return answer


def pull_response(events: list[dict[str, Any]], *, trailing: str = "") -> httpx2.Response:
    """A streamed ``/api/pull`` answer: one JSON object per line."""
    body = "".join(json.dumps(event) + "\n" for event in events) + trailing
    return httpx2.Response(
        200, headers={"content-type": "application/x-ndjson"}, content=body.encode("utf-8")
    )


PULL_EVENTS: list[dict[str, Any]] = [
    {"status": "pulling manifest"},
    {"status": "pulling aeda25e63ebd", "digest": "sha256:aeda25e63ebd", "total": 3338801664},
    {
        "status": "pulling aeda25e63ebd",
        "digest": "sha256:aeda25e63ebd",
        "total": 3338801664,
        "completed": 1669400832,
    },
    {
        "status": "pulling aeda25e63ebd",
        "digest": "sha256:aeda25e63ebd",
        "total": 3338801664,
        "completed": 3338801664,
    },
    {"status": "verifying sha256 digest"},
    {"status": "writing manifest"},
    {"status": "success"},
]
"""What Ollama streams for a small model (shape from https://docs.ollama.com/api/pull)."""


class OllamaMock:
    """Routes requests by path; records them; can refuse connections or hang."""

    def __init__(
        self,
        *,
        chat: Answer | None = None,
        tags: Answer | None = None,
        pull: Answer | None = None,
        show: Answer | None = None,
        generate: Answer | None = None,
    ) -> None:
        self.answers: dict[str, Answer | None] = {
            "/api/chat": chat,
            "/api/tags": tags,
            "/api/pull": pull,
            "/api/show": show,
            "/api/generate": generate,
        }
        self.requests: list[httpx2.Request] = []
        self.started = asyncio.Event()
        self.active = 0
        self.transport = httpx2.MockTransport(self._handle)

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(request.content) for request in self.requests if request.content]

    def idle(self) -> bool:
        return self.active == 0

    @staticmethod
    def refused(_: OllamaMock, request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("[Errno 111] Connection refused", request=request)

    @staticmethod
    async def hang(mock: OllamaMock, _: httpx2.Request) -> httpx2.Response:
        mock.started.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")  # pragma: no cover

    async def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        self.active += 1
        try:
            answer = self.answers.get(request.url.path)
            if answer is None:
                return httpx2.Response(404, json={"error": f"no mock for {request.url.path}"})
            if isinstance(answer, httpx2.Response):  # a fresh copy: responses are single-use
                return httpx2.Response(
                    answer.status_code, headers=answer.headers, content=answer.content
                )
            result = answer(self, request)
            if asyncio.iscoroutine(result):
                result = await result
            return result
        finally:
            self.active -= 1
