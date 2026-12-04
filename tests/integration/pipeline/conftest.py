"""Fixtures for pipeline tests: imported projects, a fixed clock and a manager factory."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from openbooktranslation.engines.base import Engine
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.events import Event, EventBus, Subscription
from openbooktranslation.pipeline.jobs import JobManager
from openbooktranslation.storage.project import Project, ProjectStore
from tests.helpers.books import build_epub

FIXED_NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)

# Two documents (split at level-1 headings): "One" + 3 paragraphs, "Two" + 2 paragraphs.
SAMPLE_MD = (
    "# One\n\nAlpha *bold* word.\n\nBeta paragraph.\n\nGamma paragraph.\n\n"
    "# Two\n\nDelta paragraph.\n\nEpsilon paragraph.\n"
)


def configure(project: Project, **translate: object) -> PipelineConfig:
    """Switch the project to the fake engine and apply ``stages.translate`` overrides
    (``concurrency`` goes to the engine section)."""
    config = project.load_pipeline()
    data = config.model_dump()
    data["engine"]["id"] = "fake"
    if "concurrency" in translate:
        data["engine"]["concurrency"] = translate.pop("concurrency")
    data["stages"]["translate"].update(translate)
    updated = PipelineConfig.model_validate(data)
    from openbooktranslation.pipeline.config import save_config

    save_config(project.paths.pipeline, updated)
    return updated


@pytest.fixture
def store(data_dir: Path) -> ProjectStore:
    return ProjectStore(data_dir)


@pytest.fixture
async def epub_project(store: ProjectStore, tmp_path: Path) -> Project:
    """The public-domain-short book (6 documents, 25 blocks) in chunks of about 2 blocks."""
    epub = build_epub("public-domain-short", tmp_path / "in" / "fables.epub")
    project = await store.create_project(epub, "pt-BR")
    configure(project, chunk_tokens=60)
    return project


@pytest.fixture
async def md_project(store: ProjectStore, tmp_path: Path) -> Project:
    """A small Markdown book: document 0 has 4 blocks, document 1 has 3 (one chunk each)."""
    source = tmp_path / "in" / "sample.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(SAMPLE_MD, encoding="utf-8")
    project = await store.create_project(source, "pt-BR")
    configure(project, chunk_tokens=1000)
    return project


ManagerFactory = Callable[..., JobManager]


@pytest.fixture
def make_manager() -> ManagerFactory:
    def factory(engine: Engine, **kwargs: object) -> JobManager:
        return JobManager(
            EventBus(),
            engine_factory=lambda _config: engine,
            clock=lambda: FIXED_NOW,
            **kwargs,  # type: ignore[arg-type]
        )

    return factory


def drain(subscription: Subscription) -> list[Event]:
    events: list[Event] = []
    while (event := subscription.get_nowait()) is not None:
        events.append(event)
    return events


async def wait_for_event(subscription: Subscription, type: str) -> Event:
    """The next event of ``type`` (a 10 s safety net, not a timing assumption)."""

    async def find() -> Event:
        while True:
            event = await subscription.get()
            if event.type == type:
                return event

    return await asyncio.wait_for(find(), 10)
