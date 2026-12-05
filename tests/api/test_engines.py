"""Engine routes added for the v2 UI (E12): the model lists."""

from __future__ import annotations

from openbooktranslation.engines.ollama import OllamaEngine
from openbooktranslation.engines.registry import EngineInfo, EngineRegistry, get_engine_info
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.settings import Settings
from tests.helpers.ollama_mock import OllamaMock, tags_response

from .conftest import Api, client_for


def _ollama_registry(mock: OllamaMock) -> EngineRegistry:
    base = get_engine_info("ollama")
    info = EngineInfo(
        id=base.id,
        display_name=base.display_name,
        subscription_based=base.subscription_based,
        setup_hint=base.setup_hint,
        capabilities=base.capabilities,
        factory=lambda **_: OllamaEngine(transport=mock.transport, env={}),
    )
    return EngineRegistry([info])


async def test_models_of_a_claude_engine(api: Api) -> None:
    response = await api.client.get("/api/engines/anthropic-api/models")

    assert response.status_code == 200
    body = response.json()
    assert body["engine"] == "anthropic-api"
    assert body["unavailable_reason"] is None
    assert {"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", "default": True} in body[
        "models"
    ]
    assert sum(model["default"] for model in body["models"]) == 1


async def test_models_of_ollama_come_from_the_server(settings: Settings) -> None:
    mock = OllamaMock(tags=tags_response(["gemma3:latest"]))
    app = create_app(
        settings, engine_registry=_ollama_registry(mock), options=ServerOptions(static_dir=None)
    )
    async with client_for(app) as client:
        body = (await client.get("/api/engines/ollama/models")).json()

    assert body == {
        "engine": "ollama",
        "models": [{"id": "gemma3:latest", "display_name": "gemma3:latest", "default": False}],
        "unavailable_reason": None,
    }


async def test_models_of_ollama_when_it_is_down(settings: Settings) -> None:
    mock = OllamaMock(tags=OllamaMock.refused)
    app = create_app(
        settings, engine_registry=_ollama_registry(mock), options=ServerOptions(static_dir=None)
    )
    async with client_for(app) as client:
        response = await client.get("/api/engines/ollama/models")

    assert response.status_code == 200
    body = response.json()
    assert body["models"] == []
    assert "not reachable" in body["unavailable_reason"]


async def test_models_of_an_unknown_engine_is_a_404(api: Api) -> None:
    response = await api.client.get("/api/engines/nope/models")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "engine_not_found"
