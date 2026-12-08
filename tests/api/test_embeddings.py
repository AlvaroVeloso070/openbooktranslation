"""``/api/embeddings`` (E17): the providers' status and in-process model downloads, with a tiny
registry model served by a mocked transport and a mocked Ollama (no socket)."""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest

from openbooktranslation.embeddings import onnx
from openbooktranslation.embeddings.onnx import ONNX_MODELS, ModelFile, OnnxModelSpec
from openbooktranslation.engines.ollama import OllamaEngine
from openbooktranslation.engines.registry import EngineInfo, EngineRegistry, list_engines
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.server.model_pull import PullManager
from openbooktranslation.server.routers import embeddings as embeddings_router
from openbooktranslation.settings import Settings
from tests.helpers.ollama_mock import OllamaMock, tags_response

from .conftest import BASE_URL, ORIGIN, FakeSleep, parse_sse

WITH_ORIGIN = {"Origin": ORIGIN}
MODEL = b"onnx graph bytes" * 64
TOKENIZER = b'{"tokenizer": true}'


def file_for(path: str, content: bytes) -> ModelFile:
    return ModelFile(path, len(content), hashlib.sha256(content).hexdigest())


TINY = OnnxModelSpec(
    name="tiny",
    repo="someone/tiny",
    revision="0123456789abcdef",
    model=file_for("onnx/model.onnx", MODEL),
    tokenizer=file_for("tokenizer.json", TOKENIZER),
    pooling="mean",
    prefix="",
    max_tokens=8,
    license="MIT",
)


class Hub:
    def __init__(self, status: int = 200) -> None:
        self.status = status

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        if self.status != 200:
            return httpx2.Response(self.status)
        name = str(request.url).rsplit("/", 1)[-1]
        return httpx2.Response(200, content=MODEL if name == "model.onnx" else TOKENIZER)


@dataclasses.dataclass
class Setup:
    client: httpx.AsyncClient
    hub: Hub
    models: Path


def registry_with(mock: OllamaMock) -> EngineRegistry:
    infos: list[EngineInfo] = []
    for info in list_engines():
        if info.id == "ollama":

            def factory(**_options: Any) -> OllamaEngine:
                return OllamaEngine(transport=mock.transport, env={})

            info = dataclasses.replace(info, factory=factory)
        infos.append(info)
    return EngineRegistry(infos)


@pytest.fixture
async def setup(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Setup]:
    models = tmp_path / "models"
    monkeypatch.setenv(onnx.ENV_MODELS_DIR, str(models))
    monkeypatch.setitem(ONNX_MODELS, "tiny", TINY)
    hub = Hub()
    ollama = OllamaMock(tags=tags_response(["gemma4:e4b", "bge-m3:latest"]))
    app = create_app(
        settings,
        engine_registry=registry_with(ollama),
        options=ServerOptions(static_dir=None),
        sleep=FakeSleep(),
    )
    transport = httpx2.MockTransport(hub.handle)
    app.state.obt.embedding_downloads = PullManager(
        lambda: embeddings_router.onnx_puller(transport=transport)
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL) as client,
    ):
        yield Setup(client, hub, models)


async def test_the_status_lists_models_the_extra_and_ollamas_models(setup: Setup) -> None:
    body = (await setup.client.get("/api/embeddings")).json()

    assert body["models_dir"] == str(setup.models)
    assert isinstance(body["extra_installed"], bool)
    names = [model["name"] for model in body["onnx_models"]]
    assert names[0] == onnx.DEFAULT_ONNX_MODEL  # the default comes first
    assert {"multilingual-e5-small", "tiny"} <= set(names)
    tiny = next(model for model in body["onnx_models"] if model["name"] == "tiny")
    assert tiny == {
        "name": "tiny",
        "license": "MIT",
        "size": TINY.size,
        "downloaded": False,
        "default": False,
    }
    assert body["ollama_default"] == "bge-m3"
    assert body["ollama_suggested"][0] == "bge-m3"
    assert body["ollama_models"] == ["gemma4:e4b", "bge-m3:latest"]


async def test_a_download_streams_progress_then_the_model_is_there(setup: Setup) -> None:
    started = await setup.client.post(
        "/api/embeddings/models/download", json={"name": "tiny"}, headers=WITH_ORIGIN
    )

    assert started.status_code == 202, started.text
    events = parse_sse((await setup.client.get("/api/embeddings/models/download/events")).text)
    progress = [m for m in events if m.get("event") == "progress"]
    assert '"status":"downloading"' in progress[0]["data"]
    assert f'"completed":{TINY.size}' in "".join(m["data"] for m in progress)
    assert events[-1]["event"] == "finished"
    assert '"status":"succeeded"' in events[-1]["data"]
    assert (await setup.client.get("/api/embeddings/models/download")).json()["status"] == (
        "succeeded"
    )
    body = (await setup.client.get("/api/embeddings")).json()
    assert next(m for m in body["onnx_models"] if m["name"] == "tiny")["downloaded"] is True


async def test_a_failed_download_is_reported(setup: Setup) -> None:
    setup.hub.status = 404

    await setup.client.post(
        "/api/embeddings/models/download", json={"name": "tiny"}, headers=WITH_ORIGIN
    )
    events = parse_sse((await setup.client.get("/api/embeddings/models/download/events")).text)

    assert '"status":"failed"' in events[-1]["data"]
    assert "Could not download tokenizer.json" in events[-1]["data"]


async def test_unknown_models_and_missing_origin_are_refused(setup: Setup) -> None:
    unknown = await setup.client.post(
        "/api/embeddings/models/download", json={"name": "nope"}, headers=WITH_ORIGIN
    )
    foreign = await setup.client.post("/api/embeddings/models/download", json={"name": "tiny"})

    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "unknown_model"
    assert foreign.status_code == 403


async def test_nothing_downloaded_yet_is_404_and_cancel_needs_a_download(setup: Setup) -> None:
    status = await setup.client.get("/api/embeddings/models/download")
    events = await setup.client.get("/api/embeddings/models/download/events")
    cancel = await setup.client.delete("/api/embeddings/models/download", headers=WITH_ORIGIN)

    assert status.json()["error"]["code"] == "pull_not_found"
    assert events.status_code == 404
    assert cancel.json()["error"]["code"] == "pull_not_running"


async def test_one_download_at_a_time_and_cancel(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    async def hang(*_args: object, **_kwargs: object) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(onnx, "download_model", hang)

    first = await setup.client.post(
        "/api/embeddings/models/download", json={"name": "tiny"}, headers=WITH_ORIGIN
    )
    second = await setup.client.post(
        "/api/embeddings/models/download", json={"name": "tiny"}, headers=WITH_ORIGIN
    )
    cancelled = await setup.client.delete("/api/embeddings/models/download", headers=WITH_ORIGIN)

    assert first.status_code == 202
    assert second.json()["error"]["code"] == "pull_running"
    assert cancelled.json()["status"] == "cancelled"
    assert not (setup.models / "tiny" / "model.onnx").exists()


async def test_ollama_not_answering_gives_no_model_list(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    mock = OllamaMock()
    mock.transport = httpx2.MockTransport(refuse)  # type: ignore[misc]
    app = create_app(
        settings, engine_registry=registry_with(mock), options=ServerOptions(static_dir=None)
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE_URL
    ) as client:
        body = (await client.get("/api/embeddings")).json()

    assert body["ollama_models"] is None
