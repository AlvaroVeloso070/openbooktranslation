"""The whole-book analysis (E18-2): ``coverage: full``, batches run in parallel, a stable merge."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from openbooktranslation.engines.base import Effort
from openbooktranslation.engines.errors import RateLimited
from openbooktranslation.pipeline.config import PipelineConfig, save_config
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.stages import analyze
from openbooktranslation.pipeline.stages.analyze import run_analysis
from openbooktranslation.storage.project import Project, ProjectStore
from tests.helpers.engines import JsonEngine

from .conftest import FIXED_NOW, configure

FILLER = "The wind went over the hills and the river ran on to the sea. " * 20
"""About 300 tokens, so a batch of 500 holds one chapter and the book is far over 100."""
NAMES = ["Zorgan", "Quillon", "Ardeth", "Vesper"]
TITLES = ["One", "Two", "Three", "Four"]
BOOK = "".join(
    f"# {title}\n\n{FILLER}\n\nThen {name} came by.\n\n"
    for title, name in zip(TITLES, NAMES, strict=True)
)


class TimedEngine(JsonEngine):
    """A JsonEngine whose calls take ``delays[title]`` seconds and are counted in flight."""

    def __init__(self, respond: Any, delays: dict[str, float] | None = None) -> None:
        super().__init__(respond)
        self.delays = delays or {}
        self.in_flight = 0
        self.peak = 0
        self.cancelled: list[str] = []

    async def complete_json[M: BaseModel](
        self,
        system: str,
        user: str,
        schema: type[M],
        *,
        model: str | None = None,
        effort: Effort | None = None,
    ) -> M:
        title = title_of(user)
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        try:
            await asyncio.sleep(self.delays.get(title, 0))
            return await super().complete_json(system, user, schema, model=model, effort=effort)
        except asyncio.CancelledError:
            self.cancelled.append(title)
            raise
        finally:
            self.in_flight -= 1


def title_of(user: str) -> str:
    import json

    return json.loads(user)["chapters"][0]["title"]


def answer(system: str, user: str, schema: type[BaseModel]) -> Any:
    """Each batch proposes its chapter's name, and "Shared" with its own rendering."""
    import json

    payload = json.loads(user)
    title = payload["chapters"][0]["title"]
    name = NAMES[TITLES.index(title)]
    return {
        "terms": [
            {"term": name, "translation": name, "kind": "name"},
            {"term": "Zorgan", "translation": f"Z-{title}", "kind": "name"},
        ],
        "style_notes": f"Notes of {title}.",
    }


@pytest.fixture
async def project(store: ProjectStore, tmp_path: Path) -> Project:
    source = tmp_path / "in" / "book.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(BOOK, encoding="utf-8")
    project = await store.create_project(source, "pt-BR")
    configure(project)
    return project


def set_up(project: Project, *, concurrency: int = 1, **analyze_settings: Any) -> PipelineConfig:
    data = project.load_pipeline().model_dump()
    data["engine"]["concurrency"] = concurrency
    data["stages"]["analyze"].update(
        {"coverage": "full", "max_total_tokens": 100, "batch_tokens": 500} | analyze_settings
    )
    config = PipelineConfig.model_validate(data)
    save_config(project.paths.pipeline, config)
    return config


async def test_full_coverage_reads_every_block_in_batches(project: Project) -> None:
    config = set_up(project)
    engine = TimedEngine(answer)

    outcome = await run_analysis(project, engine, config, clock=lambda: FIXED_NOW)

    assert outcome.sampled_blocks == 12  # 4 headings + 8 paragraphs
    assert outcome.batches == 4
    assert [payload["chapters"][0]["title"] for _, payload, _ in engine.json_log] == TITLES
    assert [e.term for e in project.load_glossary()] == NAMES


async def test_sample_coverage_still_reads_a_sample(project: Project) -> None:
    config = set_up(project, coverage="sample")

    outcome = await run_analysis(project, TimedEngine(answer), config)

    assert outcome.sampled_blocks < 12


async def test_full_coverage_without_a_batch_size_uses_the_default(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = set_up(project, batch_tokens=None)
    monkeypatch.setattr(analyze, "FULL_BATCH_TOKENS", 500)

    outcome = await run_analysis(project, TimedEngine(answer), config)

    assert outcome.batches == 4


async def test_full_coverage_of_a_book_that_fits_is_one_request(project: Project) -> None:
    config = set_up(project, batch_tokens=None, max_total_tokens=150_000)
    engine = TimedEngine(lambda *_: {"terms": [], "style_notes": ""})

    outcome = await run_analysis(project, engine, config)

    assert outcome.batches == 1
    assert len(engine.json_log) == 1


async def test_batches_finishing_out_of_order_merge_in_reading_order(project: Project) -> None:
    project.save_glossary([GlossaryEntry(term="Mine", translation="Meu")])
    config = set_up(project, concurrency=4)
    # The first chapter answers last.
    engine = TimedEngine(answer, {"One": 0.05, "Two": 0.03, "Three": 0.01})

    outcome = await run_analysis(project, engine, config)

    assert [e.term for e in project.load_glossary()] == ["Mine", *NAMES]
    zorgan = next(e for e in project.load_glossary() if e.term == "Zorgan")
    assert zorgan.translation == "Zorgan"  # the first batch's, not the first to finish
    assert outcome.style_notes == "Notes of One."
    assert outcome.proposed == 8
    assert [e.term for e in outcome.added] == NAMES
    # Parallel calls only know the user's glossary.
    assert all(payload["known_terms"] == ["Mine"] for _, payload, _ in engine.json_log)


async def test_at_most_concurrency_calls_are_in_flight(project: Project) -> None:
    config = set_up(project, concurrency=2)
    engine = TimedEngine(answer, dict.fromkeys(TITLES, 0.02))

    await run_analysis(project, engine, config)

    assert engine.peak == 2
    assert len(engine.json_log) == 4


async def test_concurrency_one_runs_in_turn_and_chains_the_known_terms(project: Project) -> None:
    config = set_up(project, concurrency=1)
    engine = TimedEngine(answer, dict.fromkeys(TITLES, 0.01))

    await run_analysis(project, engine, config)

    assert engine.peak == 1
    known = [payload["known_terms"] for _, payload, _ in engine.json_log]
    assert known == [
        [],
        ["Zorgan"],
        ["Zorgan", "Quillon"],
        ["Zorgan", "Quillon", "Ardeth"],
    ]


async def test_a_rate_limit_cancels_the_other_batches_and_propagates(project: Project) -> None:
    config = set_up(project, concurrency=4)
    before = project.paths.pipeline.read_text(encoding="utf-8")

    def respond(system: str, user: str, schema: type[BaseModel]) -> Any:
        if title_of(user) == "Two":
            return RateLimited("slow down")
        return answer(system, user, schema)

    engine = TimedEngine(respond, {"One": 5, "Three": 5, "Four": 5})

    with pytest.raises(RateLimited):
        await run_analysis(project, engine, config)

    assert sorted(engine.cancelled) == ["Four", "One", "Three"]
    assert engine.in_flight == 0
    assert project.load_glossary() == []
    assert project.paths.pipeline.read_text(encoding="utf-8") == before
    assert (await project.repo.project_info()).analyzed_at is None


async def test_the_merged_proposals_are_capped_cutting_terms_first(
    project: Project, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config = set_up(project, concurrency=2)
    monkeypatch.setattr(analyze, "MAX_TOTAL_TERMS", 3)

    def respond(system: str, user: str, schema: type[BaseModel]) -> Any:
        name = NAMES[TITLES.index(title_of(user))]
        return {
            "terms": [
                {"term": "wind", "translation": "vento", "kind": "term"},
                {"term": name, "translation": name, "kind": "name"},
            ],
            "style_notes": "",
        }

    with caplog.at_level(logging.INFO, logger="openbooktranslation.pipeline.stages.analyze"):
        await run_analysis(project, TimedEngine(respond), config)

    # "wind" is one term (first occurrence wins); the four names are over the cap of 3.
    assert [e.term for e in project.load_glossary()] == ["Zorgan", "Quillon", "Ardeth"]
    assert "kept 3 of 5" in caplog.text
