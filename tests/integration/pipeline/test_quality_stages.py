"""Quality stages (E07): analysis, QA checks and the LLM review pass, alone and in jobs."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import BaseModel

from openbooktranslation.engines.base import (
    MAX_NOTE_CHARS,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    ContentRefused,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.fake import FakeEngine, ScriptItem
from openbooktranslation.pipeline.config import PipelineConfig, save_config
from openbooktranslation.pipeline.edits import SpanEdit
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.jobs import AnalysisRunning, JobAlreadyRunning
from openbooktranslation.pipeline.stages.analyze import (
    AnalysisResult,
    run_analysis,
    source_dialogue_style,
)
from openbooktranslation.pipeline.stages.metadata import BookMetadataResult
from openbooktranslation.pipeline.stages.review import (
    MAX_REASON_CHARS,
    FalseAlarm,
    LLMReviewer,
    Repair,
    ReviewOutcome,
    ReviewPass,
    ReviewResult,
    qa_context,
    repair_note,
    run_qa,
)
from openbooktranslation.pipeline.stages.translate import Draft, TranslateStage
from openbooktranslation.storage.project import Project, ProjectStore
from openbooktranslation.storage.repository import BlockRecord, JobStatus, TranslationStatus
from tests.helpers.books import BOOKS, build_epub
from tests.helpers.engines import JsonEngine

from .conftest import FIXED_NOW, ManagerFactory, configure, drain

S = TranslationStatus

# md_project blocks: 0000-00000 "One", 0000-00001 "Alpha ⟦1⟧bold⟦/1⟧ word.",
# 0000-00002 "Beta paragraph.", 0000-00003 "Gamma paragraph.", 0001-00000 "Two",
# 0001-00001 "Delta paragraph.", 0001-00002 "Epsilon paragraph."
ALPHA, BETA, GAMMA, DELTA, EPSILON = (
    "0000-00001",
    "0000-00002",
    "0000-00003",
    "0001-00001",
    "0001-00002",
)


def set_stages(project: Project, **stages: dict[str, Any]) -> PipelineConfig:
    data = project.load_pipeline().model_dump()
    for name, values in stages.items():
        data["stages"][name].update(values)
    config = PipelineConfig.model_validate(data)
    save_config(project.paths.pipeline, config)
    return config


async def translate_all(project: Project, overrides: dict[str, str] | None = None) -> int:
    """Store ``"[pt] " + source`` for every block (or the given texts) as job translations."""
    repo = project.repo
    blocks = await repo.pending_blocks()
    texts = {b.id: "[pt] " + b.source for b in blocks} | (overrides or {})
    job = (await repo.create_job({"test": True})).id
    await repo.mark_in_progress(list(texts), job)
    await repo.save_translations(texts, "fake", "m", job)
    return job


def glossary_beta(project: Project) -> None:
    project.save_glossary(
        [
            GlossaryEntry(term="Beta", translation="Bê"),
            GlossaryEntry(term="Delta", translation="Dé"),
        ]
    )


async def review_context(project: Project):
    config = project.load_pipeline()
    return qa_context(config, await project.repo.project_info(), project.load_glossary())


def json_payload(engine: FakeEngine, index: int = 0) -> Any:
    return json.loads(engine.json_calls[index][1])


ANALYSIS = {
    "terms": [
        {"term": "alpha", "translation": "Álfa", "note": "", "kind": "name"},
        {"term": "Beta", "translation": "Bê", "note": "a person", "kind": "name"},
        {"term": "Gamma", "translation": "Gama", "kind": "place"},
    ],
    "style_notes": "  Dry, formal narrator.  ",
    "dialogue": "dashes",
}
TITLE = {"title": "Um e Dois", "authors": []}
"""The title suggestion (E16) a job asks for after the analysis."""


def analysis_answers(system: str, user: str, schema: type[BaseModel]) -> Any:
    return TITLE if schema is BookMetadataResult else ANALYSIS


# ---------------------------------------------------------------- analyze


async def test_analysis_merges_terms_and_stores_style_notes(md_project: Project) -> None:
    md_project.save_glossary([GlossaryEntry(term="Alpha", translation="Alfa", note="mine")])
    engine = scripted(*[ANALYSIS])

    outcome = await run_analysis(
        md_project, engine, md_project.load_pipeline(), clock=lambda: FIXED_NOW
    )

    glossary = md_project.load_glossary()
    assert [(e.term, e.translation, e.source, e.kind) for e in glossary] == [
        ("Alpha", "Alfa", "user", None),
        ("Beta", "Bê", "analyze", "name"),
        ("Gamma", "Gama", "analyze", "place"),
    ]
    assert glossary[1].note == "a person"
    assert [e.term for e in outcome.added] == ["Beta", "Gamma"]
    assert outcome.proposed == 3
    assert outcome.style_notes == "Dry, formal narrator."
    assert md_project.load_pipeline().stages.analyze.style_notes == "Dry, formal narrator."
    assert (await md_project.repo.project_info()).analyzed_at == FIXED_NOW
    assert outcome.sampled_blocks == 7
    payload = json_payload(engine)
    assert payload["known_terms"] == ["Alpha"]
    assert [c["title"] for c in payload["chapters"]] == ["One", "Two"]
    assert "Alpha bold word." in payload["chapters"][0]["text"]
    system = engine.json_calls[0][0]
    assert "into pt-BR" in system


async def test_a_book_that_fits_is_read_whole_without_its_table_of_contents(
    epub_project: Project,
) -> None:
    engine = scripted(*[ANALYSIS])
    book = await epub_project.repo.book()
    blocks = book.iter_blocks()
    navigation = [b for b in blocks if b.kind == "toc_label"]
    assert navigation  # the fixture has a table of contents

    outcome = await run_analysis(
        epub_project, engine, epub_project.load_pipeline(), clock=lambda: FIXED_NOW
    )

    # Left out: the navigation labels, the nav document's "Contents" title and the title
    # page's link-only "Contents" entry.
    assert outcome.sampled_blocks == len(blocks) - len(navigation) - 2
    sent = [text for chapter in json_payload(engine)["chapters"] for text in chapter["text"]]
    assert len(sent) == outcome.sampled_blocks
    assert "Contents" not in sent
    assert "The Tortoise and the Hare" in " ".join(sent)  # the fables' text is there


async def test_analysis_stores_the_dialogue_style_and_base_form_renderings(
    md_project: Project,
) -> None:
    answer = {
        "terms": [
            {"term": "Gamma", "translation": "O Gama", "kind": "place"},
            {"term": "Beta", "translation": "Padre Beta", "note": "A priest.", "kind": "name"},
        ],
        "style_notes": "",
        "dialogue": "dashes",
    }

    outcome = await run_analysis(md_project, scripted(answer), md_project.load_pipeline())

    glossary = md_project.load_glossary()
    assert [(e.term, e.translation) for e in glossary] == [("Gamma", "Gama"), ("Beta", "Beta")]
    assert glossary[1].note.startswith("A priest. Proposed as \u201cPadre Beta\u201d")
    assert outcome.dialogue == "dashes"
    assert md_project.load_pipeline().stages.analyze.dialogue == "dashes"


@pytest.mark.parametrize(
    ("target", "answer", "expected"),
    [
        ("en-US", "dashes", "quotes"),  # the convention wins over the engine
        ("es", None, "dashes"),  # and fills in when the engine says nothing
        ("fr", "dashes", "dashes"),  # no firm convention: the engine chooses
        ("fr", None, None),
    ],
)
async def test_the_target_languages_dialogue_convention_wins(
    md_project: Project, target: str, answer: str | None, expected: str | None
) -> None:
    config = PipelineConfig.model_validate(
        md_project.load_pipeline().model_dump() | {"target_language": target}
    )
    save_config(md_project.paths.pipeline, config)
    engine = scripted({"terms": [], "style_notes": "", "dialogue": answer})

    outcome = await run_analysis(md_project, engine, config)

    assert outcome.dialogue == expected
    assert md_project.load_pipeline().stages.analyze.dialogue == expected


async def test_an_analysis_without_a_dialogue_style_keeps_the_existing_one(
    md_project: Project,
) -> None:
    # French has no firm convention (pt-BR's dashes would replace the choice).
    config = set_stages(md_project, analyze={"dialogue": "quotes"})
    config = config.model_copy(update={"target_language": "fr"})
    save_config(md_project.paths.pipeline, config)

    outcome = await run_analysis(md_project, scripted({"terms": [], "style_notes": ""}), config)

    assert outcome.dialogue == "quotes"
    assert md_project.load_pipeline().stages.analyze.dialogue == "quotes"


async def test_analysis_computes_and_saves_the_source_dialogue_from_the_whole_book(
    md_project: Project,
) -> None:
    config = md_project.load_pipeline().model_copy(update={"source_language": "ru"})
    save_config(md_project.paths.pipeline, config)

    outcome = await run_analysis(md_project, scripted(ANALYSIS), config)

    assert outcome.source_dialogue == "dashes"  # the convention of Russian: no dialogue to count
    assert md_project.load_pipeline().stages.analyze.source_dialogue == "dashes"


async def test_the_source_dialogue_is_unknown_for_an_unknown_source(md_project: Project) -> None:
    config = md_project.load_pipeline().model_copy(update={"source_language": "auto"})

    outcome = await run_analysis(md_project, scripted(ANALYSIS), config)

    assert outcome.source_dialogue is None
    assert md_project.load_pipeline().stages.analyze.source_dialogue is None


async def test_the_proposals_are_vetted_before_they_are_merged(md_project: Project) -> None:
    answer = {
        "terms": [
            {"term": "Beta", "translation": "Bê", "kind": "name"},
            {"term": "Alpha Beta Gamma Delta", "translation": "Tudo", "kind": "name"},
            {"term": "Gamma", "translation": "Gama", "kind": "term"},  # once in the book
            {"term": "paragraph", "translation": "Parágrafo", "kind": "term"},
        ],
        "style_notes": "",
    }

    outcome = await run_analysis(md_project, scripted(answer), md_project.load_pipeline())

    assert [(e.term, e.translation) for e in md_project.load_glossary()] == [
        ("Beta", "Bê"),
        ("paragraph", "parágrafo"),
    ]
    assert outcome.dropped == 2
    assert outcome.proposed == 4


def test_source_dialogue_style_follows_the_majority_of_the_blocks_that_open_with_speech() -> None:
    dashes = ["— Да.", "— Нет!", "— Идём.", "— Что?", "— Тише."]
    thoughts = ["«Как странно», подумал он.", "Он вышел."]

    assert source_dialogue_style([*dashes, *thoughts], "de") == "dashes"
    assert source_dialogue_style(["“Yes,” he said."] * 5, "ru") == "quotes"


def test_source_dialogue_style_needs_five_blocks_and_80_percent() -> None:
    few = ["— Да.", "— Нет!", "— Идём."]
    mixed = ["— Да."] * 4 + ["«Нет», сказал он."]

    assert source_dialogue_style(few, "en") == "quotes"  # the convention of English
    assert source_dialogue_style(few, "fr") is None  # no convention
    assert source_dialogue_style(few, None) is None
    assert source_dialogue_style(few, "auto") is None
    assert source_dialogue_style(mixed, "en") == "dashes"  # exactly 80%
    assert source_dialogue_style([*mixed, "«Ещё»."], "en") == "quotes"  # 4 of 6


async def test_translate_applies_the_normalizer_before_the_checks(md_project: Project) -> None:
    from openbooktranslation.pipeline.chunker import Chunk
    from openbooktranslation.pipeline.stages.translate import TranslateStage

    config = md_project.load_pipeline()
    blocks = [b for b in await md_project.repo.pending_blocks() if b.source == "Beta paragraph."]
    engine = scripted({blocks[0].id: "Parágrafo *beta*."})
    job = (await md_project.repo.create_job({"test": True})).id
    stage = TranslateStage(
        repo=md_project.repo,
        engine=engine,
        config=config,
        glossary=[],
        job_id=job,
        emit=lambda _type, _data: None,
    )

    outcome = await stage.run_chunk(Chunk(tuple(blocks)))

    assert outcome.done == [blocks[0].id]
    assert (await md_project.repo.get_block(blocks[0].id)).translation == "Parágrafo beta."


async def test_empty_style_notes_keep_the_existing_ones(md_project: Project) -> None:
    set_stages(md_project, analyze={"style_notes": "Mine."})
    engine = scripted(*[{"terms": [], "style_notes": ""}])

    outcome = await run_analysis(md_project, engine, md_project.load_pipeline())

    assert outcome.style_notes == "Mine."
    assert md_project.load_pipeline().stages.analyze.style_notes == "Mine."
    assert md_project.load_glossary() == []


@pytest.mark.parametrize(
    "answer",
    [
        '{"terms": [{"term": "Beta"}], "style_notes": ""}',
        '{"terms": [{"term": "Beta", "translation": "B", "kind": "creature"}], "style_notes": ""}',
        "I could not find any names.",
    ],
)
async def test_schema_invalid_analysis_raises_and_changes_nothing(
    md_project: Project, answer: str
) -> None:
    engine = scripted(*[answer])
    before = md_project.paths.pipeline.read_text(encoding="utf-8")

    with pytest.raises(InvalidOutput):
        await run_analysis(md_project, engine, md_project.load_pipeline())

    assert md_project.load_glossary() == []
    assert md_project.paths.pipeline.read_text(encoding="utf-8") == before
    assert (await md_project.repo.project_info()).analyzed_at is None


async def test_analysis_without_style_notes_keeps_the_terms(md_project: Project) -> None:
    # A model (Claude without structured output, here) left "style_notes" out.
    set_stages(md_project, analyze={"style_notes": "Mine."})
    engine = scripted(*[{"terms": ANALYSIS["terms"]}])

    outcome = await run_analysis(md_project, engine, md_project.load_pipeline())

    assert [e.term for e in outcome.added] == ["alpha", "Beta", "Gamma"]
    assert outcome.style_notes == "Mine."
    assert md_project.load_pipeline().stages.analyze.style_notes == "Mine."


async def test_invalid_terms_are_dropped_and_the_valid_ones_kept(
    md_project: Project, caplog: pytest.LogCaptureFixture
) -> None:
    terms = [
        {"term": "Beta", "translation": "Bê", "kind": "name"},
        {"term": "Gamma", "translation": "Gama", "kind": "creature"},  # unknown kind
        {"term": "", "translation": "x", "kind": "term"},  # empty term
        "Delta",  # not an object
    ]
    engine = scripted(*[{"terms": terms, "style_notes": "Plain."}])

    with caplog.at_level("INFO", logger="openbooktranslation.pipeline.stages.analyze"):
        outcome = await run_analysis(md_project, engine, md_project.load_pipeline())

    assert [e.term for e in md_project.load_glossary()] == ["Beta"]
    assert outcome.proposed == 1
    assert outcome.style_notes == "Plain."
    assert "dropped 3 invalid term(s) of 4" in caplog.text


@pytest.mark.parametrize("answer", ['{"terms": "Beta", "style_notes": ""}', "[]"])
async def test_analysis_with_unusable_terms_still_raises(md_project: Project, answer: str) -> None:
    with pytest.raises(InvalidOutput) as info:
        await run_analysis(md_project, scripted(*[answer]), md_project.load_pipeline())
    assert info.value.reason is InvalidOutputReason.SCHEMA
    assert (await md_project.repo.project_info()).analyzed_at is None


async def chapter_tokens(project: Project) -> list[int]:
    book = await project.repo.book()
    return [sum(block.tokens for block in document.blocks) for document in book.documents]


def batching(batch_tokens: int, *items: object) -> FakeEngine:
    """A scripted fake engine that asks for the analysis in batches of ``batch_tokens``."""

    class BatchingEngine(FakeEngine):
        capabilities = FakeEngine.capabilities.model_copy(
            update={"analysis_batch_tokens": batch_tokens}
        )

    return BatchingEngine("scripted", script=cast("list[ScriptItem]", list(items)))


async def per_chapter(project: Project, *items: object) -> FakeEngine:
    """A batching engine whose budget holds one md_project chapter, not two."""
    return batching(max(await chapter_tokens(project)), *items)


def terms(*names: str) -> list[dict[str, str]]:
    return [{"term": name, "translation": name.upper(), "kind": "name"} for name in names]


async def test_a_batching_engine_analyzes_chapter_by_chapter(md_project: Project) -> None:
    md_project.save_glossary([GlossaryEntry(term="Alpha", translation="Alfa")])
    engine = await per_chapter(
        md_project,
        {"terms": terms("Beta", "Gamma"), "style_notes": ""},
        {"terms": terms("gamma", "Delta"), "style_notes": "Second batch notes."},
    )

    outcome = await run_analysis(
        md_project, engine, md_project.load_pipeline(), clock=lambda: FIXED_NOW
    )

    assert outcome.batches == 2
    assert outcome.proposed == 4
    assert [e.term for e in outcome.added] == ["Beta", "Gamma", "Delta"]
    assert [e.term for e in md_project.load_glossary()] == ["Alpha", "Beta", "Gamma", "Delta"]
    assert outcome.style_notes == "Second batch notes."
    assert (await md_project.repo.project_info()).analyzed_at == FIXED_NOW
    first, second = json_payload(engine, 0), json_payload(engine, 1)
    assert [c["title"] for c in first["chapters"]] == ["One"]
    assert [c["title"] for c in second["chapters"]] == ["Two"]
    assert first["known_terms"] == ["Alpha"]
    assert second["known_terms"] == ["Alpha", "Beta", "Gamma"]
    assert engine.json_calls[0][0] == engine.json_calls[1][0]  # the same system prompt


async def test_style_notes_come_from_the_first_batch_that_has_them(md_project: Project) -> None:
    engine = await per_chapter(
        md_project,
        {"terms": [], "style_notes": "  First.  "},
        {"terms": [], "style_notes": "Second."},
    )

    outcome = await run_analysis(md_project, engine, md_project.load_pipeline())

    assert outcome.style_notes == "First."
    assert md_project.load_pipeline().stages.analyze.style_notes == "First."


async def test_an_invalid_batch_is_skipped_when_another_succeeds(
    md_project: Project, caplog: pytest.LogCaptureFixture
) -> None:
    engine = await per_chapter(
        md_project, "not JSON at all", {"terms": terms("Delta"), "style_notes": "Plain."}
    )

    with caplog.at_level("WARNING", logger="openbooktranslation.pipeline.stages.analyze"):
        outcome = await run_analysis(md_project, engine, md_project.load_pipeline())

    assert [e.term for e in md_project.load_glossary()] == ["Delta"]
    assert outcome.batches == 2
    assert outcome.style_notes == "Plain."
    assert "batch 1/2 skipped" in caplog.text


async def test_every_batch_invalid_raises_and_changes_nothing(md_project: Project) -> None:
    engine = await per_chapter(md_project, "not JSON", "[]")
    before = md_project.paths.pipeline.read_text(encoding="utf-8")

    with pytest.raises(InvalidOutput):
        await run_analysis(md_project, engine, md_project.load_pipeline())

    assert len(engine.json_calls) == 2
    assert md_project.load_glossary() == []
    assert md_project.paths.pipeline.read_text(encoding="utf-8") == before
    assert (await md_project.repo.project_info()).analyzed_at is None


async def test_an_engine_error_in_a_later_batch_saves_nothing(md_project: Project) -> None:
    engine = await per_chapter(
        md_project,
        {"terms": terms("Beta"), "style_notes": "Notes."},
        EngineUnavailable("Ollama stopped"),
    )
    before = md_project.paths.pipeline.read_text(encoding="utf-8")

    with pytest.raises(EngineUnavailable):
        await run_analysis(md_project, engine, md_project.load_pipeline())

    assert md_project.load_glossary() == []
    assert md_project.paths.pipeline.read_text(encoding="utf-8") == before
    assert (await md_project.repo.project_info()).analyzed_at is None


async def test_batch_tokens_in_the_config_overrides_the_engine(md_project: Project) -> None:
    config = set_stages(md_project, analyze={"batch_tokens": 500})
    engine = batching(1, {"terms": terms("Beta"), "style_notes": ""})

    outcome = await run_analysis(md_project, engine, config)

    assert outcome.batches == 1
    assert len(engine.json_calls) == 1
    assert [c["title"] for c in json_payload(engine)["chapters"]] == ["One", "Two"]


async def test_an_engine_without_batching_sends_one_request(md_project: Project) -> None:
    engine = scripted(*[ANALYSIS])

    outcome = await run_analysis(md_project, engine, md_project.load_pipeline())

    assert outcome.batches == 1
    assert len(engine.json_calls) == 1


def test_the_analysis_schema_still_requires_both_fields() -> None:
    assert AnalysisResult.model_json_schema()["required"] == ["terms", "style_notes"]
    assert AnalysisResult.model_validate({}) == AnalysisResult(terms=[], style_notes="")


async def test_manager_runs_the_analysis_on_demand(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    manager = make_manager(scripted(*[ANALYSIS]))

    outcome = await manager.analyze(md_project)

    assert len(outcome.added) == 3
    assert (await md_project.repo.project_info()).analyzed_at == FIXED_NOW


async def test_manager_refuses_to_analyze_while_a_job_runs(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    import asyncio

    gate = asyncio.Event()

    async def hold(call: int, req: TranslationRequest) -> None:
        await gate.wait()

    manager = make_manager(JsonEngine(lambda *a: ANALYSIS, hold))
    await manager.start(md_project)
    try:
        with pytest.raises(JobAlreadyRunning):
            await manager.analyze(md_project)
        with pytest.raises(JobAlreadyRunning):
            await manager.start_analysis(md_project)
        with pytest.raises(JobAlreadyRunning):
            await manager.run_qa(md_project)
    finally:
        gate.set()
        await manager.wait(md_project)
    assert manager.analysis(md_project) is None


async def test_manager_runs_the_analysis_in_the_background(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    import asyncio

    engine = JsonEngine(lambda *a: ANALYSIS)
    gate = engine.hold_json()
    manager = make_manager(engine)

    with manager.bus.subscribe() as sub:
        run = await manager.start_analysis(md_project)
        await asyncio.wait_for(engine.json_waiting.wait(), 10)

        assert (run.status, run.running, run.started_at) == ("running", True, FIXED_NOW)
        assert manager.analysis(md_project) is run
        assert manager.is_analyzing(md_project)
        assert manager.is_busy(md_project)
        assert not manager.is_running(md_project)
        assert manager.any_running()
        # A job, another analysis and the other on-demand stages wait for it.
        for attempt in (
            manager.start(md_project),
            manager.resume(md_project),
            manager.start_analysis(md_project),
            manager.analyze(md_project),
            manager.run_qa(md_project),
            manager.suggest_metadata(md_project),
            manager.retranslate(md_project, ["0000-00001"]),
        ):
            with pytest.raises(AnalysisRunning) as raised:
                await attempt
            assert raised.value.job_id is None

        gate.set()
        assert await manager.wait_analysis(md_project) is run
        events = drain(sub)

    assert (run.status, run.running, run.finished_at) == ("completed", False, FIXED_NOW)
    assert run.outcome is not None
    assert len(run.outcome.added) == 3
    assert not manager.any_running()
    assert (await md_project.repo.project_info()).analyzed_at == FIXED_NOW
    assert [(e.type, e.job_id, e.data) for e in events] == [
        ("stage.started", None, {"stage": "analyze"}),
        ("stage.completed", None, {"stage": "analyze", "added": 3, "proposed": 3}),
    ]
    # The lock is free again.
    await manager.start(md_project)
    await manager.wait(md_project)


async def test_a_background_analysis_records_its_engine_error(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    manager = make_manager(JsonEngine(lambda *a: AuthRequired("signed out", hint="sign in")))

    await manager.start_analysis(md_project)
    run = await manager.wait_analysis(md_project)

    assert run is not None
    assert (run.status, run.error, run.kind, run.hint) == (
        "failed",
        "signed out",
        "AuthRequired",
        "sign in",
    )
    assert run.outcome is None
    assert (await md_project.repo.project_info()).analyzed_at is None


async def test_wait_analysis_without_one(md_project: Project, make_manager: ManagerFactory) -> None:
    manager = make_manager(JsonEngine(lambda *a: ANALYSIS))

    assert await manager.wait_analysis(md_project) is None
    assert not manager.is_analyzing(md_project)


async def test_a_job_analyzes_first_once_and_uses_the_style_notes(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    set_stages(md_project, analyze={"enabled": True})
    engine = JsonEngine(analysis_answers)
    manager = make_manager(engine)

    with manager.bus.subscribe() as sub:
        await manager.start(md_project)
        record = await manager.wait(md_project)
        events = drain(sub)

    assert record is not None

    assert record.status is JobStatus.COMPLETED
    stages = [(e.type, e.data.get("stage")) for e in events if e.type.startswith("stage.")]
    assert stages == [
        ("stage.started", "analyze"),
        ("stage.completed", "analyze"),
        ("stage.started", "metadata"),
        ("stage.completed", "metadata"),
    ]
    completed = next(e for e in events if e.type == "stage.completed")
    assert (completed.data["added"], completed.data["proposed"]) == (3, 3)
    assert [schema for _, _, schema in engine.json_log] == [AnalysisResult, BookMetadataResult]
    # The translate requests carry the new style notes and the analysis' glossary.
    assert all("Dry, formal narrator." in req.system for req in engine.log)
    assert all("opens with an em dash" in req.system for req in engine.log)
    assert any("- Beta → Bê (a person)" in req.system for req in engine.log)

    await md_project.repo.requeue([BETA])
    await manager.start(md_project)
    await manager.wait(md_project)
    assert len(engine.json_log) == 2  # analyzed and titled already: neither runs again


async def test_a_failed_analysis_does_not_stop_the_job(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    set_stages(md_project, analyze={"enabled": True})
    engine = JsonEngine(lambda *a: InvalidOutput(InvalidOutputReason.SCHEMA, "bad"))
    manager = make_manager(engine)

    with manager.bus.subscribe() as sub:
        await manager.start(md_project)
        record = await manager.wait(md_project)
        events = drain(sub)

    assert record is not None

    assert record.status is JobStatus.COMPLETED
    failed = next(e for e in events if e.type == "stage.failed")
    assert failed.data["stage"] == "analyze"
    assert failed.data["kind"] == "InvalidOutput"
    assert (await md_project.repo.progress()).overall.done == 7
    assert (await md_project.repo.project_info()).analyzed_at is None


async def test_a_rate_limited_analysis_pauses_the_job(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    set_stages(md_project, analyze={"enabled": True})
    answers: list[Any] = [RateLimited("slow down", retry_after=30), ANALYSIS]

    def respond(system: str, user: str, schema: type[BaseModel]) -> Any:
        return TITLE if schema is BookMetadataResult else answers.pop(0)

    engine = JsonEngine(respond)
    manager = make_manager(engine)

    await manager.start(md_project)
    paused = await manager.wait(md_project)
    assert paused is not None
    assert paused.status is JobStatus.PAUSED
    assert engine.log == []  # nothing was translated

    await manager.resume(md_project)
    done = await manager.wait(md_project)
    assert done is not None
    assert done.status is JobStatus.COMPLETED
    assert [schema for _, _, schema in engine.json_log] == [
        AnalysisResult,
        AnalysisResult,
        BookMetadataResult,
    ]
    assert md_project.load_pipeline().stages.analyze.style_notes == "Dry, formal narrator."


# ---------------------------------------------------------------- QA


async def test_qa_stores_findings_for_translated_blocks(md_project: Project) -> None:
    glossary_beta(md_project)
    await translate_all(md_project, {GAMMA: '{"text": "Gama"}'})
    await md_project.repo.edit_translation(DELTA, "Delta, sem a regra.")

    summary = await run_qa(md_project.repo, await review_context(md_project))

    assert (summary.checked, summary.findings, summary.flagged) == (7, 3, 3)
    findings = await md_project.repo.findings_for([BETA, GAMMA, DELTA])
    assert [f.check for f in findings[BETA]] == ["glossary"]
    assert [f.check for f in findings[GAMMA]] == ["artifacts"]
    assert [f.check for f in findings[DELTA]] == ["glossary"]  # edited blocks are checked too


async def test_qa_context_falls_back_to_the_book_language(epub_project: Project) -> None:
    context = await review_context(epub_project)

    assert context.source_language == "en"
    assert context.target_language == "pt-BR"


async def test_qa_flags_dialogue_against_the_books_style(
    store: ProjectStore, tmp_path: Path
) -> None:
    source = tmp_path / "in" / "talk.md"
    source.parent.mkdir(parents=True)
    source.write_text(
        "# One\n\n\u201cYes,\u201d she said.\n\n\u201cNo,\u201d he said.\n", encoding="utf-8"
    )
    project = await store.create_project(source, "pt-BR")
    set_stages(project, analyze={"dialogue": "dashes"})
    await translate_all(
        project,
        {
            "0000-00001": "\u2014 Sim \u2014 disse ela.",
            "0000-00002": "\u201cN\u00e3o\u201d, disse ele.",
        },
    )
    context = await review_context(project)

    await run_qa(project.repo, context)

    assert context.dialogue == "dashes"
    findings = await project.repo.findings_for(["0000-00001", "0000-00002"])
    assert "0000-00001" not in findings  # the dash follows the style
    assert [f.check for f in findings["0000-00002"]] == ["dialogue"]


async def test_qa_flags_untranslated_english(epub_project: Project) -> None:
    await translate_all(epub_project)

    await run_qa(epub_project.repo, await review_context(epub_project))

    summary = await epub_project.repo.finding_summary()
    assert summary.by_check.get("untranslated", 0) > 0


# ---------------------------------------------------------------- LLM review pass


def edit(
    quote: str,
    fix: str,
    category: str = "terminology",
    severity: str = "minor",
    reason: str = "Segue o glossário.",
) -> dict[str, str]:
    """One span edit of a review answer (E18-3)."""
    return {
        "quote": quote,
        "fix": fix,
        "category": category,
        "severity": severity,
        "reason": reason,
    }


def reviewed(
    block_id: str, *edits: dict[str, str], alarms: list[dict[str, str]] | None = None
) -> dict[str, Any]:
    """A review answer's entry for one block."""
    return {"id": block_id, "edits": list(edits), "false_alarms": alarms or []}


def answer(*blocks: dict[str, Any]) -> dict[str, Any]:
    return {"blocks": list(blocks)}


def appended(block: dict[str, Any], suffix: str) -> dict[str, Any]:
    """An entry that appends ``suffix`` to a block's translation (quoting all of it)."""
    text = block["translation"]
    return reviewed(block["id"], edit(text, text + suffix, "grammar", reason="Pontuação."))


def scripted(*items: object) -> FakeEngine:
    """A scripted fake engine (the script may hold JSON payloads for ``complete_json``)."""
    return FakeEngine("scripted", script=cast("list[ScriptItem]", list(items)))


def reviewer(
    project: Project,
    engine: FakeEngine,
    job_id: int | None = None,
    emit: Callable[[str, dict[str, Any]], None] = lambda type, data: None,
    **kwargs: Any,
) -> LLMReviewer:
    return LLMReviewer(
        repo=project.repo,
        engine=engine,
        config=project.load_pipeline(),
        glossary=project.load_glossary(),
        job_id=job_id,
        emit=emit,
        **kwargs,
    )


async def flagged_project(project: Project) -> int:
    """Translations for every block; findings on Beta (doc 0) and Delta (doc 1)."""
    glossary_beta(project)
    job = await translate_all(project)
    await run_qa(project.repo, await review_context(project))
    return job


BETA_FIX = edit("Beta paragraph.", "Bê parágrafo.", reason="“Beta” é “Bê” no glossário.")
DELTA_FIX = edit("Delta paragraph.", "Dé parágrafo.")


async def test_only_blocks_with_findings_are_sent(md_project: Project) -> None:
    job = await flagged_project(md_project)
    engine = scripted(answer(reviewed(BETA, BETA_FIX)), answer(reviewed(DELTA, DELTA_FIX)))
    outcome = ReviewOutcome()

    await reviewer(md_project, engine, job).run(None, outcome)

    sent = [[b["id"] for b in json_payload(engine, i)["blocks"]] for i in range(2)]
    assert sent == [[BETA], [DELTA]]  # one chunk per document
    first = json_payload(engine, 0)["blocks"][0]
    assert first["source"] == "Beta paragraph."
    assert first["translation"] == "[pt] Beta paragraph."
    assert first["findings"] == [
        {"check": "glossary", "message": "“Beta” should be translated as “Bê”."}
    ]
    assert "- Beta → Bê" in engine.json_calls[0][0]
    assert outcome.revised == [BETA, DELTA]
    assert (outcome.sent, outcome.edits_applied, outcome.edits_rejected) == (2, 2, {})
    revisions = await md_project.repo.revisions_for([BETA, DELTA])
    revision = revisions[BETA][0]
    assert revision.old_text == "[pt] Beta paragraph."
    assert revision.new_text == "[pt] Bê parágrafo."
    assert revision.job_id == job
    # Each revision records why it was made.
    assert (revision.category, revision.severity) == ("terminology", "minor")
    assert revision.reason == "“Beta” é “Bê” no glossário."
    assert (await md_project.repo.get_block(BETA)).translation == "[pt] Bê parágrafo."


async def test_the_review_requires_the_books_dialogue_style(md_project: Project) -> None:
    await flagged_project(md_project)
    set_stages(md_project, analyze={"dialogue": "quotes"})
    engine = JsonEngine(lambda system, user, schema: answer())

    await reviewer(md_project, engine).run(None, ReviewOutcome())

    assert engine.json_log
    assert all("never open a line of dialogue with a dash" in s for s, _, _ in engine.json_log)


async def test_dismissed_findings_are_not_counted_nor_sent(md_project: Project) -> None:
    job = await flagged_project(md_project)
    assert await md_project.repo.dismiss_finding(DELTA, "glossary")

    summary = await run_qa(md_project.repo, await review_context(md_project))
    engine = scripted(answer(reviewed(BETA, BETA_FIX)))
    outcome = ReviewOutcome()
    await reviewer(md_project, engine, job).run(None, outcome)

    assert (summary.findings, summary.flagged) == (1, 1)  # Delta's is dismissed
    assert [b["id"] for b in json_payload(engine, 0)["blocks"]] == [BETA]
    assert outcome.revised == [BETA]


async def test_dismissed_findings_are_not_shown_to_the_reviewer(md_project: Project) -> None:
    await flagged_project(md_project)
    await md_project.repo.dismiss_finding(DELTA, "glossary")
    set_stages(md_project, review={"llm_scope": "all"})
    engine = scripted(answer(), answer())

    await reviewer(md_project, engine).run(None, ReviewOutcome())

    blocks = {b["id"]: b for i in range(2) for b in json_payload(engine, i)["blocks"]}
    assert blocks[DELTA]["findings"] == []
    assert len(blocks[BETA]["findings"]) == 1


async def test_false_alarms_mark_findings_as_fine_with_a_record(md_project: Project) -> None:
    job = await flagged_project(md_project)
    engine = scripted(
        answer(
            reviewed(BETA, alarms=[{"check": "glossary", "reason": "  Here it names the room.  "}])
        ),
        answer(
            # Neither was sent: Delta only has a glossary finding.
            reviewed(
                DELTA,
                alarms=[
                    {"check": "length_ratio", "reason": "short is fine"},
                    {"check": "bogus", "reason": "?"},
                ],
            ),
            # Not in this chunk: ignored.
            reviewed(BETA, edit("Beta", "x"), alarms=[{"check": "glossary"}]),
        ),
    )
    outcome = ReviewOutcome()

    await reviewer(md_project, engine, job).run(None, outcome)

    assert (outcome.revised, outcome.confirmed) == ([], [BETA])
    findings = await md_project.repo.findings_for([BETA, DELTA])
    [beta] = findings[BETA]
    assert beta.dismissed is True
    assert beta.dismissal is not None
    dismissal = beta.dismissal
    assert (dismissal.by, dismissal.reason) == ("review", "Here it names the room.")
    assert (dismissal.engine, dismissal.model, dismissal.job_id) == (
        engine.id,
        md_project.load_pipeline().engine.model,
        job,
    )
    assert [f.dismissed for f in findings[DELTA]] == [False]
    assert (await md_project.repo.finding_summary()).total == 1
    assert (await md_project.repo.get_block(BETA)).translation == "[pt] Beta paragraph."
    # A resumed job does not send it again; the user can still undo it.
    assert BETA in await md_project.repo.revised_in_job(job)
    assert await md_project.repo.undismiss_finding(BETA, "glossary") is True
    assert (await md_project.repo.finding_summary()).total == 2


def test_a_false_alarm_reason_is_trimmed_and_capped() -> None:
    assert FalseAlarm(check="glossary", reason="  ok\t\r\n").reason == "ok"
    assert FalseAlarm(check="glossary", reason="x" * 900).reason == "x" * MAX_REASON_CHARS
    assert FalseAlarm(check="glossary").reason == ""


async def test_a_rewritten_text_is_not_applied_and_its_false_alarms_hold(
    md_project: Project,
) -> None:
    """An answer in the old shape (a whole rewritten paragraph, no edits) can no longer reword
    a translation: only edits change a text. Its false alarms still count."""
    await flagged_project(md_project)
    config = set_stages(md_project, review={"enabled": True, "llm_pass": True})
    alarm = [{"check": "glossary", "reason": "not this sense"}]
    engine = scripted(
        {"translations": [{"id": BETA, "text": "[pt] Beta, parágrafo.", "false_alarms": alarm}]},
        # Even a rewrite that would fix the finding is not applied.
        {"translations": [{"id": DELTA, "text": "[pt] Dé."}]},
        answer(),  # the follow-up round: Delta's finding is still unanswered
    )
    stage = ReviewPass(
        repo=md_project.repo,
        engine=engine,
        config=config,
        glossary=md_project.load_glossary(),
        context=await review_context(md_project),
        job_id=None,
        emit=lambda type, data: None,
    )

    outcome = await stage.run()

    assert (outcome.revised, outcome.confirmed, outcome.unresolved) == ([], [BETA], [DELTA])
    assert await md_project.repo.revisions_for([BETA, DELTA]) == {}
    blocks = {b.id: b for b in await md_project.repo.translated_blocks(None, [BETA, DELTA])}
    assert blocks[BETA].translation == "[pt] Beta paragraph."
    assert blocks[DELTA].translation == "[pt] Delta paragraph."
    [beta] = (await md_project.repo.findings_for([BETA]))[BETA]
    assert beta.dismissal is not None
    assert (beta.dismissal.by, beta.dismissal.reason) == ("review", "not this sense")


async def test_an_edit_and_a_false_alarm_of_the_same_block(md_project: Project) -> None:
    """A false alarm for a block whose text changed waits for the re-check: here the edit
    fixed the finding, so there is nothing left to mark as fine."""
    await flagged_project(md_project)
    alarm = [{"check": "glossary", "reason": "fine"}]
    engine = scripted(answer(), answer(reviewed(DELTA, DELTA_FIX, alarms=alarm)))

    outcome = await (await review_pass_with(md_project, engine)).run()

    assert (outcome.revised, outcome.confirmed) == ([DELTA], [])
    assert (await md_project.repo.get_block(DELTA)).translation == "[pt] Dé parágrafo."
    assert DELTA not in await md_project.repo.findings_for([DELTA])


async def test_without_a_qa_context_edits_are_still_checked(md_project: Project) -> None:
    """The reviewer builds the QA settings from the project's config when it is given none, so
    the guard against new findings always runs."""
    job = await flagged_project(md_project)
    debris = edit("Beta paragraph.", 'Bê parágrafo. {"text": "Bê"}')
    engine = scripted(answer(reviewed(BETA, debris)), answer())
    outcome = ReviewOutcome()

    await reviewer(md_project, engine, job).run(None, outcome)

    assert (outcome.revised, outcome.edits_rejected) == ([], {"new_finding": 1})
    assert (await md_project.repo.get_block(BETA)).translation == "[pt] Beta paragraph."


async def test_an_edit_that_breaks_placeholders_is_refused_and_the_alarm_holds(
    md_project: Project,
) -> None:
    glossary_beta(md_project)
    md_project.save_glossary(
        [*md_project.load_glossary(), GlossaryEntry(term="Alpha", translation="Á")]
    )
    job = await translate_all(md_project)
    await run_qa(md_project.repo, await review_context(md_project))
    alarm = [{"check": "glossary", "reason": "fine"}]
    broken = edit("Alpha ⟦1⟧bold⟦/1⟧ word.", "Alfa sem marcas.")
    engine = scripted(answer(reviewed(ALPHA, broken, alarms=alarm)), answer())
    outcome = ReviewOutcome()

    await reviewer(md_project, engine, job).run(None, outcome)

    # The edit is refused on its own; the text did not change, so the alarm applies to it.
    assert (outcome.revised, outcome.discarded) == ([], [])
    assert outcome.edits_rejected == {"placeholders": 1}
    assert outcome.confirmed == [ALPHA]
    block = await md_project.repo.get_block(ALPHA)
    assert block.translation == "[pt] Alpha ⟦1⟧bold⟦/1⟧ word."


async def test_all_done_blocks_are_sent_with_llm_scope_all(md_project: Project) -> None:
    await flagged_project(md_project)
    set_stages(md_project, review={"llm_scope": "all"})
    engine = scripted(answer(), answer())

    outcome = ReviewOutcome()
    await reviewer(md_project, engine).run(None, outcome)

    sent = [b["id"] for i in range(2) for b in json_payload(engine, i)["blocks"]]
    assert len(sent) == 7
    assert outcome.revised == []


def reviewing_all(*items: object) -> FakeEngine:
    """A scripted fake engine that, like a local model, reviews every block by default."""

    class LocalEngine(FakeEngine):
        capabilities = FakeEngine.capabilities.model_copy(update={"review_scope": "all"})

    return LocalEngine("scripted", script=cast("list[ScriptItem]", list(items)))


@pytest.mark.parametrize(
    ("scope", "local", "expected"),
    [
        ("auto", False, [BETA, DELTA]),  # the engine's choice: only the flagged blocks
        ("auto", True, None),  # a local model: every block
        ("findings", True, [BETA, DELTA]),  # the user's choice wins
        ("all", False, None),
    ],
)
async def test_the_auto_scope_lets_the_engine_choose(
    md_project: Project, scope: str, local: bool, expected: list[str] | None
) -> None:
    await flagged_project(md_project)
    set_stages(md_project, review={"llm_scope": scope})
    answers = [answer(), answer()]
    engine = reviewing_all(*answers) if local else scripted(*answers)

    outcome = ReviewOutcome()
    await reviewer(md_project, engine).run(None, outcome)

    sent = [
        b["id"] for i in range(len(engine.json_calls)) for b in json_payload(engine, i)["blocks"]
    ]
    everything = [b.id for b in (await md_project.repo.translated_blocks(None))]
    assert sent == (expected if expected is not None else everything)
    assert outcome.sent == len(sent)


class SlowReviewer(JsonEngine):
    """Answers each review request after a pause, counting the requests in flight.

    With ``wait_for``, each request is held until that many are in flight at once (or a
    timeout passes), so the overlap does not depend on the timer resolution of the OS.
    """

    def __init__(self, fail_on: int | None = None, wait_for: int | None = None) -> None:
        super().__init__(lambda system, user, schema: answer())
        self.active = 0
        self.most = 0
        self.fail_on = fail_on
        self.wait_for = wait_for
        self.all_in = asyncio.Event()

    async def complete_json[M: BaseModel](
        self, system: str, user: str, schema: type[M], **kwargs: Any
    ) -> M:
        self.active += 1
        self.most = max(self.most, self.active)
        if self.wait_for is not None and self.active >= self.wait_for:
            self.all_in.set()
        try:
            if self.wait_for is not None:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.all_in.wait(), timeout=5)
            await asyncio.sleep(0.01)
            if self.fail_on is not None and len(self.json_log) + 1 == self.fail_on:
                self.json_log.append((system, json.loads(user), schema))
                raise RateLimited("slow down")
            return await super().complete_json(system, user, schema, **kwargs)
        finally:
            self.active -= 1


async def test_review_chunks_run_up_to_the_engine_concurrency(md_project: Project) -> None:
    await flagged_project(md_project)
    config = configure(md_project, chunk_tokens=4, concurrency=3)  # one block per chunk
    set_stages(md_project, review={"llm_scope": "all"})
    engine = SlowReviewer(wait_for=3)

    outcome = ReviewOutcome()
    await reviewer(md_project, engine).run(None, outcome)

    assert config.engine.concurrency == 3
    assert len(engine.json_log) == 7
    assert engine.most == 3
    assert outcome.sent == 7


async def test_a_pause_during_concurrent_review_stops_the_other_chunks(md_project: Project) -> None:
    await flagged_project(md_project)
    configure(md_project, chunk_tokens=4, concurrency=2)
    set_stages(md_project, review={"llm_scope": "all"})
    engine = SlowReviewer(fail_on=2)

    with pytest.raises(RateLimited):
        await reviewer(md_project, engine).run(None, ReviewOutcome())

    assert len(engine.json_log) <= 3  # the rest of the chunks were never sent
    assert engine.active == 0


async def test_refused_edits_and_invalid_answers_change_nothing(md_project: Project) -> None:
    glossary_beta(md_project)
    md_project.save_glossary(
        [*md_project.load_glossary(), GlossaryEntry(term="Alpha", translation="Á")]
    )
    await translate_all(md_project)
    await run_qa(md_project.repo, await review_context(md_project))
    engine = scripted(
        answer(
            reviewed(ALPHA, edit("Alpha ⟦1⟧bold⟦/1⟧ word.", "Á sem marcadores.")),
            reviewed(
                BETA,
                edit("Beta paragraph.", "Beta paragraph."),  # changes nothing
                edit("Bêta", "Bê"),  # not in the translation
                edit("a", "b"),  # occurs more than once
            ),
            reviewed("9999-00000", edit("stray", "x")),  # not in the chunk
        ),
        "not JSON at all",  # invalid output: the chunk is discarded
    )
    outcome = ReviewOutcome()

    await reviewer(md_project, engine).run(None, outcome)

    assert outcome.revised == []
    assert outcome.discarded == [DELTA]
    assert outcome.edits_applied == 0
    assert outcome.edits_rejected == {
        "placeholders": 1,
        "no_change": 1,
        "not_found": 1,
        "ambiguous": 1,
    }
    assert (await md_project.repo.get_block(ALPHA)).translation == "[pt] Alpha ⟦1⟧bold⟦/1⟧ word."
    assert await md_project.repo.revisions_for([ALPHA, BETA, DELTA]) == {}


async def test_engine_errors_skip_the_chunk(md_project: Project) -> None:
    await flagged_project(md_project)
    engine = scripted(ContentRefused("no", category="x"), answer(reviewed(DELTA, DELTA_FIX)))
    outcome = ReviewOutcome()
    emitted: list[tuple[str, dict[str, Any]]] = []

    await reviewer(md_project, engine, emit=lambda t, d: emitted.append((t, d))).run(None, outcome)

    assert outcome.failed_chunks == 1
    assert outcome.revised == [DELTA]
    # The progress counts the failed chunk too: done, total, blocks of the chunk, corrected.
    progress = [
        (d["done"], d["total"], d["blocks"], d["corrected"])
        for t, d in emitted
        if t == "review.progress"
    ]
    assert progress == [(0, 2, 0, 0), (1, 2, 1, 0), (2, 2, 1, 1)]


async def test_edited_blocks_are_never_sent_or_changed(md_project: Project) -> None:
    await flagged_project(md_project)
    await md_project.repo.edit_translation(BETA, "Minha versão de Beta.")
    await run_qa(md_project.repo, await review_context(md_project))
    assert BETA in await md_project.repo.findings_for([BETA])
    set_stages(md_project, review={"llm_scope": "all"})
    engine = scripted(
        # Even an answer for the edited block (not sent) is ignored.
        answer(
            reviewed(BETA, edit("Minha versão", "Outra")),
            reviewed(ALPHA, edit("Alpha ⟦1⟧bold⟦/1⟧ word.", "Á ⟦1⟧b⟦/1⟧.")),
        ),
        answer(),
    )
    outcome = ReviewOutcome()

    await reviewer(md_project, engine).run(None, outcome)

    sent = [b["id"] for i in range(2) for b in json_payload(engine, i)["blocks"]]
    assert BETA not in sent
    block = await md_project.repo.get_block(BETA)
    assert (block.status, block.translation) == (S.EDITED, "Minha versão de Beta.")
    assert outcome.revised == [ALPHA]


async def test_a_stop_request_ends_the_pass_between_chunks(md_project: Project) -> None:
    await flagged_project(md_project)
    engine = scripted(answer())
    calls = 0

    def stop() -> bool:
        nonlocal calls
        calls += 1
        return calls > 1

    outcome = ReviewOutcome()
    await reviewer(md_project, engine, should_stop=stop).run(None, outcome)

    assert outcome.stopped
    assert len(engine.json_calls) == 1


async def test_review_pass_rechecks_revised_blocks(md_project: Project) -> None:
    await flagged_project(md_project)

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        if is_followup(system):
            return answer()
        [block] = json.loads(user)["blocks"]
        if block["id"] == BETA:
            return answer(reviewed(BETA, BETA_FIX))
        # Delta: a real edit that does not apply the glossary.
        return answer(reviewed(DELTA, edit("paragraph", "parágrafo", "grammar")))

    engine = JsonEngine(answers)
    outcome = await (await review_pass(md_project, engine)).run()

    assert outcome.qa is not None
    assert outcome.qa.findings == 2
    assert outcome.revised == [BETA, DELTA]
    # The revisions dropped both findings; the re-check found Delta's again.
    findings = await md_project.repo.findings_for([BETA, DELTA])
    assert list(findings) == [DELTA]
    assert [f.check for f in findings[DELTA]] == ["glossary"]
    assert outcome.unresolved == [DELTA]


# ---------------------------------------------------------------- split and follow-up round


async def review_pass(
    project: Project, engine: FakeEngine | JsonEngine, **kwargs: Any
) -> ReviewPass:
    config = set_stages(project, review={"enabled": True, "llm_pass": True, **kwargs})
    return ReviewPass(
        repo=project.repo,
        engine=engine,
        config=config,
        glossary=project.load_glossary(),
        context=await review_context(project),
        job_id=None,
        emit=lambda type, data: None,
    )


async def review_pass_with(
    project: Project,
    engine: FakeEngine | JsonEngine,
    repair: Repair | None = None,
    should_stop: Callable[[], bool] = lambda: False,
) -> ReviewPass:
    """A review pass (with the LLM pass on) whose blocks are translated again by ``repair``."""
    config = set_stages(project, review={"enabled": True, "llm_pass": True})
    return ReviewPass(
        repo=project.repo,
        engine=engine,
        config=config,
        glossary=project.load_glossary(),
        context=await review_context(project),
        job_id=None,
        emit=lambda type, data: None,
        should_stop=should_stop,
        repair=repair,
    )


def sent_ids(engine: JsonEngine) -> list[list[str]]:
    return [
        [b["id"] for b in payload["blocks"]]
        for _, payload, schema in engine.json_log
        if schema is ReviewResult
    ]


def is_followup(system: str) -> bool:
    return "second look" in system


async def test_a_chunk_with_invalid_output_is_split_in_halves(md_project: Project) -> None:
    await flagged_project(md_project)

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        blocks = json.loads(user)["blocks"]
        if len(blocks) > 1:
            return InvalidOutput(InvalidOutputReason.TRUNCATED, "the answer hit the length limit")
        return answer(*[appended(b, "!") for b in blocks])

    engine = JsonEngine(answers)
    stage = await review_pass(md_project, engine, llm_scope="all")

    outcome = await stage.run()

    # Each chunk is split until single blocks get through (document 1 has 3 blocks: 1 + 2).
    assert sent_ids(engine) == [
        ["0000-00000", ALPHA, BETA, GAMMA],
        ["0000-00000", ALPHA],
        ["0000-00000"],
        [ALPHA],
        [BETA, GAMMA],
        [BETA],
        [GAMMA],
        ["0001-00000", DELTA, EPSILON],
        ["0001-00000"],
        [DELTA, EPSILON],
        [DELTA],
        [EPSILON],
        # The follow-up round: "!" did not apply the glossary to Beta and Delta.
        [BETA],
        [DELTA],
    ]
    assert outcome.sent == 7  # each block counted once, however often it was split
    assert outcome.followup_sent == 2
    assert outcome.discarded == []
    assert sorted(outcome.revised) == sorted(
        ["0000-00000", ALPHA, BETA, GAMMA, "0001-00000", DELTA, EPSILON]
    )


async def test_only_the_block_that_keeps_failing_is_discarded(md_project: Project) -> None:
    await flagged_project(md_project)

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        blocks = json.loads(user)["blocks"]
        if any(b["id"] == GAMMA for b in blocks):
            return InvalidOutput(InvalidOutputReason.BAD_SHAPE, "broken")
        return answer(*[appended(b, "!") for b in blocks])

    engine = JsonEngine(answers)
    outcome = await (await review_pass(md_project, engine, llm_scope="all")).run()

    assert outcome.discarded == [GAMMA]
    assert GAMMA not in outcome.revised
    assert {ALPHA, BETA, DELTA} <= set(outcome.revised)
    assert (await md_project.repo.get_block(GAMMA)).translation == "[pt] Gamma paragraph."


def first_keeps_then_judges(system: str, user: str, schema: type[BaseModel]) -> Any:
    """Answers nothing for any block, then lists the findings on the second look."""
    blocks = json.loads(user)["blocks"]
    if not is_followup(system):
        return answer()
    return answer(
        *[
            reviewed(b["id"], alarms=[{"check": f["check"], "reason": "fine here"}])
            for b in blocks
            for f in b["findings"]
        ]
    )


async def test_findings_left_unanswered_get_a_follow_up_round(md_project: Project) -> None:
    await flagged_project(md_project)
    engine = JsonEngine(first_keeps_then_judges)

    outcome = await (await review_pass(md_project, engine)).run()

    assert sent_ids(engine) == [[BETA], [DELTA], [BETA], [DELTA]]
    systems = [system for system, _, schema in engine.json_log if schema is ReviewResult]
    assert [is_followup(system) for system in systems] == [False, False, True, True]
    assert (outcome.sent, outcome.followup_sent) == (2, 2)
    assert (outcome.revised, outcome.confirmed, outcome.unresolved) == ([], [BETA, DELTA], [])
    findings = await md_project.repo.findings_for([BETA, DELTA])
    for records in findings.values():
        assert [(f.dismissal.by, f.dismissal.reason) for f in records if f.dismissal] == [
            ("review", "fine here")
        ]


async def test_a_correction_the_check_still_flags_gets_a_follow_up_round(
    md_project: Project,
) -> None:
    await flagged_project(md_project)

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        if is_followup(system):
            return first_keeps_then_judges(system, user, schema)
        blocks = json.loads(user)["blocks"]
        # An edit that does not apply the glossary term.
        return answer(*[appended(b, ".") for b in blocks])

    engine = JsonEngine(answers)
    outcome = await (await review_pass(md_project, engine)).run()

    assert sent_ids(engine) == [[BETA], [DELTA], [BETA], [DELTA]]
    followup = [payload for system, payload, _ in engine.json_log if is_followup(system)]
    assert followup[0]["blocks"][0]["translation"] == "[pt] Beta paragraph.."  # the new text
    assert outcome.revised == [BETA, DELTA]
    assert outcome.confirmed == [BETA, DELTA]
    assert outcome.unresolved == []
    assert (await md_project.repo.finding_summary()).total == 0


async def test_the_follow_up_round_happens_once_and_reports_what_is_left(
    md_project: Project,
) -> None:
    await flagged_project(md_project)

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        blocks = json.loads(user)["blocks"]
        return answer(*[reviewed(b["id"]) for b in blocks])  # entries, but nothing in them

    engine = JsonEngine(answers)
    outcome = await (await review_pass(md_project, engine)).run()

    assert sent_ids(engine) == [[BETA], [DELTA], [BETA], [DELTA]]
    assert outcome.unresolved == [BETA, DELTA]


async def test_no_follow_up_for_answered_or_discarded_blocks(md_project: Project) -> None:
    await flagged_project(md_project)

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        [block] = json.loads(user)["blocks"]
        if block["id"] == BETA:  # fixed: the glossary check no longer fires
            return answer(reviewed(BETA, BETA_FIX))
        return InvalidOutput(InvalidOutputReason.BAD_SHAPE, "broken")  # Delta: discarded

    engine = JsonEngine(answers)
    outcome = await (await review_pass(md_project, engine)).run()

    assert sent_ids(engine) == [[BETA], [DELTA]]
    assert (outcome.revised, outcome.discarded) == ([BETA], [DELTA])
    assert (outcome.followup_sent, outcome.unresolved) == (0, [])
    assert await md_project.repo.findings_for([BETA]) == {}


async def test_no_follow_up_after_a_stop_request(md_project: Project) -> None:
    await flagged_project(md_project)
    config = set_stages(md_project, review={"enabled": True, "llm_pass": True})
    engine = scripted(answer())
    calls = 0

    def stop() -> bool:
        nonlocal calls
        calls += 1
        return calls > 1

    stage = ReviewPass(
        repo=md_project.repo,
        engine=engine,
        config=config,
        glossary=md_project.load_glossary(),
        context=await review_context(md_project),
        job_id=None,
        emit=lambda type, data: None,
        should_stop=stop,
    )

    outcome = await stage.run()

    assert outcome.stopped
    assert len(engine.json_calls) == 1
    assert outcome.followup_sent == 0


# ---------------------------------------------------------------- repair by retranslation


OMISSION = {"quote": "", "category": "omission", "severity": "major", "reason": "Falta o fim."}


def omission_answers(*ids: str) -> Callable[[str, str, type[BaseModel]], Any]:
    """Reports an omission (to translate again) for ``ids`` in the first round, then nothing."""

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        if is_followup(system):
            return answer()
        blocks = json.loads(user)["blocks"]
        return answer(*[reviewed(b["id"], OMISSION) for b in blocks if b["id"] in ids])

    return answers


class StubRepair:
    """A repair callable: answers with ``texts[block id]`` (or raises it), logging the
    requests."""

    def __init__(self, texts: dict[str, str | BaseException | None]) -> None:
        self.texts = texts
        self.calls: list[tuple[str, str, str | None]] = []
        """``(block id, note, translation at the time)``."""
        self.before: Callable[[BlockRecord], Awaitable[None]] | None = None

    async def __call__(self, block: BlockRecord, note: str) -> Draft | None:
        self.calls.append((block.id, note, block.translation))
        if self.before is not None:
            await self.before(block)
        text = self.texts.get(block.id)
        if isinstance(text, BaseException):
            raise text
        return None if text is None else Draft(text, "translator", "t-model")


async def test_an_omission_no_edit_could_fix_is_translated_again(md_project: Project) -> None:
    await flagged_project(md_project)
    repair = StubRepair({BETA: "[pt] Bê parágrafo, inteiro."})
    engine = JsonEngine(omission_answers(BETA))

    outcome = await (await review_pass_with(md_project, engine, repair)).run()

    [(block_id, note, old)] = repair.calls
    assert (block_id, old) == (BETA, "[pt] Beta paragraph.")
    assert "Translate the whole block again" in note
    assert "- omission: Falta o fim." in note
    assert (outcome.repaired, outcome.repair_failed, outcome.revised) == ([BETA], [], [BETA])
    block = await md_project.repo.get_block(BETA)
    assert (block.status, block.translation) == (S.DONE, "[pt] Bê parágrafo, inteiro.")
    [revision] = (await md_project.repo.revisions_for([BETA]))[BETA]
    assert (revision.old_text, revision.new_text) == ("[pt] Beta paragraph.", block.translation)
    assert (revision.engine, revision.model) == ("translator", "t-model")
    assert (revision.category, revision.severity, revision.reason) == (
        "omission",
        "major",
        "Falta o fim.",
    )
    assert outcome.edits_rejected == {}  # a request to translate again is not a refusal
    assert outcome.unresolved == [DELTA]  # its glossary finding was never answered


async def test_an_omission_fixed_by_an_edit_needs_no_repair(md_project: Project) -> None:
    await flagged_project(md_project)
    repair = StubRepair({})
    added = edit("Beta paragraph.", "Bê parágrafo e mais.", "omission")
    engine = scripted(answer(reviewed(BETA, added, OMISSION)), answer())

    outcome = await (await review_pass_with(md_project, engine, repair)).run()

    assert repair.calls == []
    assert (outcome.revised, outcome.repaired) == ([BETA], [])


async def test_a_failed_repair_leaves_the_block_as_it_was(md_project: Project) -> None:
    await flagged_project(md_project)
    repair = StubRepair({BETA: None, DELTA: EngineUnavailable("down")})
    engine = JsonEngine(omission_answers(BETA, DELTA))

    outcome = await (await review_pass_with(md_project, engine, repair)).run()

    assert [call[0] for call in repair.calls] == [BETA, DELTA]
    assert (outcome.repaired, outcome.repair_failed) == ([], [BETA, DELTA])
    assert outcome.unresolved == [BETA, DELTA]
    for block_id, text in ((BETA, "[pt] Beta paragraph."), (DELTA, "[pt] Delta paragraph.")):
        block = await md_project.repo.get_block(block_id)
        assert (block.status, block.translation) == (S.DONE, text)
    assert await md_project.repo.revisions_for([BETA, DELTA]) == {}
    # Its findings are still there.
    assert set(await md_project.repo.findings_for([BETA, DELTA])) == {BETA, DELTA}


async def test_a_repair_that_adds_a_finding_is_not_kept(md_project: Project) -> None:
    await flagged_project(md_project)
    repair = StubRepair({BETA: '[pt] Bê parágrafo. {"text": "x"}', DELTA: "[pt] Delta paragraph."})
    engine = JsonEngine(omission_answers(BETA, DELTA))

    outcome = await (await review_pass_with(md_project, engine, repair)).run()

    # Beta's adds an artifacts finding; Delta's is the same text it had.
    assert (outcome.repaired, outcome.repair_failed) == ([], [BETA, DELTA])
    assert (await md_project.repo.get_block(BETA)).translation == "[pt] Beta paragraph."
    assert await md_project.repo.revisions_for([BETA]) == {}


async def test_a_block_edited_meanwhile_is_never_repaired(md_project: Project) -> None:
    await flagged_project(md_project)
    set_stages(md_project, review={"llm_scope": "all"})
    repair = StubRepair({BETA: "[pt] Bê.", GAMMA: "[pt] Gama."})

    async def user_edits(block: BlockRecord) -> None:
        # While Beta is translated again, the user edits Beta and Gamma.
        await md_project.repo.edit_translation(BETA, "Minha Beta.")
        await md_project.repo.edit_translation(GAMMA, "Minha Gama.")

    repair.before = user_edits
    engine = JsonEngine(omission_answers(BETA, GAMMA))
    outcome = await (await review_pass_with(md_project, engine, repair)).run()

    assert [call[0] for call in repair.calls] == [BETA]  # Gamma, edited, is not even sent
    assert outcome.repaired == []
    assert outcome.repair_failed == [BETA]
    for block_id, text in ((BETA, "Minha Beta."), (GAMMA, "Minha Gama.")):
        block = await md_project.repo.get_block(block_id)
        assert (block.status, block.translation) == (S.EDITED, text)


async def test_a_rate_limit_during_a_repair_propagates_and_leaves_the_block(
    md_project: Project,
) -> None:
    await flagged_project(md_project)
    repair = StubRepair({BETA: RateLimited("later", retry_after=5)})
    engine = JsonEngine(omission_answers(BETA))
    stage = await review_pass_with(md_project, engine, repair)

    with pytest.raises(RateLimited):
        await stage.run()

    block = await md_project.repo.get_block(BETA)
    assert (block.status, block.translation) == (S.DONE, "[pt] Beta paragraph.")
    assert await md_project.repo.revisions_for([BETA]) == {}


async def test_without_a_repair_the_block_is_reported_unresolved(md_project: Project) -> None:
    await flagged_project(md_project)
    engine = JsonEngine(omission_answers(BETA))

    outcome = await (await review_pass_with(md_project, engine)).run()

    assert (outcome.repaired, outcome.repair_failed) == ([], [])
    assert BETA in outcome.unresolved
    assert (await md_project.repo.get_block(BETA)).translation == "[pt] Beta paragraph."


async def test_no_repair_after_a_stop_request(md_project: Project) -> None:
    await flagged_project(md_project)
    repair = StubRepair({BETA: "[pt] Bê."})
    stop = False

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        nonlocal stop
        stop = True  # the user pauses while the review answers
        return omission_answers(BETA)(system, user, schema)

    stage = await review_pass_with(md_project, JsonEngine(answers), repair, lambda: stop)

    outcome = await stage.run()

    assert outcome.stopped
    assert repair.calls == []


def drafting(project: Project, engine: FakeEngine, job: int) -> TranslateStage:
    return TranslateStage(
        repo=project.repo,
        engine=engine,
        config=project.load_pipeline(),
        glossary=project.load_glossary(),
        job_id=job,
        emit=lambda type, data: None,
        notes={BETA: "Falta o fim."},
    )


async def test_a_draft_translates_one_block_again_without_saving_it(md_project: Project) -> None:
    job = await translate_all(md_project)
    engine = scripted(
        InvalidOutput(InvalidOutputReason.BAD_SHAPE, "not JSON"),
        {BETA: "[pt] Bê de novo."},
    )
    block = await md_project.repo.get_block(BETA)

    draft = await drafting(md_project, engine, job).draft(block)

    assert draft == Draft("[pt] Bê de novo.", "fake", md_project.load_pipeline().engine.model)
    first, second = engine.requests
    assert [b.id for b in first.blocks] == [BETA]
    assert first.blocks[0].note == "Falta o fim."
    assert second.feedback is not None  # the retry says what was wrong
    after = await md_project.repo.get_block(BETA)
    assert (after.status, after.translation, after.attempts) == (
        S.DONE,
        "[pt] Beta paragraph.",
        block.attempts,
    )
    assert (await md_project.repo.usage_summary(job)).calls == 1


async def test_a_draft_gives_up_without_raising(md_project: Project) -> None:
    job = await translate_all(md_project)
    retries = md_project.load_pipeline().stages.translate.max_retries
    block = await md_project.repo.get_block(BETA)
    invalid = [InvalidOutput(InvalidOutputReason.BAD_SHAPE, "x") for _ in range(1 + retries)]

    assert await drafting(md_project, scripted(*invalid), job).draft(block) is None
    unavailable = scripted(EngineUnavailable("down"))
    assert await drafting(md_project, unavailable, job).draft(block) is None
    with pytest.raises(AuthRequired):
        await drafting(md_project, scripted(AuthRequired("sign in")), job).draft(block)
    assert (await md_project.repo.get_block(BETA)).status is S.DONE


def test_the_repair_note_is_capped() -> None:
    long = SpanEdit(quote="", category="untranslated", reason="x" * 500)
    many = [long.model_copy(update={"reason": f"{i}" + "x" * 499}) for i in range(10)]

    assert len(repair_note(many)) == MAX_NOTE_CHARS
    assert "- untranslated: part of the translation is still in the original language" in (
        repair_note([SpanEdit(quote="", category="untranslated")])
    )


# ---------------------------------------------------------------- jobs


def review_answers(system: str, user: str, schema: type[BaseModel]) -> Any:
    if schema is AnalysisResult:
        return ANALYSIS
    if schema is BookMetadataResult:
        return {}  # no title suggestion
    assert schema is ReviewResult
    blocks = json.loads(user)["blocks"]
    return answer(*[appended(b, " (rev)") for b in blocks])


async def test_a_job_runs_qa_and_the_llm_pass_after_translating(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    glossary_beta(md_project)
    set_stages(md_project, review={"enabled": True, "llm_pass": True})
    engine = JsonEngine(review_answers)
    manager = make_manager(engine)

    with manager.bus.subscribe() as sub:
        job = await manager.start(md_project)
        record = await manager.wait(md_project)
        events = drain(sub)

    assert record is not None

    assert record.status is JobStatus.COMPLETED
    types = [e.type for e in events]
    stages = [(e.type, e.data["stage"]) for e in events if e.type.startswith("stage.")]
    assert stages == [
        ("stage.started", "metadata"),
        ("stage.completed", "metadata"),
        ("stage.started", "review"),
        ("stage.completed", "review"),
    ]
    review_start = next(
        i for i, e in enumerate(events) if e.type == "stage.started" and e.data["stage"] == "review"
    )
    assert review_start > types.index("job.progress")
    assert types[-1] == "job.completed"
    # " (rev)" does not apply the glossary: the follow-up round sends both blocks again.
    revised = [e for e in events if e.type == "chunk.revised"]
    assert sorted(i for e in revised for i in e.data["block_ids"]) == [BETA, BETA, DELTA, DELTA]
    progress = [i for i, e in enumerate(events) if e.type == "review.progress"]
    assert review_start < progress[0] < progress[-1] < types.index("stage.completed", review_start)
    counts = [(events[i].data["done"], events[i].data["total"]) for i in progress]
    assert counts == [(0, 2), (1, 2), (2, 2), (2, 4), (3, 4), (4, 4)]  # the total grows
    assert events[progress[-1]].data["corrected"] == 2  # blocks, not corrections
    completed = next(
        e for e in events if e.type == "stage.completed" and e.data["stage"] == "review"
    )
    assert completed.data["llm_pass"] is True
    assert (completed.data["checked"], completed.data["revised"]) == (7, 2)
    assert completed.data["confirmed"] == 0
    assert completed.data["findings"] == 2  # the revisions did not fix the glossary terms
    assert (completed.data["followup"], completed.data["unresolved"]) == (2, 2)
    # E18-3: what the edits did, and the repairs (none here).
    assert (completed.data["edits_applied"], completed.data["edits_rejected"]) == (4, {})
    assert (completed.data["repaired"], completed.data["repair_failed"]) == (0, 0)
    revisions = await md_project.repo.revisions_for([BETA, DELTA])
    assert {r.job_id for rs in revisions.values() for r in rs} == {job.id}
    assert {r.category for rs in revisions.values() for r in rs} == {"grammar"}
    assert (await md_project.repo.get_block(BETA)).translation == "[xx] Beta paragraph. (rev) (rev)"
    prompts = [system for system, _, schema in engine.json_log if schema is ReviewResult]
    assert ["second look" in system for system in prompts] == [False, False, True, True]


async def test_a_job_reports_the_findings_the_review_marked_as_fine(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    glossary_beta(md_project)
    set_stages(md_project, review={"enabled": True, "llm_pass": True})

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        if schema is not ReviewResult:
            return review_answers(system, user, schema)
        blocks = json.loads(user)["blocks"]
        return answer(
            *[
                reviewed(b["id"], alarms=[{"check": f["check"], "reason": "ok"}])
                for b in blocks
                for f in b["findings"]
            ]
        )

    manager = make_manager(JsonEngine(answers))
    with manager.bus.subscribe() as sub:
        await manager.start(md_project)
        await manager.wait(md_project)
        events = drain(sub)

    completed = next(
        e for e in events if e.type == "stage.completed" and e.data["stage"] == "review"
    )
    assert (completed.data["revised"], completed.data["confirmed"]) == (0, 2)
    assert completed.data["findings"] == 0
    assert not [e for e in events if e.type == "chunk.revised"]


async def test_review_without_the_llm_pass_only_checks(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    glossary_beta(md_project)
    set_stages(md_project, review={"enabled": True})
    engine = JsonEngine(review_answers)
    manager = make_manager(engine)

    await manager.start(md_project)
    await manager.wait(md_project)

    # Only the title suggestion asks for JSON: no review requests.
    assert [schema for _, _, schema in engine.json_log] == [BookMetadataResult]
    assert (await md_project.repo.finding_summary()).by_check == {"glossary": 2}


async def test_review_is_skipped_when_disabled(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    glossary_beta(md_project)
    manager = make_manager(JsonEngine(review_answers))

    await manager.start(md_project)
    await manager.wait(md_project)

    assert (await md_project.repo.finding_summary()).total == 0


async def test_a_rate_limit_in_the_review_pauses_and_resume_skips_revised_blocks(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    glossary_beta(md_project)
    set_stages(md_project, review={"enabled": True, "llm_pass": True})
    calls = 0

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        nonlocal calls
        calls += 1
        if calls == 3:  # 1: the title suggestion, 2: Beta's review, 3: Delta's review
            return RateLimited("limit", retry_after=10)
        return review_answers(system, user, schema)

    engine = JsonEngine(answers)
    manager = make_manager(engine)

    with manager.bus.subscribe() as sub:
        await manager.start(md_project)
        paused = await manager.wait(md_project)
        assert paused is not None
        assert paused.status is JobStatus.PAUSED
        assert paused.reason == "rate_limited"
        assert list(await md_project.repo.revisions_for([BETA, DELTA])) == [BETA]

        await manager.resume(md_project)
        done = await manager.wait(md_project)
        events = drain(sub)

    # The resumed pass counts only what is left: Delta, then Delta's follow-up (" (rev)" did
    # not apply the glossary). The paused pass had no follow-up round.
    progress = [(e.data["done"], e.data["total"]) for e in events if e.type == "review.progress"]
    assert progress == [(0, 2), (1, 2), (0, 1), (1, 1), (1, 2), (2, 2)]

    assert done is not None

    assert done.status is JobStatus.COMPLETED
    # No title was suggested, so the resumed job asks again.
    assert [schema for _, _, schema in engine.json_log] == [
        BookMetadataResult,
        ReviewResult,
        ReviewResult,
        BookMetadataResult,
        ReviewResult,
        ReviewResult,
    ]
    sent = [
        [b["id"] for b in payload["blocks"]]
        for _, payload, schema in engine.json_log
        if schema is ReviewResult
    ]
    assert sent == [[BETA], [DELTA], [DELTA], [DELTA]]  # Beta was not sent again


class RetranslatingEngine(JsonEngine):
    """A :class:`JsonEngine` whose translations of a block sent with a reviewer note come
    out as ``repaired`` (or raise it), so a repair differs from the first translation."""

    def __init__(self, respond: Any, repaired: str | BaseException) -> None:
        super().__init__(respond)
        self.repaired = repaired
        self.noted: list[TranslationRequest] = []

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        if not any(block.note for block in req.blocks):
            return await super().translate(req)
        self.noted.append(req)
        if isinstance(self.repaired, BaseException):
            raise self.repaired
        return TranslationResult(
            translations={block.id: self.repaired for block in req.blocks},
            usage=Usage(input_tokens=10, output_tokens=5),
            model="m",
        )


def job_omissions(system: str, user: str, schema: type[BaseModel]) -> Any:
    if schema is not ReviewResult:
        return review_answers(system, user, schema)
    if is_followup(system):
        return answer()
    blocks = json.loads(user)["blocks"]
    return answer(*[reviewed(BETA, OMISSION) for b in blocks if b["id"] == BETA])


async def test_a_job_repairs_an_omission_through_the_translate_stage(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    glossary_beta(md_project)
    set_stages(md_project, review={"enabled": True, "llm_pass": True})
    engine = RetranslatingEngine(job_omissions, "[xx] Bê parágrafo inteiro.")
    manager = make_manager(engine)

    with manager.bus.subscribe() as sub:
        job = await manager.start(md_project)
        await manager.wait(md_project)
        events = drain(sub)

    # The block went alone through the translate request, with the reviewer's reason.
    [request] = engine.noted
    assert [block.id for block in request.blocks] == [BETA]
    assert request.blocks[0].note is not None
    assert "Falta o fim." in request.blocks[0].note
    block = await md_project.repo.get_block(BETA)
    assert (block.status, block.translation) == (S.DONE, "[xx] Bê parágrafo inteiro.")
    [revision] = (await md_project.repo.revisions_for([BETA]))[BETA]
    assert (revision.old_text, revision.job_id, revision.category) == (
        "[xx] Beta paragraph.",
        job.id,
        "omission",
    )
    completed = next(
        e for e in events if e.type == "stage.completed" and e.data["stage"] == "review"
    )
    assert (completed.data["repaired"], completed.data["repair_failed"]) == (1, 0)
    assert completed.data["revised"] == 1
    usage = await md_project.repo.usage_summary(job.id)
    assert usage.calls == 3  # two chunks translated, then Beta again


async def test_a_rate_limit_in_a_repair_pauses_the_job_and_leaves_the_block(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    glossary_beta(md_project)
    set_stages(md_project, review={"enabled": True, "llm_pass": True})
    engine = RetranslatingEngine(job_omissions, RateLimited("limit", retry_after=10))
    manager = make_manager(engine)

    await manager.start(md_project)
    paused = await manager.wait(md_project)

    assert paused is not None
    assert (paused.status, paused.reason) == (JobStatus.PAUSED, "rate_limited")
    block = await md_project.repo.get_block(BETA)
    assert (block.status, block.translation) == (S.DONE, "[xx] Beta paragraph.")
    assert await md_project.repo.revisions_for([BETA]) == {}

    # On resume, Beta (not revised) is reviewed again, and this time repaired.
    engine.repaired = "[xx] Bê parágrafo inteiro."
    await manager.resume(md_project)
    done = await manager.wait(md_project)

    assert done is not None
    assert done.status is JobStatus.COMPLETED
    assert (await md_project.repo.get_block(BETA)).translation == "[xx] Bê parágrafo inteiro."


async def test_manager_runs_qa_on_demand(md_project: Project, make_manager: ManagerFactory) -> None:
    glossary_beta(md_project)
    await translate_all(md_project)
    manager = make_manager(FakeEngine())

    summary = await manager.run_qa(md_project)

    assert (summary.checked, summary.findings) == (7, 2)


async def test_a_correction_that_drops_a_page_marker_gets_it_back(
    store: ProjectStore, tmp_path: Path
) -> None:
    fable = (BOOKS / "public-domain-short" / "OEBPS" / "fable1.xhtml").read_text(encoding="utf-8")
    fable = fable.replace("high above the garden", 'high above <a id="Page_13"/>the garden')
    epub = build_epub(
        "public-domain-short", tmp_path / "in" / "pages.epub", {"OEBPS/fable1.xhtml": fable}
    )
    project = await store.create_project(epub, "pt-BR")
    project.save_glossary([GlossaryEntry(term="garden", translation="jardim")])
    job = await translate_all(project)  # "[pt] " + source: keeps the marker, lacks "jardim"
    await run_qa(project.repo, await review_context(project))
    [marked] = [b for b in (await project.repo.book()).iter_blocks() if "high above" in b.source]
    current = "[pt] " + marked.source
    fixed = (  # no ⟦1/⟧
        "Uma Raposa faminta viu belos cachos de uvas pendurados numa videira, bem no alto do"
        " muro do jardim. Ela pulou e pulou, mas não conseguiu alcançá-los."
    )

    def answer_for(system: str, user: str, schema: type[BaseModel]) -> Any:
        sent = [block["id"] for block in json.loads(user)["blocks"]]
        if marked.id not in sent:
            return answer()
        return answer(reviewed(marked.id, edit(current, fixed, "mistranslation")))

    engine = JsonEngine(answer_for)
    outcome = ReviewOutcome()

    await LLMReviewer(
        repo=project.repo,
        engine=engine,
        config=project.load_pipeline(),
        glossary=project.load_glossary(),
        job_id=job,
        emit=lambda type, data: None,
    ).run(None, outcome)

    assert (outcome.revised, outcome.discarded, outcome.edits_rejected) == ([marked.id], [], {})
    [block] = await project.repo.translated_blocks(None, [marked.id])
    assert block.translation is not None
    assert "⟦1/⟧" in block.translation
    assert block.translation.replace("⟦1/⟧", "") == fixed
