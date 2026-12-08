"""Engine routes added for the v2 UI (E12): the model lists, and whether each engine looks set
up (``configured``, answered without a health check)."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from openbooktranslation.engines import credentials, ollama
from openbooktranslation.engines.base import Engine, EngineHealth
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.ollama import OllamaEngine
from openbooktranslation.engines.registry import (
    EngineInfo,
    EngineRegistry,
    UnknownEngineError,
    get_engine_info,
)
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.settings import Settings
from tests.helpers.ollama_mock import OllamaMock, tags_response

from .conftest import ORIGIN, Api, client_for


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


# ---------------------------------------------------------------- configured


FAKE_KEY = "sk-ant-api03-test-not-a-real-key-0000"


@pytest.fixture
def nothing_installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty ``PATH``, no API key variable, Ollama expected on this computer."""
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    for name in ("ANTHROPIC_API_KEY", "OLLAMA_HOST"):
        monkeypatch.delenv(name, raising=False)
    return empty


def make_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)
    return path


async def configured(client: httpx.AsyncClient) -> dict[str, bool | None]:
    response = await client.get("/api/engines")
    assert response.status_code == 200
    return {engine["id"]: engine["configured"] for engine in response.json()}


async def test_engines_say_whether_they_are_configured(api: Api, nothing_installed: Path) -> None:
    assert await configured(api.client) == {
        "claude-subscription": False,
        "anthropic-api": False,
        "codex-cli": False,
        "gemini-cli": False,
        "ollama": False,
        "fake": False,
    }


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX execute bit")
async def test_configured_follows_path_cli_path_and_the_api_key(
    api: Api, nothing_installed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_executable(nothing_installed / "claude")
    codex = make_executable(tmp_path / "tools" / "codex")
    monkeypatch.setattr(ollama, "find_ollama", lambda env=None: "/usr/local/bin/ollama")
    saved = await api.client.put(
        "/api/settings",
        json={"engines": {"codex-cli": {"cli_path": str(codex)}}},
        headers={"Origin": ORIGIN},
    )
    assert saved.status_code == 200
    credentials.save_api_key("anthropic-api", FAKE_KEY)

    response = await api.client.get("/api/engines")

    assert {e["id"]: e["configured"] for e in response.json()} == {
        "claude-subscription": True,
        "anthropic-api": True,
        "codex-cli": True,
        "gemini-cli": False,
        "ollama": True,
        "fake": False,
    }
    assert FAKE_KEY not in response.text


async def test_the_api_key_variable_counts_by_its_presence(
    api: Api, nothing_installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)

    response = await api.client.get("/api/engines")

    assert {e["id"]: e["configured"] for e in response.json()}["anthropic-api"] is True
    assert FAKE_KEY not in response.text


async def test_configured_is_unknown_for_an_ollama_on_another_computer(
    api: Api, nothing_installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OLLAMA_HOST", "gpu-box.lan:11434")

    assert (await configured(api.client))["ollama"] is None


def _registry_of(factory: Callable[..., Engine]) -> EngineRegistry:
    base = get_engine_info("codex-cli")
    return EngineRegistry(
        [
            EngineInfo(
                id="probe",
                display_name="Probe",
                subscription_based=False,
                setup_hint="Install the probe.",
                capabilities=base.capabilities,
                factory=factory,
            )
        ]
    )


class _NoHealthEngine(FakeEngine):
    async def health(self) -> EngineHealth:
        raise AssertionError("GET /api/engines ran a health check")


def _broken(**_: Any) -> Engine:
    raise RuntimeError("the SDK could not be loaded")


@pytest.mark.parametrize(
    ("factory", "expected"),
    [
        (lambda **_: _NoHealthEngine(configured=True), True),
        (lambda **_: _NoHealthEngine(configured=None), None),
        (_broken, None),
    ],
)
async def test_configured_never_checks_health_and_is_null_when_it_cannot_tell(
    settings: Settings, factory: Callable[..., Engine], expected: bool | None
) -> None:
    app = create_app(
        settings, engine_registry=_registry_of(factory), options=ServerOptions(static_dir=None)
    )
    async with client_for(app) as client:
        assert await configured(client) == {"probe": expected}


def test_configured_of_an_unknown_engine_raises(settings: Settings) -> None:
    app = create_app(settings, options=ServerOptions(static_dir=None))

    with pytest.raises(UnknownEngineError):
        app.state.obt.health.configured("nope")
