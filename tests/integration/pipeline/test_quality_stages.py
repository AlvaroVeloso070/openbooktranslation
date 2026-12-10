"""Quality stages (E07): analysis, QA checks and the LLM review pass, alone and in jobs."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import BaseModel

from openbooktranslation.engines.base import TranslationRequest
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
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.jobs import AnalysisRunning, JobAlreadyRunning
from openbooktranslation.pipeline.stages.analyze import AnalysisResult, run_analysis
from openbooktranslation.pipeline.stages.metadata import BookMetadataResult
from openbooktranslation.pipeline.stages.review import (
    MAX_REASON_CHARS,
    FalseAlarm,
    LLMReviewer,
    ReviewOutcome,
    ReviewPass,
    ReviewResult,
    qa_context,
    run_qa,
)
from openbooktranslation.storage.project import Project, ProjectStore
from openbooktranslation.storage.repository import JobStatus, TranslationStatus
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
    assert all("open each line of dialogue with an em dash" in req.system for req in engine.log)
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


async def test_only_blocks_with_findings_are_sent(md_project: Project) -> None:
    job = await flagged_project(md_project)
    engine = scripted(
        *[
            {"translations": [{"id": BETA, "text": "[pt] Bê parágrafo."}]},
            {"translations": [{"id": DELTA, "text": "[pt] Dé parágrafo."}]},
        ],
    )
    outcome = ReviewOutcome()

    await reviewer(md_project, engine, job).run(None, outcome)

    sent = [[b["id"] for b in json_payload(engine, i)["blocks"]] for i in range(2)]
    assert sent == [[BETA], [DELTA]]  # one chunk per document
    first = json_payload(engine, 0)["blocks"][0]
    assert first["source"] == "Beta paragraph."
    assert first["translation"] == "[pt] Beta paragraph."
    assert first["findings"] == [
        {"check": "glossary", "message": "\u201cBeta\u201d should be translated as \u201cBê\u201d."}
    ]
    assert "- Beta → Bê" in engine.json_calls[0][0]
    assert outcome.revised == [BETA, DELTA]
    assert outcome.sent == 2
    revisions = await md_project.repo.revisions_for([BETA, DELTA])
    assert revisions[BETA][0].old_text == "[pt] Beta paragraph."
    assert revisions[BETA][0].new_text == "[pt] Bê parágrafo."
    assert revisions[BETA][0].job_id == job
    assert (await md_project.repo.get_block(BETA)).translation == "[pt] Bê parágrafo."


async def test_the_review_requires_the_books_dialogue_style(md_project: Project) -> None:
    await flagged_project(md_project)
    set_stages(md_project, analyze={"dialogue": "quotes"})
    engine = JsonEngine(lambda system, user, schema: {"translations": []})

    await reviewer(md_project, engine).run(None, ReviewOutcome())

    assert engine.json_log
    assert all("never open a line of dialogue with a dash" in s for s, _, _ in engine.json_log)


async def test_dismissed_findings_are_not_counted_nor_sent(md_project: Project) -> None:
    job = await flagged_project(md_project)
    assert await md_project.repo.dismiss_finding(DELTA, "glossary")

    summary = await run_qa(md_project.repo, await review_context(md_project))
    engine = scripted({"translations": [{"id": BETA, "text": "[pt] Bê parágrafo."}]})
    outcome = ReviewOutcome()
    await reviewer(md_project, engine, job).run(None, outcome)

    assert (summary.findings, summary.flagged) == (1, 1)  # Delta's is dismissed
    assert [b["id"] for b in json_payload(engine, 0)["blocks"]] == [BETA]
    assert outcome.revised == [BETA]


async def test_dismissed_findings_are_not_shown_to_the_reviewer(md_project: Project) -> None:
    await flagged_project(md_project)
    await md_project.repo.dismiss_finding(DELTA, "glossary")
    set_stages(md_project, review={"llm_scope": "all"})
    engine = scripted(*[{"translations": []}, {"translations": []}])

    await reviewer(md_project, engine).run(None, ReviewOutcome())

    blocks = {b["id"]: b for i in range(2) for b in json_payload(engine, i)["blocks"]}
    assert blocks[DELTA]["findings"] == []
    assert len(blocks[BETA]["findings"]) == 1


async def test_false_alarms_mark_findings_as_fine_with_a_record(md_project: Project) -> None:
    job = await flagged_project(md_project)
    engine = scripted(
        *[
            {
                "translations": [
                    {
                        "id": BETA,
                        "text": "[pt] Beta paragraph.",
                        "false_alarms": [
                            {"check": "glossary", "reason": "  Here it names the room.  "}
                        ],
                    }
                ]
            },
            {
                "translations": [
                    {
                        "id": DELTA,
                        "text": "[pt] Delta paragraph.",
                        # Neither was sent: Delta only has a glossary finding.
                        "false_alarms": [
                            {"check": "length_ratio", "reason": "short is fine"},
                            {"check": "bogus", "reason": "?"},
                        ],
                    },
                    # Not in this chunk: ignored.
                    {"id": BETA, "text": "x", "false_alarms": [{"check": "glossary"}]},
                ]
            },
        ],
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


async def test_a_rewording_that_fixes_no_finding_is_kept_out_and_the_alarm_holds(
    md_project: Project,
) -> None:
    await flagged_project(md_project)
    config = set_stages(md_project, review={"enabled": True, "llm_pass": True})
    alarm = [{"check": "glossary", "reason": "not this sense"}]
    engine = scripted(
        *[
            # Every finding a false alarm, and still without "Bê": the rewording fixes
            # nothing, so it is not applied; the alarm holds for the text as it was.
            {
                "translations": [
                    {"id": BETA, "text": "[pt] Beta, parágrafo.", "false_alarms": alarm}
                ]
            },
            # A false alarm too, but the new text has "Dé": a real fix, applied, and no
            # finding left to mark.
            {"translations": [{"id": DELTA, "text": "[pt] Dé.", "false_alarms": alarm}]},
        ],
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

    assert (outcome.revised, outcome.confirmed) == ([DELTA], [BETA])
    blocks = {b.id: b for b in await md_project.repo.translated_blocks(None, [BETA, DELTA])}
    assert blocks[BETA].translation == "[pt] Beta paragraph."
    assert blocks[DELTA].translation == "[pt] Dé."
    findings = await md_project.repo.findings_for([BETA, DELTA])
    assert list(findings) == [BETA]
    [beta] = findings[BETA]
    assert beta.dismissal is not None
    assert (beta.dismissal.by, beta.dismissal.reason) == ("review", "not this sense")


async def test_without_a_qa_context_a_rewording_with_only_false_alarms_is_kept_out(
    md_project: Project,
) -> None:
    job = await flagged_project(md_project)
    alarm = [{"check": "glossary", "reason": "fine"}]
    engine = scripted(
        *[
            {"translations": [{"id": BETA, "text": "[pt] Bê, de novo.", "false_alarms": alarm}]},
            {"translations": []},
        ],
    )
    outcome = ReviewOutcome()

    await reviewer(md_project, engine, job).run(None, outcome)

    assert (outcome.revised, outcome.confirmed) == ([], [BETA])
    [beta] = await md_project.repo.translated_blocks(None, [BETA])
    assert beta.translation == "[pt] Beta paragraph."


async def test_a_false_alarm_with_broken_placeholders_is_dropped(md_project: Project) -> None:
    glossary_beta(md_project)
    md_project.save_glossary(
        [*md_project.load_glossary(), GlossaryEntry(term="Alpha", translation="Á")]
    )
    job = await translate_all(md_project)
    await run_qa(md_project.repo, await review_context(md_project))
    alarm = [{"check": "glossary", "reason": "fine"}]
    engine = scripted(
        *[
            {"translations": [{"id": ALPHA, "text": "Alfa sem marcas.", "false_alarms": alarm}]},
            {"translations": []},
        ],
    )
    outcome = ReviewOutcome()

    await reviewer(md_project, engine, job).run(None, outcome)

    assert (outcome.discarded, outcome.confirmed) == ([ALPHA], [])
    assert not any(f.dismissed for f in (await md_project.repo.findings_for([ALPHA]))[ALPHA])


async def test_all_done_blocks_are_sent_with_llm_scope_all(md_project: Project) -> None:
    await flagged_project(md_project)
    set_stages(md_project, review={"llm_scope": "all"})
    engine = scripted(*[{"translations": []}, {"translations": []}])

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
    answers = [{"translations": []}, {"translations": []}]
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
    """Answers each review request after a pause, counting the requests in flight."""

    def __init__(self, fail_on: int | None = None) -> None:
        super().__init__(lambda system, user, schema: {"translations": []})
        self.active = 0
        self.most = 0
        self.fail_on = fail_on

    async def complete_json[M: BaseModel](
        self, system: str, user: str, schema: type[M], **kwargs: Any
    ) -> M:
        self.active += 1
        self.most = max(self.most, self.active)
        try:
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
    engine = SlowReviewer()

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


async def test_invalid_corrections_are_discarded(md_project: Project) -> None:
    glossary_beta(md_project)
    md_project.save_glossary(
        [*md_project.load_glossary(), GlossaryEntry(term="Alpha", translation="Á")]
    )
    await translate_all(md_project)
    await run_qa(md_project.repo, await review_context(md_project))
    engine = scripted(
        *[
            {
                "translations": [
                    {"id": ALPHA, "text": "Á sem marcadores."},  # placeholders broken
                    {"id": BETA, "text": "[pt] Beta paragraph."},  # unchanged
                    {"id": "9999-00000", "text": "stray"},  # not in the chunk
                ]
            },
            "not JSON at all",  # invalid output: the chunk is discarded
        ],
    )
    outcome = ReviewOutcome()

    await reviewer(md_project, engine).run(None, outcome)

    assert outcome.revised == []
    assert outcome.discarded == [ALPHA, DELTA]
    assert (await md_project.repo.get_block(ALPHA)).translation == "[pt] Alpha ⟦1⟧bold⟦/1⟧ word."
    assert await md_project.repo.revisions_for([ALPHA, BETA, DELTA]) == {}


async def test_engine_errors_skip_the_chunk(md_project: Project) -> None:
    await flagged_project(md_project)
    engine = scripted(
        *[
            ContentRefused("no", category="x"),
            {"translations": [{"id": DELTA, "text": "[pt] Dé."}]},
        ],
    )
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
        *[
            # Even an answer for the edited block (not sent) is ignored.
            {
                "translations": [
                    {"id": BETA, "text": "Outra."},
                    {"id": ALPHA, "text": "Á ⟦1⟧b⟦/1⟧."},
                ]
            },
            {"translations": []},
        ],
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
    engine = scripted(*[{"translations": []}])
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
    engine = scripted(
        *[
            {"translations": [{"id": BETA, "text": "[pt] Bê."}]},
            {"translations": [{"id": DELTA, "text": '{"text": "Dé"}'}]},  # new artifact
        ],
    )
    stage = ReviewPass(
        repo=md_project.repo,
        engine=engine,
        config=md_project.load_pipeline().model_copy(
            update={
                "stages": md_project.load_pipeline().stages.model_copy(
                    update={
                        "review": md_project.load_pipeline().stages.review.model_copy(
                            update={"enabled": True, "llm_pass": True}
                        )
                    }
                )
            }
        ),
        glossary=md_project.load_glossary(),
        context=await review_context(md_project),
        job_id=None,
        emit=lambda type, data: None,
    )

    outcome = await stage.run()

    assert outcome.qa is not None

    assert outcome.qa.findings == 2
    assert outcome.revised == [BETA, DELTA]
    findings = await md_project.repo.findings_for([BETA, DELTA])
    assert list(findings) == [DELTA]
    assert [f.check for f in findings[DELTA]] == ["artifacts"]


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
        return {"translations": [{"id": b["id"], "text": b["translation"] + "!"} for b in blocks]}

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
        return {"translations": [{"id": b["id"], "text": b["translation"] + "!"} for b in blocks]}

    engine = JsonEngine(answers)
    outcome = await (await review_pass(md_project, engine, llm_scope="all")).run()

    assert outcome.discarded == [GAMMA]
    assert GAMMA not in outcome.revised
    assert {ALPHA, BETA, DELTA} <= set(outcome.revised)
    assert (await md_project.repo.get_block(GAMMA)).translation == "[pt] Gamma paragraph."


def first_keeps_then_judges(system: str, user: str, schema: type[BaseModel]) -> Any:
    """Keeps every translation without a word, then lists the findings on the second look."""
    blocks = json.loads(user)["blocks"]
    return {
        "translations": [
            {
                "id": b["id"],
                "text": b["translation"],
                "false_alarms": [
                    {"check": f["check"], "reason": "fine here"} for f in b["findings"]
                ]
                if is_followup(system)
                else [],
            }
            for b in blocks
        ]
    }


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
        # A cosmetic change: the glossary term is still not applied.
        return {"translations": [{"id": b["id"], "text": b["translation"] + "."} for b in blocks]}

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
        return {"translations": [{"id": b["id"], "text": b["translation"]} for b in blocks]}

    engine = JsonEngine(answers)
    outcome = await (await review_pass(md_project, engine)).run()

    assert sent_ids(engine) == [[BETA], [DELTA], [BETA], [DELTA]]
    assert outcome.unresolved == [BETA, DELTA]


async def test_no_follow_up_for_answered_discarded_or_new_findings(md_project: Project) -> None:
    await flagged_project(md_project)

    def answers(system: str, user: str, schema: type[BaseModel]) -> Any:
        [block] = json.loads(user)["blocks"]
        if block["id"] == BETA:  # fixed, but the fix brings a finding of another check
            return {"translations": [{"id": BETA, "text": '{"text": "Bê"}'}]}
        return InvalidOutput(InvalidOutputReason.BAD_SHAPE, "broken")  # Delta: discarded

    engine = JsonEngine(answers)
    outcome = await (await review_pass(md_project, engine)).run()

    assert sent_ids(engine) == [[BETA], [DELTA]]
    assert (outcome.revised, outcome.discarded) == ([BETA], [DELTA])
    assert (outcome.followup_sent, outcome.unresolved) == (0, [])
    assert [f.check for f in (await md_project.repo.findings_for([BETA]))[BETA]] == ["artifacts"]


async def test_no_follow_up_after_a_stop_request(md_project: Project) -> None:
    await flagged_project(md_project)
    config = set_stages(md_project, review={"enabled": True, "llm_pass": True})
    engine = scripted(*[{"translations": []}])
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


# ---------------------------------------------------------------- jobs


def review_answers(system: str, user: str, schema: type[BaseModel]) -> Any:
    if schema is AnalysisResult:
        return ANALYSIS
    if schema is BookMetadataResult:
        return {}  # no title suggestion
    assert schema is ReviewResult
    blocks = json.loads(user)["blocks"]
    return {"translations": [{"id": b["id"], "text": b["translation"] + " (rev)"} for b in blocks]}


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
    revisions = await md_project.repo.revisions_for([BETA, DELTA])
    assert {r.job_id for rs in revisions.values() for r in rs} == {job.id}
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
        return {
            "translations": [
                {
                    "id": b["id"],
                    "text": b["translation"],
                    "false_alarms": [{"check": f["check"], "reason": "ok"} for f in b["findings"]],
                }
                for b in blocks
            ]
        }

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
    fixed = "Uma Raposa faminta viu uvas no alto do muro do jardim."  # no ⟦1/⟧

    def answer(system: str, user: str, schema: type[BaseModel]) -> Any:
        sent = [block["id"] for block in json.loads(user)["blocks"]]
        return {"translations": [{"id": marked.id, "text": fixed}] if marked.id in sent else []}

    engine = JsonEngine(answer)
    outcome = ReviewOutcome()

    await LLMReviewer(
        repo=project.repo,
        engine=engine,
        config=project.load_pipeline(),
        glossary=project.load_glossary(),
        job_id=job,
        emit=lambda type, data: None,
    ).run(None, outcome)

    assert (outcome.revised, outcome.discarded) == ([marked.id], [])
    [block] = await project.repo.translated_blocks(None, [marked.id])
    assert block.translation is not None
    assert "⟦1/⟧" in block.translation
    assert block.translation.replace("⟦1/⟧", "") == fixed
