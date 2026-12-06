"""``OllamaEngine.pull_model`` against a mocked HTTP stream (E15-5): progress, errors and
Ollama not running. No socket is opened."""

from __future__ import annotations

import json

import httpx2
import pytest

from openbooktranslation.engines.errors import EngineError, EngineUnavailable
from openbooktranslation.engines.ollama import (
    INSTALL_HINT,
    RECOMMENDED_MODEL,
    OllamaEngine,
    PullProgress,
)
from tests.helpers.ollama_mock import PULL_EVENTS, OllamaMock, pull_response


async def collect(engine: OllamaEngine, name: str = "gemma3:4b") -> list[PullProgress]:
    return [progress async for progress in engine.pull_model(name)]


def engine_for(mock: OllamaMock) -> OllamaEngine:
    return OllamaEngine(transport=mock.transport, env={})


async def test_progress_is_streamed_until_success() -> None:
    mock = OllamaMock(pull=pull_response(PULL_EVENTS, trailing="\n"))

    progress = await collect(engine_for(mock))

    assert [p.status for p in progress] == [e["status"] for e in PULL_EVENTS]
    assert progress[2].completed == 1669400832
    assert progress[2].total == 3338801664
    assert progress[2].digest == "sha256:aeda25e63ebd"
    assert progress[0].total is None
    assert progress[-1].status == "success"
    assert mock.bodies() == [{"model": "gemma3:4b", "stream": True}]


async def test_unreadable_lines_are_skipped() -> None:
    events = [{"status": "pulling manifest"}, {"status": "success"}]
    body = "not json\n[1, 2]\n" + "\n".join(json.dumps(e) for e in events) + '\n{"total": 3}\n'
    mock = OllamaMock(pull=httpx2.Response(200, content=body.encode()))

    progress = await collect(engine_for(mock))

    assert [p.status for p in progress] == ["pulling manifest", "success"]


async def test_an_error_line_raises_engine_error() -> None:
    events = [{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}]
    mock = OllamaMock(pull=pull_response(events))

    with pytest.raises(EngineError, match="file does not exist") as error:
        await collect(engine_for(mock), "no-such-model")

    assert not isinstance(error.value, EngineUnavailable)


async def test_an_error_status_raises_engine_error() -> None:
    mock = OllamaMock(pull=httpx2.Response(400, json={"error": "invalid model name"}))

    with pytest.raises(EngineError, match="invalid model name"):
        await collect(engine_for(mock), "Bad Name")


async def test_a_stream_that_stops_before_success_is_unavailable() -> None:
    mock = OllamaMock(pull=pull_response(PULL_EVENTS[:3]))

    with pytest.raises(EngineUnavailable, match="stopped before"):
        await collect(engine_for(mock))


async def test_ollama_not_running_is_unavailable_with_the_hint() -> None:
    mock = OllamaMock(pull=OllamaMock.refused)

    with pytest.raises(EngineUnavailable) as error:
        await collect(engine_for(mock))

    assert "Could not reach Ollama at http://127.0.0.1:11434" in error.value.message
    assert INSTALL_HINT in error.value.message


async def test_a_silent_ollama_times_out() -> None:
    def timeout(_mock: OllamaMock, request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("timed out", request=request)

    mock = OllamaMock(pull=timeout)

    with pytest.raises(EngineUnavailable, match="stopped answering"):
        await collect(engine_for(mock))


def test_the_recommended_model_is_a_small_tagged_model() -> None:
    assert RECOMMENDED_MODEL == "gemma4:e4b"
