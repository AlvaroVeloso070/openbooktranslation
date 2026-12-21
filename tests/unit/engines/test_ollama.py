"""``ollama``: request shape, response parsing, error mapping and health, against a mocked
transport (no socket is opened)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Mapping

import httpx2
import pytest
from pydantic import BaseModel

from openbooktranslation.engines import ollama as ollama_module
from openbooktranslation.engines.base import (
    TRANSLATION_OUTPUT_SCHEMA,
    BlockIn,
    HealthStatus,
    TranslationRequest,
    Usage,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.install.start import StartPlan
from openbooktranslation.engines.locate import LocatedTool
from openbooktranslation.engines.ollama import (
    ANALYSIS_BATCH_TOKENS,
    AUTH_HINT,
    CHAT_MODEL_HINT,
    CONTEXT_HINT,
    DEFAULT_NUM_CTX,
    DEFAULT_TEMPERATURE,
    INSTALL_HINT,
    MODEL_HINT,
    START_HINT,
    OllamaEngine,
    find_ollama,
    ollama_base_url,
    release_loaded_models,
    start_ollama,
)
from openbooktranslation.engines.registry import get_engine_info
from openbooktranslation.pipeline.config import AnalyzeStage
from tests.helpers.ollama_mock import (
    EMBEDDING_SHOW,
    OllamaMock,
    chat_response,
    show_by_model,
    show_response,
    tags_response,
    unload_response,
)

REAL_FIND_OLLAMA = find_ollama
"""The real lookup (the suite's conftest replaces ``ollama.find_ollama`` with "not found")."""
NOW = 1_800_000_000.0
REQUEST = TranslationRequest(
    system="Translate from English to Italian.",
    model="claude-opus-5-5",
    blocks=[BlockIn(id="b1", text="Good ⟦1⟧morning⟦/1⟧.")],
)
GOOD = json.dumps({"translations": [{"id": "b1", "text": "Buon ⟦1⟧giorno⟦/1⟧."}]})


def engine_for(mock: OllamaMock, **kwargs: object) -> OllamaEngine:
    options: dict[str, object] = {"default_model": "gemma3", "env": {}, "clock": lambda: NOW}
    options.update(kwargs)
    return OllamaEngine(transport=mock.transport, **options)  # type: ignore[arg-type]


# ---------------------------------------------------------------- host


@pytest.mark.parametrize(
    ("value", "url"),
    [
        (None, "http://127.0.0.1:11434"),
        ("", "http://127.0.0.1:11434"),
        ("127.0.0.1", "http://127.0.0.1:11434"),
        ("0.0.0.0", "http://127.0.0.1:11434"),  # noqa: S104 - a client address
        ("0.0.0.0:8080", "http://127.0.0.1:8080"),
        (":9999", "http://127.0.0.1:9999"),
        ("gpu-box.lan:11434", "http://gpu-box.lan:11434"),
        ("http://localhost", "http://localhost:11434"),
        ("https://ollama.example.com", "https://ollama.example.com:443"),
        ("https://example.com/ollama/", "https://example.com:443/ollama"),
        ("[::1]:11434", "http://[::1]:11434"),
    ],
)
def test_base_url_from_ollama_host(value: str | None, url: str) -> None:
    assert ollama_base_url(value) == url


def test_host_comes_from_the_environment_unless_given() -> None:
    assert OllamaEngine(env={"OLLAMA_HOST": "box:1234"}).base_url == "http://box:1234"
    assert OllamaEngine(env={"OLLAMA_HOST": "box"}, host="other").base_url == ("http://other:11434")
    assert OllamaEngine(env={}).base_url == "http://127.0.0.1:11434"


def test_the_book_analysis_is_split_into_shorter_requests() -> None:
    assert OllamaEngine.capabilities.analysis_batch_tokens == ANALYSIS_BATCH_TOKENS
    assert AnalyzeStage().max_total_tokens > ANALYSIS_BATCH_TOKENS


def test_a_local_model_reviews_every_paragraph_by_default() -> None:
    assert OllamaEngine.capabilities.review_scope == "all"
    assert get_engine_info("ollama").capabilities.review_scope == "all"
    assert get_engine_info("claude-subscription").capabilities.review_scope == "findings"


def test_client_ignores_proxy_settings() -> None:
    client = OllamaEngine(env={})._client(5)
    assert client.trust_env is False


# ---------------------------------------------------------------- translate


async def test_translate_sends_a_structured_chat_request() -> None:
    mock = OllamaMock(chat=chat_response(GOOD))

    result = await engine_for(mock).translate(REQUEST)

    assert result.translations == {"b1": "Buon ⟦1⟧giorno⟦/1⟧."}
    assert result.usage == Usage(input_tokens=812, output_tokens=143)
    assert result.model == "gemma3:latest"
    [request] = mock.requests
    assert request.method == "POST"
    assert str(request.url) == "http://127.0.0.1:11434/api/chat"
    body = mock.bodies()[0]
    assert body["model"] == "gemma3"  # the Claude model id was replaced by the default
    assert body["stream"] is False
    assert body["format"] == TRANSLATION_OUTPUT_SCHEMA
    assert body["options"] == {"num_ctx": DEFAULT_NUM_CTX, "temperature": DEFAULT_TEMPERATURE}
    system, user = body["messages"]
    assert system == {"role": "system", "content": REQUEST.system}
    assert user["role"] == "user"
    assert '"id": "b1"' in user["content"]


async def test_explicit_model_and_no_options() -> None:
    mock = OllamaMock(chat=chat_response(GOOD, model="qwen3:8b"))
    request = REQUEST.model_copy(update={"model": "qwen3:8b"})

    result = await engine_for(mock, num_ctx=None, temperature=None).translate(request)

    body = mock.bodies()[0]
    assert body["model"] == "qwen3:8b"
    assert "options" not in body
    assert result.model == "qwen3:8b"


async def test_no_model_selected() -> None:
    mock = OllamaMock(chat=chat_response(GOOD))

    with pytest.raises(EngineError) as info:
        await engine_for(mock, default_model=None).translate(REQUEST)
    assert MODEL_HINT in info.value.message
    assert mock.requests == []


async def test_missing_counts_and_model_fall_back() -> None:
    response = chat_response(GOOD, prompt_eval_count=None, eval_count=None)
    data = json.loads(response.content)
    del data["model"]
    mock = OllamaMock(chat=httpx2.Response(200, json=data))

    result = await engine_for(mock).translate(REQUEST)

    assert result.usage == Usage()
    assert result.model == "gemma3"


async def test_truncated_answer() -> None:
    mock = OllamaMock(chat=chat_response(GOOD[:20], done_reason="length"))

    with pytest.raises(InvalidOutput) as info:
        await engine_for(mock).translate(REQUEST)
    assert info.value.reason is InvalidOutputReason.TRUNCATED


async def test_empty_answer() -> None:
    mock = OllamaMock(chat=chat_response("   "))

    with pytest.raises(InvalidOutput) as info:
        await engine_for(mock).translate(REQUEST)
    assert info.value.reason is InvalidOutputReason.NO_OUTPUT


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(200, content=b"not json"),
        httpx2.Response(200, json={"done": True}),
        httpx2.Response(200, json=["a"]),
        httpx2.Response(200, json={"message": {"role": "assistant", "content": 3}}),
    ],
)
async def test_unexpected_response_shape(response: httpx2.Response) -> None:
    with pytest.raises(InvalidOutput) as info:
        await engine_for(OllamaMock(chat=response)).translate(REQUEST)
    assert info.value.reason is InvalidOutputReason.BAD_SHAPE


async def test_complete_json_uses_the_schema_as_format() -> None:
    class Answer(BaseModel):
        terms: list[str]

    mock = OllamaMock(chat=chat_response('{"terms": ["Frodo"]}'))

    answer = await engine_for(mock).complete_json("SYS", "Terms?", Answer, model="llama3.3")

    assert answer == Answer(terms=["Frodo"])
    body = mock.bodies()[0]
    assert body["format"] == Answer.model_json_schema()
    assert body["model"] == "llama3.3"


# ---------------------------------------------------------------- context window


class Terms(BaseModel):
    terms: list[str]


TERMS = chat_response('{"terms": []}')
BIG_USER = "x" * 100_000
"""~25 000 estimated tokens, times 1.25, + 8192 for the answer = 39 444 needed → 40 960."""


def paths(mock: OllamaMock) -> list[str]:
    return [request.url.path for request in mock.requests]


async def test_a_small_request_keeps_the_default_window_without_asking_the_model() -> None:
    mock = OllamaMock(chat=TERMS, show=show_response(131072))

    await engine_for(mock).complete_json("S", "Terms?", Terms)

    assert paths(mock) == ["/api/chat"]
    assert mock.bodies()[0]["options"]["num_ctx"] == DEFAULT_NUM_CTX


async def test_a_large_request_grows_the_window_in_steps() -> None:
    mock = OllamaMock(chat=TERMS, show=show_response(131072))
    engine = engine_for(mock)

    await engine.complete_json("S", BIG_USER, Terms, model="gemma4:e4b")
    await engine.complete_json("S", BIG_USER, Terms, model="gemma4:e4b")

    # The model's context length is asked once.
    assert paths(mock) == ["/api/show", "/api/chat", "/api/chat"]
    show, first, second = mock.bodies()
    assert show == {"model": "gemma4:e4b"}
    assert first["options"]["num_ctx"] == second["options"]["num_ctx"] == 40960


async def test_the_window_never_exceeds_the_model_context() -> None:
    mock = OllamaMock(chat=TERMS, show=show_response(40000))

    await engine_for(mock).complete_json("S", BIG_USER, Terms)

    assert mock.bodies()[1]["options"]["num_ctx"] == 40000


async def test_a_request_too_large_for_the_model_is_refused_before_sending() -> None:
    mock = OllamaMock(chat=TERMS, show=show_response(32768))

    with pytest.raises(EngineError) as info:
        await engine_for(mock).complete_json("S", BIG_USER, Terms)

    assert type(info.value) is EngineError
    assert "needs about 39444 tokens" in info.value.message
    assert "'gemma3' holds 32768" in info.value.message
    assert CONTEXT_HINT in info.value.message
    assert paths(mock) == ["/api/show"]


@pytest.mark.parametrize(
    "show",
    [
        None,  # 404
        OllamaMock.refused,
        httpx2.Response(200, content=b"not json"),
        httpx2.Response(200, json=["a"]),
        httpx2.Response(200, json={"model_info": {"gemma3.context_length": "big"}}),
        httpx2.Response(200, json={"model_info": {"gemma3.context_length": 0}}),
        httpx2.Response(200, json={"details": {}}),
    ],
)
async def test_an_unknown_model_context_does_not_cap_the_window(show: object) -> None:
    mock = OllamaMock(chat=TERMS, show=show)  # type: ignore[arg-type]

    await engine_for(mock).complete_json("S", BIG_USER, Terms)

    assert mock.bodies()[-1]["options"]["num_ctx"] == 40960


async def test_a_large_chunk_leaves_room_for_its_translation() -> None:
    text = "y" * 40_000  # ~10 000 tokens; the answer needs about as many again, twice
    request = REQUEST.model_copy(update={"blocks": [BlockIn(id="b1", text=text)]})
    mock = OllamaMock(
        chat=chat_response(json.dumps({"translations": [{"id": "b1", "text": "z"}]})),
        show=show_response(131072),
    )

    await engine_for(mock).translate(request)

    num_ctx = mock.bodies()[-1]["options"]["num_ctx"]
    # ≈ 12 600 for the prompt (times 1.25) + 21 024 for the answer → 5 steps of 8192.
    assert num_ctx == 40960


async def test_without_num_ctx_the_window_is_left_to_ollama() -> None:
    mock = OllamaMock(chat=TERMS, show=show_response(8192))

    await engine_for(mock, num_ctx=None).complete_json("S", BIG_USER, Terms)

    assert paths(mock) == ["/api/chat"]
    assert "num_ctx" not in mock.bodies()[0]["options"]


async def test_an_embedding_model_is_refused_with_what_to_do() -> None:
    detail = '"bge-m3:latest" does not support chat'
    mock = OllamaMock(chat=httpx2.Response(400, json={"error": detail}))

    with pytest.raises(EngineError) as info:
        await engine_for(mock, default_model="bge-m3:latest").translate(REQUEST)

    assert type(info.value) is EngineError
    assert info.value.message.startswith(
        "The Ollama model 'bge-m3:latest' is an embedding model: it cannot translate."
    )
    assert info.value.message.endswith(CHAT_MODEL_HINT)


async def test_the_context_length_and_capabilities_are_read_once_per_model() -> None:
    mock = OllamaMock(tags=tags_response(["gemma3"]), chat=TERMS, show=show_response(131072))
    engine = engine_for(mock)

    assert await engine.chat_models() == ["gemma3"]
    await engine.complete_json("S", BIG_USER, Terms)

    assert paths(mock) == ["/api/tags", "/api/show", "/api/chat"]
    assert mock.bodies()[-1]["options"]["num_ctx"] == 40960


async def test_ollama_context_errors_tell_what_to_change() -> None:
    detail = (
        "the prompt is longer than the context length currently available to the model; "
        "shorten the prompt, adjust the context length in settings, or use a model with a "
        "longer context length"
    )
    mock = OllamaMock(chat=httpx2.Response(400, json={"error": detail}))

    with pytest.raises(EngineError) as info:
        await engine_for(mock).translate(REQUEST)

    assert type(info.value) is EngineError
    assert info.value.message.startswith("Ollama error (400): the prompt is longer")
    assert info.value.message.endswith(CONTEXT_HINT)


# ---------------------------------------------------------------- errors


async def test_missing_model_tells_how_to_pull_it() -> None:
    mock = OllamaMock(chat=httpx2.Response(404, json={"error": "model 'gemma3' not found"}))

    with pytest.raises(EngineError) as info:
        await engine_for(mock).translate(REQUEST)
    assert type(info.value) is EngineError
    assert "`ollama pull gemma3`" in info.value.message
    assert "model 'gemma3' not found" in info.value.message


async def test_unauthorized_is_auth_required() -> None:
    mock = OllamaMock(chat=httpx2.Response(401, json={"error": "unauthorized"}))

    with pytest.raises(AuthRequired) as info:
        await engine_for(mock).translate(REQUEST)
    assert info.value.hint == AUTH_HINT


@pytest.mark.parametrize(
    ("headers", "retry_after"),
    [
        ({"retry-after": "12"}, 12.0),
        ({"retry-after": "Fri, 15 Jan 2027 08:00:30 GMT"}, 30.0),
        ({"retry-after": "soon"}, None),
        ({}, None),
    ],
)
async def test_rate_limited(headers: dict[str, str], retry_after: float | None) -> None:
    mock = OllamaMock(chat=httpx2.Response(429, text="slow down", headers=headers))
    clock = 1_800_000_000.0  # 2027-01-15T08:00:00Z

    with pytest.raises(RateLimited) as info:
        await engine_for(mock, clock=lambda: clock).translate(REQUEST)
    assert info.value.retry_after == (pytest.approx(retry_after) if retry_after else None)
    assert "slow down" in info.value.message


async def test_server_error_is_unavailable() -> None:
    mock = OllamaMock(
        chat=httpx2.Response(500, json={"error": "llama runner process has terminated"})
    )

    with pytest.raises(EngineUnavailable, match="llama runner"):
        await engine_for(mock).translate(REQUEST)


async def test_bad_request_is_an_engine_error() -> None:
    mock = OllamaMock(chat=httpx2.Response(400, json={"error": {"nested": "odd"}}))

    with pytest.raises(EngineError, match=r"Ollama error \(400\)") as info:
        await engine_for(mock).translate(REQUEST)
    assert type(info.value) is EngineError


async def test_connection_refused_is_unavailable() -> None:
    mock = OllamaMock(chat=OllamaMock.refused)

    with pytest.raises(EngineUnavailable) as info:
        await engine_for(mock).translate(REQUEST)
    assert type(info.value) is EngineUnavailable
    assert "Could not reach Ollama at http://127.0.0.1:11434" in info.value.message
    assert INSTALL_HINT in info.value.message


async def test_read_timeout_is_unavailable() -> None:
    def slow(_: OllamaMock, request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("timed out", request=request)

    with pytest.raises(EngineUnavailable, match="did not answer within 5 s"):
        await engine_for(OllamaMock(chat=slow), timeout=5).translate(REQUEST)


def test_concurrency_must_be_positive() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        OllamaEngine(concurrency=0)


# ---------------------------------------------------------------- health


async def test_health_lists_installed_models() -> None:
    mock = OllamaMock(tags=tags_response(["gemma3:latest", "qwen3:8b"]))

    health = await engine_for(mock).health()

    assert health.status is HealthStatus.OK
    assert health.message == "Ollama is running. Installed models: gemma3:latest, qwen3:8b."
    assert str(mock.requests[0].url) == "http://127.0.0.1:11434/api/tags"


async def test_health_shortens_a_long_model_list() -> None:
    names = [f"model{i}:latest" for i in range(8)]
    health = await engine_for(OllamaMock(tags=tags_response(names)), default_model=None).health()
    assert health.message is not None
    assert health.message.endswith("model4:latest, … (8 models).")


async def test_health_missing_default_model_hints_pull() -> None:
    mock = OllamaMock(tags=tags_response(["qwen3:8b"]))

    health = await engine_for(mock, default_model="gemma3").health()

    assert health.status is HealthStatus.ERROR
    assert health.hint == "Run `ollama pull gemma3`."


async def test_health_tagged_default_model_must_match_exactly() -> None:
    mock = OllamaMock(tags=tags_response(["gemma3:latest"]))
    assert (await engine_for(mock, default_model="gemma3:latest").health()).status is (
        HealthStatus.OK
    )
    assert (await engine_for(mock, default_model="gemma3:27b").health()).status is (
        HealthStatus.ERROR
    )


async def test_health_lists_only_the_chat_models() -> None:
    mock = OllamaMock(
        tags=tags_response(["gemma3:latest", "bge-m3:latest"]),
        show=show_by_model(
            {"gemma3:latest": show_response(131072), "bge-m3:latest": EMBEDDING_SHOW}
        ),
    )

    health = await engine_for(mock).health()

    assert health.status is HealthStatus.OK
    assert health.message == "Ollama is running. Installed models: gemma3:latest."


async def test_health_with_only_embedding_models_asks_for_a_chat_model() -> None:
    mock = OllamaMock(tags=tags_response(["bge-m3:latest"]), show=EMBEDDING_SHOW)

    health = await engine_for(mock, default_model=None).health()

    assert health.status is HealthStatus.ERROR
    assert health.message == (
        "Ollama is running, but only embedding models are installed (bge-m3:latest); "
        "translation needs a chat model."
    )
    assert health.hint == CHAT_MODEL_HINT


async def test_health_an_embedding_default_model_cannot_translate() -> None:
    mock = OllamaMock(
        tags=tags_response(["gemma3:latest", "bge-m3:latest"]),
        show=show_by_model(
            {"gemma3:latest": show_response(131072), "bge-m3:latest": EMBEDDING_SHOW}
        ),
    )

    health = await engine_for(mock, default_model="bge-m3").health()

    assert health.status is HealthStatus.ERROR
    assert health.message == "The model 'bge-m3' is an embedding model: it cannot translate."
    assert health.hint == CHAT_MODEL_HINT


async def test_health_no_models_installed() -> None:
    health = await engine_for(OllamaMock(tags=tags_response([]))).health()
    assert health.status is HealthStatus.ERROR
    assert health.hint == MODEL_HINT


async def test_health_ignores_malformed_entries() -> None:
    mock = OllamaMock(tags=httpx2.Response(200, json={"models": [{"name": 1}, "x", {"name": "a"}]}))
    health = await engine_for(mock, default_model=None).health()
    assert health.message == "Ollama is running. Installed models: a."


@pytest.mark.parametrize(
    "response",
    [httpx2.Response(200, content=b"<html>"), httpx2.Response(200, json=[1])],
)
async def test_health_invalid_answers(response: httpx2.Response) -> None:
    health = await engine_for(OllamaMock(tags=response)).health()
    assert health.status is HealthStatus.ERROR


async def test_health_server_error() -> None:
    mock = OllamaMock(tags=httpx2.Response(502, text="Bad Gateway"))
    health = await engine_for(mock).health()
    assert health.status is HealthStatus.ERROR
    assert health.message == "Ollama error (502): Bad Gateway"


async def test_health_not_running() -> None:
    health = await engine_for(OllamaMock(tags=OllamaMock.refused)).health()
    assert health.status is HealthStatus.NOT_INSTALLED
    assert health.hint == INSTALL_HINT


async def test_health_installed_but_not_running_does_not_offer_to_install() -> None:
    path = r"C:\Users\me\AppData\Local\Programs\Ollama\ollama.exe"
    engine = engine_for(OllamaMock(tags=OllamaMock.refused), locate=lambda: path)

    health = await engine.health()

    assert health.status is HealthStatus.ERROR
    assert health.message == (
        f"Ollama is installed ({path}) but not running: nothing answers at http://127.0.0.1:11434."
    )
    assert health.hint == START_HINT
    assert health.can_start is True


async def test_health_cannot_start_an_ollama_on_another_computer() -> None:
    engine = engine_for(
        OllamaMock(tags=OllamaMock.refused),
        env={"OLLAMA_HOST": "gpu-box:11434"},
        locate=lambda: "/usr/local/bin/ollama",
    )

    health = await engine.health()

    assert health.status is HealthStatus.ERROR
    assert health.can_start is False


@pytest.mark.parametrize(
    ("host", "local"),
    [
        (None, True),
        ("localhost:11434", True),
        ("[::1]:11434", True),
        ("0.0.0.0", True),  # noqa: S104 - a client address
        ("192.168.0.9", False),
        ("https://ollama.example.com", False),
    ],
)
def test_is_local(host: str | None, local: bool) -> None:
    env = {} if host is None else {"OLLAMA_HOST": host}
    assert OllamaEngine(env=env).is_local is local


async def test_health_not_installed_cannot_start() -> None:
    health = await engine_for(OllamaMock(tags=OllamaMock.refused)).health()
    assert health.can_start is False


async def test_health_looks_for_the_ollama_command_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Mapping[str, str] | None] = []

    def found(env: Mapping[str, str] | None = None) -> str | None:
        seen.append(env)
        return "/usr/local/bin/ollama"

    monkeypatch.setattr(ollama_module, "find_ollama", found)

    health = await engine_for(OllamaMock(tags=OllamaMock.refused)).health()

    assert health.status is HealthStatus.ERROR
    assert seen == [{}]  # the engine's own environment


def test_find_ollama_checks_path_and_the_standard_folders(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, Mapping[str, str] | None]] = []

    def find_cli(name: str, *, env: Mapping[str, str] | None = None) -> LocatedTool | None:
        calls.append((name, env))
        return LocatedTool("/opt/ollama/bin/ollama", "standard") if env else None

    monkeypatch.setattr(ollama_module, "find_cli", find_cli)

    assert REAL_FIND_OLLAMA({"PATH": "/opt"}) == "/opt/ollama/bin/ollama"
    assert REAL_FIND_OLLAMA() is None
    assert calls == [("ollama", {"PATH": "/opt"}), ("ollama", None)]


async def test_health_refused_by_a_proxy() -> None:
    health = await engine_for(OllamaMock(tags=httpx2.Response(403, text="forbidden"))).health()
    assert health.status is HealthStatus.AUTH_REQUIRED
    assert health.hint == AUTH_HINT


# ---------------------------------------------------------------- unloading on quit


def unload_bodies(mock: OllamaMock) -> list[dict[str, object]]:
    return [
        json.loads(request.content)
        for request in mock.requests
        if request.url.path == "/api/generate"
    ]


async def test_release_unloads_each_model_used_once() -> None:
    mock = OllamaMock(chat=chat_response(GOOD), generate=unload_response())
    engine = engine_for(mock)
    await engine.translate(REQUEST)
    await engine.translate(REQUEST)
    await engine.translate(REQUEST.model_copy(update={"model": "qwen3:8b"}))

    await release_loaded_models()

    bodies = sorted(unload_bodies(mock), key=str)
    assert bodies == [
        {"model": "gemma3", "keep_alive": 0},
        {"model": "qwen3:8b", "keep_alive": 0},
    ]
    urls = {str(r.url) for r in mock.requests if r.url.path == "/api/generate"}
    assert urls == {"http://127.0.0.1:11434/api/generate"}

    await release_loaded_models()  # nothing left to unload
    assert len(unload_bodies(mock)) == 2


async def test_release_without_any_model_used_sends_nothing() -> None:
    mock = OllamaMock(tags=tags_response(["gemma3:latest"]), generate=unload_response())
    await engine_for(mock).health()

    await release_loaded_models()

    assert unload_bodies(mock) == []


async def test_a_chat_cancelled_mid_flight_still_gets_its_model_unloaded() -> None:
    mock = OllamaMock(chat=OllamaMock.hang, generate=unload_response())
    task = asyncio.create_task(engine_for(mock).translate(REQUEST))
    await mock.started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    await release_loaded_models()

    assert unload_bodies(mock) == [{"model": "gemma3", "keep_alive": 0}]


async def test_a_request_refused_before_sending_loads_nothing() -> None:
    mock = OllamaMock(chat=TERMS, show=show_response(32768), generate=unload_response())
    with pytest.raises(EngineError):
        await engine_for(mock).complete_json("S", BIG_USER, Terms)

    await release_loaded_models()

    assert unload_bodies(mock) == []


def unload_failed(kind: str) -> object:
    def answer(_: OllamaMock, request: httpx2.Request) -> httpx2.Response:
        if kind == "refused":
            raise httpx2.ConnectError("[Errno 111] Connection refused", request=request)
        if kind == "timeout":
            raise httpx2.ReadTimeout("timed out", request=request)
        return httpx2.Response(500, json={"error": "boom"})

    return answer


@pytest.mark.parametrize("kind", ["refused", "timeout", "error"])
async def test_a_failed_unload_is_ignored(kind: str, caplog: pytest.LogCaptureFixture) -> None:
    mock = OllamaMock(chat=chat_response(GOOD), generate=unload_failed(kind))  # type: ignore[arg-type]
    await engine_for(mock).translate(REQUEST)

    with caplog.at_level(logging.INFO, logger="openbooktranslation.engines.ollama"):
        await release_loaded_models()

    assert len(unload_bodies(mock)) == 1
    assert "unloaded" not in caplog.text


async def test_a_successful_unload_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    mock = OllamaMock(chat=chat_response(GOOD), generate=unload_response())
    await engine_for(mock).translate(REQUEST)

    with caplog.at_level(logging.INFO, logger="openbooktranslation.engines.ollama"):
        await release_loaded_models()

    assert "unloaded 1 Ollama model(s) from memory" in caplog.text


# ---------------------------------------------------------------- start when stopped

OLLAMA_PATH = r"C:\Users\me\AppData\Local\Programs\Ollama\ollama.exe"


class StoppedOllama:
    """An Ollama that refuses connections until :meth:`start` (the starter) runs; it then
    refuses ``probes_before_up`` more probes before it answers."""

    def __init__(
        self,
        *,
        probes_before_up: int = 0,
        starts: bool = True,
        chat: httpx2.Response | None = None,
        context_length: int = 131072,
    ) -> None:
        self.running = False
        self.starts = starts
        self.probes_before_up = probes_before_up
        self.started: list[str] = []
        self.mock = OllamaMock(
            chat=self._when_running(chat or chat_response(GOOD)),
            show=self._when_running(show_response(context_length)),
            tags=self._tags,
        )

    def start(self, path: str) -> str:
        self.started.append(path)
        self.running = self.starts
        return "ollama app.exe"

    def _when_running(
        self, answer: httpx2.Response
    ) -> Callable[[OllamaMock, httpx2.Request], httpx2.Response]:
        def handle(mock: OllamaMock, request: httpx2.Request) -> httpx2.Response:
            if not self.running:
                return OllamaMock.refused(mock, request)
            return httpx2.Response(answer.status_code, content=answer.content)

        return handle

    def _tags(self, mock: OllamaMock, request: httpx2.Request) -> httpx2.Response:
        if not self.running:
            return OllamaMock.refused(mock, request)
        if self.probes_before_up > 0:
            self.probes_before_up -= 1
            return OllamaMock.refused(mock, request)
        return tags_response(["gemma3:latest"])

    def engine(self, **kwargs: object) -> OllamaEngine:
        options: dict[str, object] = {"locate": lambda: OLLAMA_PATH, "starter": self.start}
        options.update(kwargs)
        return engine_for(self.mock, **options)


@pytest.fixture
def quick_polls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ollama_module, "START_POLL_SECONDS", 0.001)


async def test_a_stopped_ollama_is_started_and_the_request_sent_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ollama = StoppedOllama()

    with caplog.at_level(logging.INFO, logger="openbooktranslation.engines.ollama"):
        result = await ollama.engine().translate(REQUEST)

    assert result.translations == {"b1": "Buon ⟦1⟧giorno⟦/1⟧."}
    assert ollama.started == [OLLAMA_PATH]
    # Refused, the probe before the start, the probe after it, the request again.
    assert paths(ollama.mock) == ["/api/chat", "/api/tags", "/api/tags", "/api/chat"]
    assert "Ollama was not running; started it: ollama app.exe" in caplog.text


async def test_the_model_context_is_asked_again_once_ollama_answers() -> None:
    ollama = StoppedOllama(chat=TERMS, context_length=40000)

    await ollama.engine().complete_json("S", BIG_USER, Terms)

    assert paths(ollama.mock) == [
        "/api/show",
        "/api/chat",
        "/api/tags",
        "/api/tags",
        "/api/show",
        "/api/chat",
    ]
    # Not cached as "unknown" while Ollama was stopped: the window is capped by the model.
    assert ollama.mock.bodies()[-1]["options"]["num_ctx"] == 40000


async def test_a_started_ollama_is_waited_for(quick_polls: None) -> None:
    ollama = StoppedOllama(probes_before_up=3)

    await ollama.engine().translate(REQUEST)

    assert paths(ollama.mock).count("/api/tags") == 5  # before the start, then 3 refused + 1


async def test_an_ollama_that_never_answers_says_so(quick_polls: None) -> None:
    ollama = StoppedOllama(starts=False)

    with pytest.raises(EngineUnavailable) as info:
        await ollama.engine(start_wait=0.01).translate(REQUEST)

    assert type(info.value) is EngineUnavailable
    assert info.value.message.startswith(
        "Ollama was started (ollama app.exe) but did not answer at http://127.0.0.1:11434 "
        "within 0.01 s."
    )
    assert START_HINT in info.value.message


async def test_concurrent_requests_start_ollama_once() -> None:
    ollama = StoppedOllama()
    engine = ollama.engine(concurrency=3)

    results = await asyncio.gather(*(engine.translate(REQUEST) for _ in range(3)))

    assert len(results) == 3
    assert ollama.started == [OLLAMA_PATH]


async def test_an_engine_starts_ollama_only_once() -> None:
    ollama = StoppedOllama()
    engine = ollama.engine()
    await engine.translate(REQUEST)
    ollama.running = False  # stopped again while the job runs

    with pytest.raises(EngineUnavailable) as info:
        await engine.translate(REQUEST)

    assert type(info.value) is EngineUnavailable
    assert "Could not reach Ollama" in info.value.message
    assert ollama.started == [OLLAMA_PATH]


async def test_a_request_refused_after_the_start_is_reported() -> None:
    ollama = StoppedOllama()
    ollama.mock.answers["/api/chat"] = OllamaMock.refused  # Ollama answers, but not chats

    with pytest.raises(EngineUnavailable) as info:
        await ollama.engine().translate(REQUEST)

    assert type(info.value) is EngineUnavailable
    assert "Could not reach Ollama" in info.value.message
    assert paths(ollama.mock).count("/api/chat") == 2


@pytest.mark.parametrize(
    "options",
    [
        {"locate": lambda: None},  # not installed
        {"env": {"OLLAMA_HOST": "gpu-box:11434"}},  # another computer
        {"autostart": False},
    ],
    ids=["not-installed", "remote", "autostart-off"],
)
async def test_ollama_is_not_started_when_it_cannot_help(options: dict[str, object]) -> None:
    ollama = StoppedOllama()

    with pytest.raises(EngineUnavailable, match="Could not reach Ollama"):
        await ollama.engine(**options).translate(REQUEST)

    assert ollama.started == []


async def test_a_start_that_fails_reports_the_original_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(_: str) -> str:
        raise PermissionError("Access is denied")

    ollama = StoppedOllama()

    with (
        caplog.at_level(logging.WARNING, logger="openbooktranslation.engines.ollama"),
        pytest.raises(EngineUnavailable, match="Could not reach Ollama"),
    ):
        await ollama.engine(starter=broken).translate(REQUEST)

    assert f"Could not start Ollama ({OLLAMA_PATH}): Access is denied" in caplog.text


async def test_an_ollama_only_the_user_can_start_says_how() -> None:
    def service(_: str) -> str:
        raise EngineUnavailable("Start it with `sudo systemctl start ollama`")

    with pytest.raises(EngineUnavailable, match="sudo systemctl start ollama"):
        await StoppedOllama().engine(starter=service).translate(REQUEST)


async def test_health_never_starts_ollama() -> None:
    ollama = StoppedOllama()

    health = await ollama.engine().health()

    assert health.can_start is True
    assert ollama.started == []


def test_start_ollama_runs_the_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    spawned: list[tuple[tuple[str, ...], str]] = []
    monkeypatch.setattr(ollama_module.sys, "platform", "win32")
    monkeypatch.setattr(
        ollama_module, "start_plan", lambda path, platform: StartPlan(argv=(path, "serve"))
    )
    monkeypatch.setattr(
        ollama_module, "start_detached", lambda argv, platform: spawned.append((argv, platform))
    )

    assert start_ollama(r"C:\Ollama\ollama.exe") == r"C:\Ollama\ollama.exe serve"
    assert spawned == [((r"C:\Ollama\ollama.exe", "serve"), "win32")]


def test_start_ollama_cannot_start_a_system_service(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ollama_module, "start_plan", lambda path, platform: StartPlan(manual="sudo x")
    )
    monkeypatch.setattr(ollama_module, "start_detached", pytest.fail)

    with pytest.raises(
        EngineUnavailable, match=r"Start it with `sudo x` \(it asks for your password\)"
    ):
        start_ollama("/usr/local/bin/ollama")
