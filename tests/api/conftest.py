"""Fixtures for API tests: the app with a fake engine, an ASGI client, imported projects.

Every test talks to the app through ``httpx.AsyncClient`` over the ASGI transport (no socket).
The job manager uses a :class:`HookEngine` (``prefix`` mode), and SSE heartbeats are paced by a
:class:`FakeSleep` that the test releases explicitly.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from openbooktranslation.engines.registry import EngineRegistry
from openbooktranslation.pipeline.config import PipelineConfig, save_config
from openbooktranslation.pipeline.events import EventBus
from openbooktranslation.pipeline.jobs import JobManager
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.settings import Settings
from openbooktranslation.storage.project import Project, ProjectStore
from tests.helpers.books import build_epub
from tests.helpers.engines import HookEngine

BASE_URL = "http://127.0.0.1:8000"
ORIGIN = BASE_URL
FIXED_NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)

# Two documents: "One" + 3 paragraphs (one with a placeholder), "Two" + 2 paragraphs.
SAMPLE_MD = (
    "# One\n\nAlpha *bold* word.\n\nBeta paragraph.\n\nGamma paragraph.\n\n"
    "# Two\n\nDelta paragraph.\n\nEpsilon paragraph.\n"
)


class FakeSleep:
    """A sleep that only returns when the test calls :meth:`release` (SSE heartbeats)."""

    def __init__(self) -> None:
        self.delays: list[float] = []
        self._released = 0
        self._changed = asyncio.Condition()

    async def __call__(self, delay: float) -> None:
        async with self._changed:
            self.delays.append(delay)
            ticket = len(self.delays)
            self._changed.notify_all()
            await self._changed.wait_for(lambda: self._released >= ticket)

    async def wait_for_calls(self, count: int) -> None:
        async def wait() -> None:
            async with self._changed:
                await self._changed.wait_for(lambda: len(self.delays) >= count)

        await asyncio.wait_for(wait(), 10)

    async def release(self) -> None:
        async with self._changed:
            self._released += 1
            self._changed.notify_all()


@dataclass
class Api:
    """Everything a test may need: the client, the app's collaborators, helpers."""

    client: httpx.AsyncClient
    app: FastAPI
    settings: Settings
    store: ProjectStore
    manager: JobManager
    bus: EventBus
    engine: HookEngine
    sleep: FakeSleep
    engines_built: list[str] = field(default_factory=list[str])

    async def import_md(self, tmp: Path, text: str = SAMPLE_MD, name: str = "sample.md") -> Project:
        source = tmp / "in" / name
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(text, encoding="utf-8")
        project = await self.store.create_project(source, "pt-BR")
        use_fake_engine(project)
        return project

    async def import_epub(self, tmp: Path) -> Project:
        epub = build_epub("public-domain-short", tmp / "in" / "fables.epub")
        project = await self.store.create_project(epub, "pt-BR")
        use_fake_engine(project, chunk_tokens=60)
        return project


def use_fake_engine(project: Project, **translate: object) -> PipelineConfig:
    data = project.load_pipeline().model_dump()
    data["engine"]["id"] = "fake"
    data["stages"]["translate"].update(translate)
    config = PipelineConfig.model_validate(data)
    save_config(project.paths.pipeline, config)
    return config


AppFactory = Callable[..., FastAPI]


@pytest.fixture
def settings(data_dir: Path) -> Settings:
    return Settings(data_dir=data_dir)


@pytest.fixture
def engine() -> HookEngine:
    return HookEngine()


@pytest.fixture
def fake_sleep() -> FakeSleep:
    return FakeSleep()


@pytest.fixture
async def api(settings: Settings, engine: HookEngine, fake_sleep: FakeSleep) -> AsyncIterator[Api]:
    built: list[str] = []

    def factory(config: PipelineConfig) -> HookEngine:
        built.append(config.engine.id)
        return engine

    bus = EventBus(history_size=64, clock=lambda: FIXED_NOW)
    manager = JobManager(bus, engine_factory=factory, clock=lambda: FIXED_NOW)
    app = create_app(
        settings,
        job_manager=manager,
        engine_registry=EngineRegistry(),
        options=ServerOptions(static_dir=None, retranslate_timeout=10),
        sleep=fake_sleep,
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
        yield Api(
            client=client,
            app=app,
            settings=settings,
            store=ProjectStore(settings.data_dir),
            manager=manager,
            bus=bus,
            engine=engine,
            sleep=fake_sleep,
            engines_built=built,
        )
    await manager.shutdown()


def client_for(app: FastAPI, **kwargs: object) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, **kwargs)  # type: ignore[arg-type]
    return httpx.AsyncClient(transport=transport, base_url=BASE_URL)


async def wait_until_idle(api: Api, project: Project) -> None:
    """Wait for the project's job task (a 10 s safety net, not a timing assumption)."""
    await asyncio.wait_for(api.manager.wait(project), 10)


def parse_sse(text: str) -> list[dict[str, str]]:
    """SSE messages as dicts (``event``, ``id``, ``data``, ``comment``, ``retry``)."""
    messages: list[dict[str, str]] = []
    for raw in text.split("\n\n"):
        if not raw.strip():
            continue
        message: dict[str, str] = {}
        for line in raw.split("\n"):
            if line.startswith(":"):
                message["comment"] = line[1:].strip()
                continue
            name, _, value = line.partition(": ")
            message[name] = message[name] + "\n" + value if name in message else value
        messages.append(message)
    return messages
