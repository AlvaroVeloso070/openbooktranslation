"""An engine per stage (E18-4): analysis, title suggestion and review run on their own
engines; translation and repairs stay on the translation engine."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel

from openbooktranslation.engines.base import Engine
from openbooktranslation.engines.errors import RateLimited
from openbooktranslation.pipeline.config import PipelineConfig, save_config
from openbooktranslation.pipeline.events import EventBus
from openbooktranslation.pipeline.jobs import JobManager
from openbooktranslation.pipeline.stages.analyze import AnalysisResult
from openbooktranslation.pipeline.stages.metadata import BookMetadataResult
from openbooktranslation.pipeline.stages.review import ReviewResult
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import JobStatus, TranslationStatus
from tests.helpers.engines import JsonEngine

from .conftest import FIXED_NOW
from .test_quality_stages import (
    ANALYSIS,
    BETA,
    DELTA,
    GAMMA,
    OMISSION,
    TITLE,
    RetranslatingEngine,
    answer,
    appended,
    glossary_beta,
    is_followup,
    reviewed,
)

REPAIRED = "[xx] Bê parágrafo inteiro."


def set_engines(
    project: Project,
    *,
    analyze: dict[str, Any] | None = None,
    review: dict[str, Any] | None = None,
    llm_scope: str = "all",
) -> PipelineConfig:
    data = project.load_pipeline().model_dump()
    data["stages"]["analyze"].update(enabled=True, engine=analyze)
    data["stages"]["review"].update(enabled=True, llm_pass=True, llm_scope=llm_scope, engine=review)
    config = PipelineConfig.model_validate(data)
    save_config(project.paths.pipeline, config)
    return config


class Engines:
    """One engine per ``(id, model)``, built on demand like the real factory does."""

    def __init__(self, **by_model: Engine) -> None:
        self.by_model = by_model
        self.built: list[tuple[str, str, str]] = []

    def __call__(self, config: PipelineConfig) -> Engine:
        self.built.append((config.engine.id, config.engine.model, config.engine.effort))
        return self.by_model.get(config.engine.model, self.by_model["main"])


def manager_for(engines: Engines) -> JobManager:
    return JobManager(EventBus(), engine_factory=engines, clock=lambda: FIXED_NOW)


def stage_answers(system: str, user: str, schema: type[BaseModel]) -> Any:
    if schema is AnalysisResult:
        return ANALYSIS
    if schema is BookMetadataResult:
        return TITLE
    raise AssertionError(f"unexpected request for {schema.__name__}")


def review_stage_answers(system: str, user: str, schema: type[BaseModel]) -> Any:
    assert schema is ReviewResult, schema
    if is_followup(system):
        return answer()
    blocks = json.loads(user)["blocks"]
    entries = [reviewed(BETA, OMISSION)] if any(b["id"] == BETA for b in blocks) else []
    entries += [appended(b, " (rev)") for b in blocks if b["id"] == GAMMA]
    entries += [
        reviewed(DELTA, alarms=[{"check": "glossary", "reason": "Fine here."}])
        for b in blocks
        if b["id"] == DELTA
    ]
    return answer(*entries)


def reject(system: str, user: str, schema: type[BaseModel]) -> Any:
    raise AssertionError(f"the translation engine got a {schema.__name__} request")


def make_engines() -> tuple[Engines, RetranslatingEngine, JsonEngine, JsonEngine]:
    main = RetranslatingEngine(reject, REPAIRED)
    analysis = JsonEngine(stage_answers)
    review = JsonEngine(review_stage_answers)
    return (
        Engines(main=main, **{"analysis-m": analysis, "review-m": review}),
        main,
        analysis,
        review,
    )


async def test_each_stage_runs_on_its_engine(md_project: Project) -> None:
    glossary_beta(md_project)
    config = set_engines(
        md_project,
        analyze={"id": "fake", "model": "analysis-m"},
        review={"id": "fake", "model": "review-m", "effort": "high"},
    )
    engines, main, analysis, review = make_engines()
    manager = manager_for(engines)

    job = await manager.start(md_project)
    done = await manager.wait(md_project)

    assert done is not None
    assert done.status is JobStatus.COMPLETED
    # The analysis and the title suggestion went to the analysis engine, the review to its own.
    assert [s for _, _, s in analysis.json_log] == [AnalysisResult, BookMetadataResult]
    assert analysis.log == []
    assert {s for _, _, s in review.json_log} == {ReviewResult}
    assert review.log == []
    # The translation engine translated everything and repaired Beta; it saw no JSON request.
    assert main.json_log == []
    assert main.sent_ids().count(BETA) == 1  # translated; the repair is the noted request
    [repair] = main.noted
    assert [b.id for b in repair.blocks] == [BETA]
    # Each engine was built once, with its own model and effort (the stage's, or the
    # translation engine's).
    assert engines.built == [
        ("fake", config.engine.model, config.engine.effort),
        ("fake", "analysis-m", config.engine.effort),
        ("fake", "review-m", "high"),
    ]
    # The review's own corrections and dismissals record the review engine and model; the
    # repair is a translation by the translation engine.
    revisions = await md_project.repo.revisions_for([BETA, GAMMA])
    assert [(r.engine, r.model, r.job_id) for r in revisions[GAMMA]] == [
        ("fake", "review-m", job.id)
    ]
    assert [(r.engine, r.model) for r in revisions[BETA]] == [("fake", "m")]
    [finding] = (await md_project.repo.findings_for([DELTA]))[DELTA]
    assert finding.dismissal is not None
    assert (finding.dismissal.engine, finding.dismissal.model) == ("fake", "review-m")
    block = await md_project.repo.get_block(BETA)
    assert (block.status, block.translation) == (TranslationStatus.DONE, REPAIRED)


async def test_a_stage_engine_equal_to_the_translation_engine_is_one_instance(
    md_project: Project,
) -> None:
    config = md_project.load_pipeline()
    # Same id, no model (the translation model) and no effort: the translation engine.
    set_engines(md_project, analyze={"id": "fake"}, review={"id": "fake"})
    engines, main, analysis, review = make_engines()
    main.respond = lambda s, u, schema: (
        review_stage_answers(s, u, schema)
        if schema is ReviewResult
        else stage_answers(s, u, schema)
    )
    manager = manager_for(engines)

    await manager.start(md_project)
    done = await manager.wait(md_project)

    assert done is not None
    assert engines.built == [("fake", config.engine.model, config.engine.effort)]
    assert analysis.json_log == [] == review.json_log
    assert main.json_log  # the analysis, the title and the review all went to it


async def test_two_stages_with_the_same_engine_share_it(md_project: Project) -> None:
    set_engines(
        md_project,
        analyze={"id": "fake", "model": "analysis-m"},
        review={"id": "fake", "model": "analysis-m"},
        llm_scope="findings",
    )
    engines, _main, analysis, review = make_engines()
    analysis.respond = lambda s, u, schema: (
        stage_answers(s, u, schema) if schema is not ReviewResult else answer()
    )
    manager = manager_for(engines)

    await manager.start(md_project)
    await manager.wait(md_project)

    assert [m for _, m, _ in engines.built] == [
        md_project.load_pipeline().engine.model,
        "analysis-m",
    ]
    assert review.json_log == []


async def test_a_rate_limit_of_the_review_engine_pauses_the_job_and_resume_continues(
    md_project: Project,
) -> None:
    glossary_beta(md_project)
    set_engines(
        md_project,
        analyze={"id": "fake", "model": "analysis-m"},
        review={"id": "fake", "model": "review-m"},
    )
    engines, main, _analysis, review = make_engines()
    limited = [True]

    def respond(system: str, user: str, schema: type[BaseModel]) -> Any:
        if limited:
            limited.pop()
            return RateLimited("review slow down", retry_after=30)
        return review_stage_answers(system, user, schema)

    review.respond = respond
    manager = manager_for(engines)

    with manager.bus.subscribe() as sub:
        await manager.start(md_project)
        paused = await manager.wait(md_project)
        assert paused is not None
        assert (paused.status, paused.reason) == (JobStatus.PAUSED, "rate_limited")
        translated = len(main.log)
        await manager.resume(md_project)
        done = await manager.wait(md_project)
        events = []
        while (event := sub.get_nowait()) is not None:
            events.append(event)

    assert done is not None
    assert done.status is JobStatus.COMPLETED
    [pause] = [e for e in events if e.type == "job.paused"]
    assert pause.data["message"] == "review slow down"
    # Nothing was translated again on resume (only Beta is repaired).
    assert len(main.log) == translated
    assert len(main.noted) == 1
    assert (await md_project.repo.get_block(GAMMA)).translation == "[xx] Gamma paragraph. (rev)"


async def test_a_rate_limit_of_the_analysis_engine_pauses_the_job(md_project: Project) -> None:
    set_engines(md_project, analyze={"id": "fake", "model": "analysis-m"}, llm_scope="findings")
    engines, main, analysis, _review = make_engines()
    analysis.respond = lambda s, u, schema: RateLimited("analysis limit", retry_after=5)
    manager = manager_for(engines)

    await manager.start(md_project)
    paused = await manager.wait(md_project)

    assert paused is not None
    assert (paused.status, paused.reason) == (JobStatus.PAUSED, "rate_limited")
    assert main.log == []


async def test_on_demand_analysis_and_title_use_the_analysis_engine(md_project: Project) -> None:
    set_engines(md_project, analyze={"id": "fake", "model": "analysis-m"})
    engines, main, analysis, review = make_engines()
    manager = manager_for(engines)

    await manager.analyze(md_project)
    run = await manager.start_analysis(md_project)
    await manager.wait_analysis(md_project)
    await manager.suggest_metadata(md_project, replace_edit=True)

    assert run.error is None
    assert [s for _, _, s in analysis.json_log] == [
        AnalysisResult,
        AnalysisResult,
        BookMetadataResult,
    ]
    assert main.json_log == []
    assert review.json_log == []
    assert {model for _, model, _ in engines.built} == {"analysis-m"}
    [record] = [r for r in [await md_project.repo.book_metadata("pt-BR")] if r is not None]
    assert record.model == "analysis-m"
