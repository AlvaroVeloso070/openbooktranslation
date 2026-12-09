"""Model lists per engine (E12-1): static lists with one default, Ollama's installed models."""

from __future__ import annotations

import httpx2
import pytest

from openbooktranslation.engines.base import DEFAULT_CLAUDE_MODEL
from openbooktranslation.engines.models import STATIC_MODELS, engine_models
from openbooktranslation.engines.ollama import OllamaEngine
from openbooktranslation.engines.registry import EngineInfo, get_engine_info, list_engines
from tests.helpers.ollama_mock import (
    EMBEDDING_SHOW,
    OllamaMock,
    show_by_model,
    show_response,
    tags_response,
)


def ollama_info(mock: OllamaMock, **options: object) -> EngineInfo:
    base = get_engine_info("ollama")
    return EngineInfo(
        id=base.id,
        display_name=base.display_name,
        subscription_based=base.subscription_based,
        setup_hint=base.setup_hint,
        capabilities=base.capabilities,
        factory=lambda **_: OllamaEngine(transport=mock.transport, env={}, **options),  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("engine_id", sorted(STATIC_MODELS))
async def test_static_lists_have_exactly_one_default(engine_id: str) -> None:
    result = await engine_models(get_engine_info(engine_id))

    assert result.engine == engine_id
    assert result.models
    assert sum(model.default for model in result.models) == 1
    assert result.unavailable_reason is None
    ids = [model.id for model in result.models]
    assert len(set(ids)) == len(ids)
    assert all(model.display_name for model in result.models)


@pytest.mark.parametrize("engine_id", ["claude-subscription", "anthropic-api"])
async def test_claude_engines_share_one_list_with_the_engine_default(engine_id: str) -> None:
    result = await engine_models(get_engine_info(engine_id))

    assert [model.id for model in result.models] == [
        "claude-fable-5-2",
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
    ]
    assert next(m.id for m in result.models if m.default) == DEFAULT_CLAUDE_MODEL


async def test_cli_engines_offer_their_own_default() -> None:
    codex = await engine_models(get_engine_info("codex-cli"))
    gemini = await engine_models(get_engine_info("gemini-cli"))

    assert [(m.id, m.default) for m in codex.models] == [("default", True)]
    assert [m.id for m in gemini.models] == ["auto", "pro", "flash", "flash-lite"]
    assert next(m.id for m in gemini.models if m.default) == "auto"


async def test_the_fake_engine_has_one_model() -> None:
    result = await engine_models(get_engine_info("fake"))

    assert [(m.id, m.default) for m in result.models] == [("fake", True)]


def test_every_registered_engine_has_a_list_or_lists_at_runtime() -> None:
    for info in list_engines():
        assert info.id in STATIC_MODELS or info.id == "ollama"


async def test_ollama_lists_the_installed_models() -> None:
    mock = OllamaMock(tags=tags_response(["gemma3:latest", "qwen3:8b"]))

    result = await engine_models(ollama_info(mock))

    assert [(m.id, m.display_name, m.default) for m in result.models] == [
        ("gemma3:latest", "gemma3:latest", False),
        ("qwen3:8b", "qwen3:8b", False),
    ]
    assert result.unavailable_reason is None
    # The tags, then what each model can do (to leave out embedding models).
    assert [request.url.path for request in mock.requests] == [
        "/api/tags",
        "/api/show",
        "/api/show",
    ]


async def test_ollama_leaves_out_embedding_models() -> None:
    mock = OllamaMock(
        tags=tags_response(["qwen3:8b", "bge-m3:latest", "nomic-embed-text:latest"]),
        show=show_by_model(
            {
                "qwen3:8b": show_response(40960, family="qwen3"),
                "bge-m3:latest": EMBEDDING_SHOW,
                "nomic-embed-text:latest": EMBEDDING_SHOW,
            }
        ),
    )

    result = await engine_models(ollama_info(mock))

    assert [m.id for m in result.models] == ["qwen3:8b"]


@pytest.mark.parametrize(
    "show",
    [
        None,  # 404: an Ollama that cannot tell
        OllamaMock.refused,
        httpx2.Response(200, json={"model_info": {}}),  # an older Ollama: no capabilities
        httpx2.Response(200, content=b"not json"),
    ],
)
async def test_ollama_keeps_a_model_whose_capabilities_are_unknown(show: object) -> None:
    mock = OllamaMock(tags=tags_response(["gemma3:latest"]), show=show)  # type: ignore[arg-type]

    result = await engine_models(ollama_info(mock))

    assert [m.id for m in result.models] == ["gemma3:latest"]


async def test_ollama_marks_its_configured_default_model() -> None:
    mock = OllamaMock(tags=tags_response(["gemma3:latest", "qwen3:8b"]))

    result = await engine_models(ollama_info(mock, default_model="gemma3"))

    assert [m.id for m in result.models if m.default] == ["gemma3:latest"]


async def test_ollama_down_gives_an_empty_list_with_a_reason() -> None:
    mock = OllamaMock(tags=OllamaMock.refused)

    result = await engine_models(ollama_info(mock))

    assert result.models == []
    assert result.unavailable_reason is not None
    assert "not reachable" in result.unavailable_reason


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (httpx2.Response(500, json={"error": "boom"}), "Ollama error (500): boom"),
        (httpx2.Response(200, content=b"not json"), "Ollama sent invalid JSON."),
    ],
)
async def test_ollama_errors_give_an_empty_list_with_a_reason(
    response: httpx2.Response, reason: str
) -> None:
    mock = OllamaMock(tags=response)

    result = await engine_models(ollama_info(mock))

    assert (result.models, result.unavailable_reason) == ([], reason)


async def test_an_engine_without_a_list_has_no_models() -> None:
    base = get_engine_info("fake")
    info = EngineInfo(
        id="custom",
        display_name="Custom",
        subscription_based=False,
        setup_hint="none",
        capabilities=base.capabilities,
        factory=base.factory,
    )

    result = await engine_models(info)

    assert (result.models, result.unavailable_reason) == ([], None)
