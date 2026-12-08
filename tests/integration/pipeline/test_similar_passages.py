"""Similar passages in the translate context (E17), with the fake embedder."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from openbooktranslation.embeddings.fake import FakeEmbedder
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.similar import SimilarPassages
from openbooktranslation.storage.project import Project, ProjectStore

from .conftest import ManagerFactory, configure

NORTH = "The old captain sailed the ship across the northern sea."
BREAD = "Bread rose slowly in the warm kitchen every single morning."
SOUTH = "The old captain sailed the ship across the southern sea."
SNOW = "Snow covered the mountain pass all winter long that year."
BOOK = f"# One\n\n{NORTH}\n\n{BREAD}\n\n# Two\n\n{SOUTH}\n\n{SNOW}\n"
HINT = "may come from elsewhere in the book"


@pytest.fixture
async def project(store: ProjectStore, tmp_path: Path) -> Project:
    source = tmp_path / "in" / "book.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(BOOK, encoding="utf-8")
    project = await store.create_project(source, "pt-BR")
    configure(project, chunk_tokens=1000, context={"previous_blocks": 3, "similar_blocks": 1})
    return project


async def run(project: Project, make_manager: ManagerFactory, embedders: list[PipelineConfig]):
    engine = FakeEngine()

    def factory(config: PipelineConfig) -> FakeEmbedder:
        embedders.append(config)
        return FakeEmbedder()

    manager = make_manager(engine, embedder_factory=factory)
    await manager.start(project)
    await manager.wait(project)
    return engine


async def test_a_chunk_gets_the_most_similar_translated_passage(
    project: Project, make_manager: ManagerFactory
) -> None:
    built: list[PipelineConfig] = []
    engine = await run(project, make_manager, built)

    assert built
    first, second = engine.requests
    assert first.context == []  # nothing translated yet
    assert HINT not in first.system
    # Chapter two starts with the passage most like it from chapter one (not the bread);
    # the fake engine echoes the source.
    assert second.context == [(NORTH, NORTH)]
    assert HINT in second.system


async def test_without_similar_blocks_no_embedder_is_built(
    project: Project, make_manager: ManagerFactory
) -> None:
    configure(project, context={"previous_blocks": 3, "similar_blocks": 0})
    built: list[PipelineConfig] = []

    engine = await run(project, make_manager, built)

    assert built == []
    assert engine.requests[1].context == []


async def ready(project: Project) -> SimilarPassages:
    """Chapter one translated; a finder over the project."""
    repo = project.repo
    blocks = await repo.pending_blocks([0])
    texts = {block.id: "[pt] " + block.source for block in blocks}
    job = (await repo.create_job({"test": True})).id
    await repo.mark_in_progress(list(texts), job)
    await repo.save_translations(texts, "fake", "m", job)
    return SimilarPassages(repo, FakeEmbedder(), limit=3)


async def chapter_two(project: Project):
    """The two paragraphs of chapter two (its heading left out)."""
    return [b for b in await project.repo.pending_blocks([1]) if b.kind != "heading"]


async def test_unrelated_passages_are_left_out_and_order_is_kept(project: Project) -> None:
    finder = await ready(project)
    south, snow = await chapter_two(project)

    assert await finder.pairs([south]) == [(NORTH, f"[pt] {NORTH}")]  # bread is too far
    assert await finder.pairs([snow]) == []
    assert await finder.pairs([south], exclude={"0000-00001"}) == []


async def test_headings_are_never_compared(project: Project) -> None:
    finder = await ready(project)
    heading = (await project.repo.blocks(1))[0]  # "Two"
    assert heading.kind == "heading"

    assert await finder.pairs([heading]) == []


async def test_a_failure_turns_the_feature_off(
    project: Project, caplog: pytest.LogCaptureFixture
) -> None:
    await ready(project)
    finder = SimilarPassages(project.repo, FakeEmbedder(fail=True), limit=2)
    south, _ = await chapter_two(project)

    with caplog.at_level(logging.WARNING):
        assert await finder.pairs([south]) == []
    assert finder.disabled
    assert "similar passages are turned off" in caplog.text
    assert await finder.pairs([south]) == []


async def test_no_limit_no_work(project: Project) -> None:
    await ready(project)
    embedder = FakeEmbedder()
    south, _ = await chapter_two(project)

    assert await SimilarPassages(project.repo, embedder, limit=0).pairs([south]) == []
    assert embedder.calls == []
