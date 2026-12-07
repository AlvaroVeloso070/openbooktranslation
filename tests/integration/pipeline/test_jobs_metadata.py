"""The title and authors step of a job (E16) and its on-demand version."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pydantic import BaseModel

from openbooktranslation.engines.base import Effort, Engine, TranslationRequest
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineError,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.registry import UnknownEngineError
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.events import EventBus
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.jobs import JobAlreadyRunning, JobManager
from openbooktranslation.pipeline.stages.metadata import BookMetadataResult, MetadataEditedError
from openbooktranslation.storage.lock import ProjectLock
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import JobStatus
from tests.helpers.engines import Hook, JsonEngine

from .conftest import ManagerFactory, drain

SUGGESTION = {"title": "Três Fábulas de Esopo", "authors": ["Esopo"]}


def titles(answer: Any, hook: Hook | None = None) -> JsonEngine:
    """An engine that answers the title request with ``answer`` (prefix translations)."""

    def respond(system: str, user: str, schema: type[BaseModel]) -> Any:
        assert schema is BookMetadataResult
        return answer

    return JsonEngine(respond, hook)


def stage_events(events: list[Any]) -> list[tuple[str, dict[str, Any]]]:
    return [(e.type, dict(e.data)) for e in events if e.type.startswith("stage.")]


async def test_the_first_job_suggests_and_stores_the_title(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    epub_project.save_glossary([GlossaryEntry(term="Aesop", translation="Esopo")])
    engine = titles(SUGGESTION)
    manager = make_manager(engine)

    with manager.bus.subscribe() as sub:
        await manager.start(epub_project)
        record = await manager.wait(epub_project)
        events = drain(sub)

    assert record is not None
    assert record.status is JobStatus.COMPLETED
    assert stage_events(events) == [
        ("stage.started", {"stage": "metadata"}),
        (
            "stage.completed",
            {
                "stage": "metadata",
                "title": "Três Fábulas de Esopo",
                "authors": ["Esopo"],
                "saved": True,
            },
        ),
    ]
    types = [e.type for e in events]
    assert types.index("stage.completed") < types.index("chunk.completed")
    stored = await epub_project.repo.book_metadata("pt-BR")
    assert stored is not None
    assert (stored.title, stored.authors, stored.origin) == (
        "Três Fábulas de Esopo",
        ["Esopo"],
        "engine",
    )
    [(system, user, _)] = engine.json_log
    assert "- Aesop → Esopo" in system  # the glossary reaches the prompt
    assert user["title"] == "Three Fables of Aesop"

    await epub_project.repo.requeue(["0001-00001"])
    with manager.bus.subscribe() as sub:
        await manager.start(epub_project)
        await manager.wait(epub_project)
        again = drain(sub)

    assert len(engine.json_log) == 1  # stored already: not asked again
    assert stage_events(again) == []


async def test_an_edit_is_never_asked_about(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    await md_project.repo.save_book_metadata("pt-BR", "Meu", [], origin="user", mode="insert")
    engine = titles(SUGGESTION)
    manager = make_manager(engine)

    await manager.start(md_project)
    record = await manager.wait(md_project)

    assert record is not None
    assert record.status is JobStatus.COMPLETED
    assert engine.json_log == []
    stored = await md_project.repo.book_metadata("pt-BR")
    assert stored is not None
    assert stored.title == "Meu"


async def test_an_empty_suggestion_is_reported_and_not_stored(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    manager = make_manager(titles({}))

    with manager.bus.subscribe() as sub:
        await manager.start(md_project)
        await manager.wait(md_project)
        events = drain(sub)

    assert stage_events(events)[-1] == (
        "stage.completed",
        {"stage": "metadata", "title": None, "authors": None, "saved": False},
    )
    assert await md_project.repo.book_metadata("pt-BR") is None


@pytest.mark.parametrize(
    "error",
    [
        InvalidOutput(InvalidOutputReason.SCHEMA, "bad"),
        RateLimited("slow down", retry_after=60),
        AuthRequired("sign in", hint="run claude"),
        EngineError("something else"),
    ],
)
async def test_a_failed_suggestion_never_stops_the_job(
    md_project: Project, make_manager: ManagerFactory, error: EngineError
) -> None:
    engine = titles(error)
    manager = make_manager(engine)

    with manager.bus.subscribe() as sub:
        await manager.start(md_project)
        record = await manager.wait(md_project)
        events = drain(sub)

    assert record is not None
    assert record.status is JobStatus.COMPLETED
    assert stage_events(events) == [
        ("stage.started", {"stage": "metadata"}),
        (
            "stage.failed",
            {"stage": "metadata", "error": error.message, "kind": type(error).__name__},
        ),
    ]
    assert (await md_project.repo.progress()).overall.done == 7
    assert await md_project.repo.book_metadata("pt-BR") is None


# ---------------------------------------------------------------- on demand


async def test_suggest_on_demand_stores_and_replaces_a_suggestion(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    await md_project.repo.save_book_metadata("pt-BR", "Velho", [], origin="engine", mode="insert")
    manager = make_manager(titles({"title": "Um e Dois", "authors": []}))

    outcome = await manager.suggest_metadata(md_project)

    assert outcome.record is not None
    assert (outcome.record.title, outcome.record.origin) == ("Um e Dois", "engine")


async def test_suggest_on_demand_keeps_an_edit_unless_told(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    await md_project.repo.save_book_metadata("pt-BR", "Meu", [], origin="user", mode="insert")
    engine = titles({"title": "Um e Dois", "authors": []})
    manager = make_manager(engine)

    with pytest.raises(MetadataEditedError):
        await manager.suggest_metadata(md_project)
    assert engine.json_log == []

    outcome = await manager.suggest_metadata(md_project, replace_edit=True)

    assert outcome.record is not None
    assert (outcome.record.title, outcome.record.origin) == ("Um e Dois", "engine")


async def test_suggest_on_demand_refuses_while_a_job_runs(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    gate = asyncio.Event()

    async def hold(call: int, req: TranslationRequest) -> None:
        await gate.wait()

    manager = make_manager(titles({}, hold))
    await manager.start(md_project)
    try:
        with pytest.raises(JobAlreadyRunning):
            await manager.suggest_metadata(md_project)
    finally:
        gate.set()
        await manager.wait(md_project)


# ---------------------------------------------------------------- at import


async def test_the_import_suggestion_is_stored_and_the_job_does_not_ask_again(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    engine = titles(SUGGESTION)
    manager = make_manager(engine)

    outcome = await manager.suggest_metadata_on_import(md_project)

    assert outcome is not None
    assert outcome.record is not None
    assert (outcome.record.title, outcome.record.authors, outcome.record.origin) == (
        "Três Fábulas de Esopo",
        ["Esopo"],
        "engine",
    )
    with manager.bus.subscribe() as sub:
        await manager.start(md_project)
        record = await manager.wait(md_project)
        events = drain(sub)
    assert record is not None
    assert record.status is JobStatus.COMPLETED
    assert len(engine.json_log) == 1
    assert stage_events(events) == []


async def test_the_import_suggestion_keeps_a_stored_row(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    await md_project.repo.save_book_metadata("pt-BR", "Meu", [], origin="user", mode="insert")
    engine = titles(SUGGESTION)

    outcome = await make_manager(engine).suggest_metadata_on_import(md_project)

    assert outcome is None
    assert engine.json_log == []
    stored = await md_project.repo.book_metadata("pt-BR")
    assert stored is not None
    assert stored.title == "Meu"


@pytest.mark.parametrize(
    "error",
    [
        InvalidOutput(InvalidOutputReason.SCHEMA, "bad"),
        RateLimited("slow down", retry_after=60),
        AuthRequired("sign in", hint="run claude"),
        EngineError("something else"),
    ],
)
async def test_a_failed_import_suggestion_is_only_logged(
    md_project: Project,
    make_manager: ManagerFactory,
    error: EngineError,
    caplog: pytest.LogCaptureFixture,
) -> None:
    outcome = await make_manager(titles(error)).suggest_metadata_on_import(md_project)

    assert outcome is None
    assert await md_project.repo.book_metadata("pt-BR") is None
    assert "title suggestion at import" in caplog.text


async def test_an_unknown_engine_at_import_is_only_logged(md_project: Project) -> None:
    def factory(_config: PipelineConfig) -> Engine:
        raise UnknownEngineError("nope", ["fake"])

    manager = JobManager(EventBus(), engine_factory=factory)

    assert await manager.suggest_metadata_on_import(md_project) is None


class Hanging(JsonEngine):
    """Never answers a JSON request."""

    async def complete_json[M: BaseModel](
        self,
        system: str,
        user: str,
        schema: type[M],
        *,
        model: str | None = None,
        effort: Effort | None = None,
    ) -> M:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")  # pragma: no cover


async def test_a_slow_import_suggestion_gives_up(
    md_project: Project, make_manager: ManagerFactory, caplog: pytest.LogCaptureFixture
) -> None:
    manager = make_manager(Hanging(lambda *_: SUGGESTION))

    outcome = await manager.suggest_metadata_on_import(md_project, timeout=0.01)

    assert outcome is None
    assert await md_project.repo.book_metadata("pt-BR") is None
    assert "took more than" in caplog.text
    with ProjectLock(md_project.paths.lock):
        pass  # released


async def test_the_import_suggestion_skips_a_locked_or_busy_project(
    md_project: Project, make_manager: ManagerFactory, caplog: pytest.LogCaptureFixture
) -> None:
    gate = asyncio.Event()

    async def hold(call: int, req: TranslationRequest) -> None:
        await gate.wait()

    engine = titles(SUGGESTION, hold)
    manager = make_manager(engine)
    with ProjectLock(md_project.paths.lock):
        assert await manager.suggest_metadata_on_import(md_project) is None

    await md_project.repo.save_book_metadata("pt-BR", "Velho", [], origin="engine", mode="insert")
    await manager.start(md_project)
    try:
        assert await manager.suggest_metadata_on_import(md_project) is None
    finally:
        gate.set()
        await manager.wait(md_project)
    assert engine.json_log == []
    assert "in use by another process" in caplog.text
    assert "already has a running job" in caplog.text
