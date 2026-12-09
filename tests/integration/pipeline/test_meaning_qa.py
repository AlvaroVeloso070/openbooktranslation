"""The ``meaning`` QA check (E17) inside ``run_qa`` and jobs, with the fake embedder."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from openbooktranslation.embeddings.fake import FakeEmbedder
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.pipeline.config import PipelineConfig, save_config
from openbooktranslation.pipeline.stages.review import qa_context, run_qa
from openbooktranslation.qa import Finding, QAInput
from openbooktranslation.storage.db import text_hash
from openbooktranslation.storage.project import Project, ProjectStore

from .conftest import ManagerFactory, configure

CAPTAIN = "The old captain sailed the ship across the northern sea."
VILLAGE = "He never came back to his village again."
BOOK = (
    "# One\n\n"
    f"{CAPTAIN} {VILLAGE}\n\n"
    "The baker woke before dawn every single day. Bread rose slowly in the warm kitchen.\n\n"
    "Snow covered the mountain pass all winter long. Travellers waited in the valley below.\n"
)
SHIP, BAKER, SNOW = "0000-00001", "0000-00002", "0000-00003"


@pytest.fixture
async def project(store: ProjectStore, tmp_path: Path) -> Project:
    source = tmp_path / "in" / "book.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(BOOK, encoding="utf-8")
    project = await store.create_project(source, "pt-BR")
    configure(project, chunk_tokens=1000)
    return project


def update(project: Project, **sections: dict[str, object]) -> PipelineConfig:
    data = project.load_pipeline().model_dump()
    for path, values in sections.items():
        target = data
        for part in path.split("__"):
            target = target[part]
        target.update(values)
    config = PipelineConfig.model_validate(data)
    save_config(project.paths.pipeline, config)
    return config


async def translate_dropping_a_sentence(project: Project) -> None:
    repo = project.repo
    blocks = await repo.pending_blocks()
    texts = {block.id: "[pt] " + block.source for block in blocks}
    texts[SHIP] = f"[pt] {CAPTAIN}"
    job = (await repo.create_job({"test": True})).id
    await repo.mark_in_progress(list(texts), job)
    await repo.save_translations(texts, "fake", "m", job)


async def context_for(project: Project, embedder: FakeEmbedder | None):
    return qa_context(
        project.load_pipeline(),
        await project.repo.project_info(),
        project.load_glossary(),
        embedder=embedder,
    )


async def test_run_qa_flags_the_omitted_sentence(project: Project) -> None:
    await translate_dropping_a_sentence(project)
    embedder = FakeEmbedder()

    summary = await run_qa(project.repo, await context_for(project, embedder))

    assert (summary.checked, summary.flagged) == (4, 1)
    findings = await project.repo.findings_for([SHIP, BAKER, SNOW])
    [finding] = findings[SHIP]
    assert finding.check == "meaning"
    assert finding.data["kind"] == "omission"
    assert finding.data["sentence"] == VILLAGE
    assert BAKER not in findings
    assert SNOW not in findings
    # The vectors are cached in the project: a second run embeds nothing new.
    stored = await project.repo.embeddings(embedder.model_id, [text_hash(VILLAGE) or ""])
    assert len(stored) == 1
    calls = len(embedder.calls)
    await run_qa(project.repo, await context_for(project, embedder))
    assert len(embedder.calls) == calls


async def test_run_qa_flags_translations_shifted_to_the_next_block(project: Project) -> None:
    repo = project.repo
    blocks = {block.id: block for block in await repo.pending_blocks()}
    texts = {block_id: "[pt] " + block.source for block_id, block in blocks.items()}
    # The model drifted by one: the captain's block got the baker's text, and so on.
    texts[SHIP] = "[pt] " + blocks[BAKER].source
    texts[BAKER] = "[pt] " + blocks[SNOW].source
    job = (await repo.create_job({"test": True})).id
    await repo.mark_in_progress(list(texts), job)
    await repo.save_translations(texts, "fake", "m", job)

    # A meaning finding marked as fine for this text does not hide the misalignment.
    await repo.replace_findings(
        [SHIP], [Finding(block_id=SHIP, check="meaning", severity="warning", message="m")]
    )
    assert await repo.dismiss_finding(SHIP, "meaning")

    summary = await run_qa(repo, await context_for(project, FakeEmbedder()))

    assert summary.flagged == 2
    findings = await repo.findings_for([SHIP, BAKER, SNOW])
    assert list(findings) == [SHIP, BAKER]
    for block_id in (SHIP, BAKER):
        [finding] = findings[block_id]
        assert (finding.check, finding.severity) == ("alignment", "error")
        assert finding.data["direction"] == "next"


async def test_without_an_embedder_nothing_changes(project: Project) -> None:
    await translate_dropping_a_sentence(project)

    summary = await run_qa(project.repo, await context_for(project, None))

    assert summary.findings == 0


async def test_a_disabled_check_does_not_embed(project: Project) -> None:
    update(project, stages__review__meaning={"enabled": False})
    await translate_dropping_a_sentence(project)
    embedder = FakeEmbedder()

    summary = await run_qa(project.repo, await context_for(project, embedder))

    assert summary.findings == 0
    assert embedder.calls == []


async def test_an_embedding_failure_skips_only_this_check(
    project: Project, caplog: pytest.LogCaptureFixture
) -> None:
    project.save_glossary([])
    await translate_dropping_a_sentence(project)
    await project.repo.edit_translation(BAKER, '{"text": "leftover JSON"}')

    with caplog.at_level(logging.WARNING):
        summary = await run_qa(project.repo, await context_for(project, FakeEmbedder(fail=True)))

    findings = await project.repo.findings_for([SHIP, BAKER])
    assert "artifacts" in [f.check for f in findings[BAKER]]
    assert SHIP not in findings
    assert summary.flagged == 1
    assert "the meaning check was skipped" in caplog.text


async def test_a_job_with_embeddings_runs_the_check(
    project: Project, make_manager: ManagerFactory
) -> None:
    update(project, stages__review={"enabled": True})
    engine = FakeEngine()  # "[xx] " + source: every sentence is kept
    built: list[PipelineConfig] = []

    def embedder_factory(config: PipelineConfig) -> FakeEmbedder:
        built.append(config)
        return FakeEmbedder()

    manager = make_manager(engine, embedder_factory=embedder_factory)
    await manager.start(project)
    await manager.wait(project)

    assert built  # the review stage asked for the embedder
    assert (await project.repo.finding_summary()).by_check.get("meaning", 0) == 0

    # Now drop a sentence by hand and check on demand.
    await project.repo.edit_translation(SHIP, f"[xx] {CAPTAIN}")
    await manager.run_qa(project)

    # (The fake engine's English "translations" are also flagged as untranslated.)
    findings = await project.repo.findings_for([SHIP])
    assert [f.check for f in findings[SHIP]] == ["meaning"]


# Every word is spelled differently before and after 1918.
OLD = "Онъ узналъ въ судѣ отъ Ѳедора всѣ подробности."
MODERN = "Он узнал в суде от Федора все подробности."


async def test_old_russian_spelling_is_modernized_before_embedding(
    store: ProjectStore, tmp_path: Path
) -> None:
    from openbooktranslation.embeddings.cache import CachedEmbedder
    from openbooktranslation.qa.meaning import check_meaning

    source = tmp_path / "in" / "old.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(f"# Один\n\n{OLD}\n", encoding="utf-8")
    project = await store.create_project(source, "pt-BR")
    configure(project, chunk_tokens=1000)
    [block] = [b for b in await project.repo.pending_blocks() if b.kind != "heading"]
    job = (await project.repo.create_job({"test": True})).id
    await project.repo.mark_in_progress([block.id], job)
    # A stand-in for a faithful translation: the same words in modern spelling.
    await project.repo.save_translations({block.id: f"[pt] {MODERN}"}, "fake", "m", job)

    summary = await run_qa(project.repo, await context_for(project, FakeEmbedder()))

    assert summary.findings == 0
    # Without the normalization, the old spelling reads as other words: a mismatch.
    item = QAInput(block.id, block.source, f"[pt] {MODERN}")
    unnormalized = CachedEmbedder(FakeEmbedder(), project.repo)
    [finding] = await check_meaning(
        [item], unnormalized, project.load_pipeline().stages.review.meaning
    )
    assert finding.data["kind"] == "mismatch"
