"""E07 endpoints: analyze, QA, findings, and the findings/revision fields of blocks."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from openbooktranslation.engines.base import TranslationRequest
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.pipeline.config import PipelineConfig, save_config
from openbooktranslation.pipeline.stages.analyze import AnalysisResult
from openbooktranslation.pipeline.stages.metadata import BookMetadataResult
from openbooktranslation.storage.project import Project
from tests.helpers.engines import JsonEngine

from .conftest import Api, wait_until_idle

BOLD = "0000-00001"  # "Alpha ⟦1⟧bold⟦/1⟧ word."
PLAIN = "0000-00002"  # "Beta paragraph."
GAMMA = "0000-00003"  # "Gamma paragraph."
JSONISH = '{"text": "Gama"}'


class Answers:
    """What the JSON engine answers: per schema, a payload or an exception."""

    def __init__(self) -> None:
        self.analysis: Any = {
            "terms": [
                {"term": "Alpha", "translation": "Alfa", "kind": "name", "note": "hero"},
                {"term": "Beta", "translation": "Beta", "kind": "term"},
            ],
            "style_notes": "Short, plain sentences.",
        }
        self.review_suffix = " (revisto)"
        self.book_metadata: Any = {}
        """The title suggestion a job asks for (E16): none."""

    def __call__(self, _system: str, user: str, schema: type[BaseModel]) -> Any:
        if schema is AnalysisResult:
            return self.analysis
        if schema is BookMetadataResult:
            return self.book_metadata
        blocks = json.loads(user)["blocks"]
        return {
            "translations": [
                {"id": block["id"], "text": block["translation"] + self.review_suffix}
                for block in blocks
            ]
        }


@pytest.fixture
def answers() -> Answers:
    return Answers()


@pytest.fixture
def engine(answers: Answers) -> JsonEngine:
    return JsonEngine(answers)


def url(project: Project, path: str = "") -> str:
    return f"/api/projects/{project.slug}{path}"


def configure(project: Project, **stages: dict[str, Any]) -> None:
    data = project.load_pipeline().model_dump()
    for stage, values in stages.items():
        data["stages"][stage].update(values)
    save_config(project.paths.pipeline, PipelineConfig.model_validate(data))


async def translate_all(api: Api, project: Project) -> None:
    response = await api.client.post(url(project, "/jobs"))
    assert response.status_code in (200, 201, 202), response.text
    await wait_until_idle(api, project)


# ---------------------------------------------------------------- analyze


async def test_analyze_adds_glossary_entries_and_style_notes(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await api.client.put(
        url(project, "/glossary"),
        json={"entries": [{"term": "beta", "translation": "Bê"}]},
    )

    response = await api.client.post(url(project, "/analyze"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["added"] == [
        {
            "term": "Alpha",
            "translation": "Alfa",
            "note": "hero",
            "kind": "name",
            "source": "analyze",
        }
    ]
    assert body["proposed"] == 2
    assert body["style_notes"] == "Short, plain sentences."
    assert body["sampled_blocks"] > 0
    assert body["sampled_tokens"] > 0
    assert body["batches"] == 1
    glossary = (await api.client.get(url(project, "/glossary"))).json()["entries"]
    assert [(e["term"], e["source"]) for e in glossary] == [("beta", "user"), ("Alpha", "analyze")]
    config = (await api.client.get(url(project, "/pipeline"))).json()
    assert config["stages"]["analyze"]["style_notes"] == "Short, plain sentences."
    details = (await api.client.get(url(project))).json()
    assert details["analyzed_at"] == "2026-12-04T12:00:00Z"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (InvalidOutput(InvalidOutputReason.SCHEMA, "no terms"), 502, "analysis_failed"),
        (EngineUnavailable("down"), 502, "analysis_failed"),
        (RateLimited(retry_after=30), 429, "rate_limited"),
        (AuthRequired(hint="sign in"), 503, "auth_required"),
    ],
)
async def test_analyze_engine_errors(
    api: Api, answers: Answers, tmp_path: Path, error: Exception, status: int, code: str
) -> None:
    project = await api.import_md(tmp_path)
    answers.analysis = error

    response = await api.client.post(url(project, "/analyze"))

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert (await api.client.get(url(project))).json()["analyzed_at"] is None
    assert project.load_glossary() == []


async def test_analyze_is_a_409_while_a_job_runs(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    release = asyncio.Event()

    async def hold(_call: int, _req: TranslationRequest) -> None:
        await release.wait()

    api.engine.hook = hold
    await api.client.post(url(project, "/jobs"))

    analyze = await api.client.post(url(project, "/analyze"))
    qa = await api.client.post(url(project, "/qa"))

    assert (analyze.status_code, analyze.json()["error"]["code"]) == (409, "job_running")
    assert (qa.status_code, qa.json()["error"]["code"]) == (409, "job_running")
    release.set()
    await wait_until_idle(api, project)


# ---------------------------------------------------------------- QA and findings


async def flag_gamma(api: Api, project: Project) -> None:
    """Translate everything, then give GAMMA a translation with leaked JSON."""
    await translate_all(api, project)
    response = await api.client.patch(url(project, f"/blocks/{GAMMA}"), json={"text": JSONISH})
    assert response.status_code == 200


async def test_qa_stores_findings_that_blocks_and_findings_show(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await flag_gamma(api, project)

    response = await api.client.post(url(project, "/qa"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["checked"], body["findings"], body["flagged"]) == (7, 1, 1)
    assert body["summary"]["by_check"] == {"artifacts": 1}
    block = (await api.client.get(url(project, f"/blocks/{GAMMA}"))).json()
    assert [(f["check"], f["severity"]) for f in block["findings"]] == [("artifacts", "error")]
    assert block["revision"] is None
    page = (await api.client.get(url(project, "/findings"))).json()
    assert page["total"] == 1
    assert page["items"][0]["block_id"] == GAMMA
    assert page["items"][0]["document_idx"] == 0
    assert "JSON" in page["items"][0]["message"]
    assert page["summary"] == {
        "total": 1,
        "blocks": 1,
        "by_check": {"artifacts": 1},
        "by_severity": {"error": 1},
    }
    details = (await api.client.get(url(project))).json()
    assert details["findings"]["total"] == 1


async def test_findings_filters(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await flag_gamma(api, project)
    await api.client.post(url(project, "/qa"))

    async def total(query: str) -> int:
        response = await api.client.get(url(project, f"/findings?{query}"))
        assert response.status_code == 200, response.text
        return response.json()["total"]

    assert await total("check=artifacts") == 1
    assert await total("check=glossary") == 0
    assert await total("severity=error") == 1
    assert await total("severity=warning") == 0
    assert await total("document=0") == 1
    assert await total("document=1") == 0
    other = (await api.client.get(url(project, "/findings?document=1"))).json()
    assert other["summary"]["total"] == 0
    bad = await api.client.get(url(project, "/findings?check=nope"))
    assert bad.status_code == 422


async def test_block_listing_filters_by_check_and_revision(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await flag_gamma(api, project)
    await api.client.post(url(project, "/qa"))
    blocks = url(project, "/documents/0/blocks")

    async def ids(query: str) -> tuple[list[str], int]:
        response = await api.client.get(f"{blocks}?{query}")
        assert response.status_code == 200, response.text
        page = response.json()
        return [item["id"] for item in page["items"]], page["total"]

    assert await ids("check=artifacts") == ([GAMMA], 1)
    assert await ids("check=any") == ([GAMMA], 1)
    assert await ids("check=glossary") == ([], 0)
    assert await ids("check=any&status=done") == ([], 0)
    assert await ids("revised=true") == ([], 0)
    unrevised, count = await ids("revised=false&limit=2")
    assert (len(unrevised), count) == (2, 4)
    assert (await api.client.get(f"{blocks}?check=nope")).status_code == 422


async def test_an_edit_rechecks_the_block_when_review_is_on(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await translate_all(api, project)
    configure(project, review={"enabled": True, "llm_pass": False})

    flagged = await api.client.patch(url(project, f"/blocks/{GAMMA}"), json={"text": JSONISH})
    fixed = await api.client.patch(url(project, f"/blocks/{GAMMA}"), json={"text": "Gama."})

    assert [f["check"] for f in flagged.json()["findings"]] == ["artifacts"]
    assert fixed.json()["findings"] == []


async def test_an_edit_without_review_only_drops_stale_findings(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await flag_gamma(api, project)
    await api.client.post(url(project, "/qa"))

    again = await api.client.patch(url(project, f"/blocks/{GAMMA}"), json={"text": JSONISH})

    assert again.json()["findings"] == []  # not rechecked: review is off


async def test_retranslate_rechecks_the_block(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await flag_gamma(api, project)
    configure(project, review={"enabled": True, "llm_pass": False})
    await api.client.post(url(project, "/qa"))
    api.engine.prefix = '{"x": 1} '

    response = await api.client.post(url(project, f"/blocks/{PLAIN}/retranslate"))

    assert response.status_code == 200, response.text
    assert [f["check"] for f in response.json()["block"]["findings"]] == ["artifacts"]


# ---------------------------------------------------------------- jobs with the quality stages


async def test_a_quality_job_analyzes_translates_reviews_and_records_revisions(
    api: Api, tmp_path: Path
) -> None:
    project = await api.import_md(tmp_path)
    configure(
        project,
        analyze={"enabled": True},
        review={"enabled": True, "llm_pass": True, "llm_scope": "all"},
    )

    await translate_all(api, project)

    details = (await api.client.get(url(project))).json()
    assert details["analyzed_at"] is not None
    assert details["latest_job"]["status"] == "completed"
    assert [e.term for e in project.load_glossary()] == ["Alpha", "Beta"]
    page = (await api.client.get(url(project, "/documents/0/blocks?revised=true"))).json()
    assert page["total"] == 4
    block = page["items"][1]
    assert block["id"] == BOLD
    assert block["translation"] == "[xx] Alpha ⟦1⟧bold⟦/1⟧ word. (revisto)"
    revision = block["revision"]
    assert revision["old_text"] == "[xx] Alpha ⟦1⟧bold⟦/1⟧ word."
    assert revision["new_text"] == block["translation"]
    assert revision["job_id"] == details["latest_job"]["id"]
    assert revision["engine"] == "fake"
