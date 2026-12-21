"""The analysis with ``sampling: diverse`` (E17): varied passages, and the fallbacks."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from openbooktranslation.embeddings.fake import FakeEmbedder
from openbooktranslation.pipeline.config import PipelineConfig, save_config
from openbooktranslation.pipeline.stages.analyze import run_analysis
from openbooktranslation.storage.project import Project, ProjectStore
from tests.helpers.engines import JsonEngine

from .conftest import FIXED_NOW, ManagerFactory, configure

SEA = "The captain and the crew sailed the old ship across the cold northern sea for days."
STORM = "The captain and the crew sailed the old ship across the cold northern sea for weeks."
CASTLE = "Lady Morwen waited in the castle tower of Ardel, watching the road from the hills."
LONG = "Words and more words. " * 20
"""A second chapter too long to sample, so that the book does not fit ``max_total_tokens``
(a book that fits is read whole, not sampled)."""
BOOK = f"# One\n\n{SEA}\n\n{STORM}\n\n{CASTLE}\n\n# Two\n\n{LONG}\n"


def answer(system: str, user: str, schema: type[BaseModel]) -> Any:
    return {"terms": [], "style_notes": ""}


@pytest.fixture
async def project(store: ProjectStore, tmp_path: Path) -> Project:
    source = tmp_path / "in" / "book.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(BOOK, encoding="utf-8")
    project = await store.create_project(source, "pt-BR")
    configure(project)
    data = project.load_pipeline().model_dump()
    # The opening (half of 60 tokens) holds the heading and the first paragraph only.
    data["stages"]["analyze"].update(sampling="diverse", sample_tokens=60, max_total_tokens=120)
    save_config(project.paths.pipeline, PipelineConfig.model_validate(data))
    return project


def sampled(engine: JsonEngine) -> list[str]:
    [(_, payload, _)] = engine.json_log
    return [text for chapter in payload["chapters"] for text in chapter["text"]]


async def test_diverse_sampling_reads_the_unlike_passage(project: Project) -> None:
    engine = JsonEngine(answer)

    outcome = await run_analysis(
        project, engine, project.load_pipeline(), clock=lambda: FIXED_NOW, embedder=FakeEmbedder()
    )

    assert sampled(engine) == ["One", SEA, CASTLE, "Two"]
    assert outcome.sampled_blocks == 4


async def test_without_an_embedder_the_openings_are_read(
    project: Project, caplog: pytest.LogCaptureFixture
) -> None:
    engine = JsonEngine(answer)

    with caplog.at_level(logging.INFO):
        await run_analysis(project, engine, project.load_pipeline(), clock=lambda: FIXED_NOW)

    assert sampled(engine) == ["One", SEA, STORM, "Two"]
    assert "diverse sampling needs embeddings" in caplog.text


async def test_an_embedding_failure_falls_back_to_the_openings(
    project: Project, caplog: pytest.LogCaptureFixture
) -> None:
    engine = JsonEngine(answer)

    with caplog.at_level(logging.WARNING):
        await run_analysis(
            project,
            engine,
            project.load_pipeline(),
            clock=lambda: FIXED_NOW,
            embedder=FakeEmbedder(fail=True),
        )

    assert sampled(engine) == ["One", SEA, STORM, "Two"]
    assert "diverse sampling failed" in caplog.text


async def test_the_manager_builds_the_embedder_for_the_analysis(
    project: Project, make_manager: ManagerFactory
) -> None:
    built: list[PipelineConfig] = []

    def factory(config: PipelineConfig) -> FakeEmbedder:
        built.append(config)
        return FakeEmbedder()

    engine = JsonEngine(answer)
    manager = make_manager(engine, embedder_factory=factory)

    await manager.analyze(project)

    assert len(built) == 1
    assert sampled(engine) == ["One", SEA, CASTLE, "Two"]
