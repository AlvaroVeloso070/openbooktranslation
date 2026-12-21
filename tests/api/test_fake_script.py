"""``--engine-override fake`` and the ``OBT_FAKE_ENGINE_SCRIPT`` test hook."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from openbooktranslation.engines.base import BlockIn, TranslationRequest
from openbooktranslation.engines.errors import (
    AuthRequired,
    ContentRefused,
    EngineUnavailable,
    InvalidOutput,
    RateLimited,
)
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.edits import SpanEdit, apply_edits
from openbooktranslation.pipeline.stages.analyze import AnalysisResult
from openbooktranslation.pipeline.stages.metadata import BookMetadataResult
from openbooktranslation.pipeline.stages.review import (
    FalseAlarm,
    ReviewedBlock,
    ReviewResult,
)
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.server.fake_script import (
    FAKE_SCRIPT_ENV,
    FakeEngineFactory,
    FakeFailure,
    FakeScript,
    FakeScriptError,
    ScriptedFakeEngine,
    override_factory,
    unique_tail,
)
from openbooktranslation.settings import Settings
from openbooktranslation.storage.project import ProjectStore

from .conftest import SAMPLE_MD, client_for

CONFIG = PipelineConfig(target_language="pt-BR")


def request(block_id: str = "b1") -> TranslationRequest:
    return TranslationRequest(system="s", blocks=[BlockIn(id=block_id, text="Hello")], model="m")


async def test_without_a_script_the_fake_engine_prefixes_the_target() -> None:
    engine = FakeEngineFactory()(CONFIG)

    result = await engine.translate(request())

    assert result.translations == {"b1": "[pt-BR] Hello"}


async def test_scripted_failures_fire_once_across_engines() -> None:
    script = FakeScript(
        failures=[FakeFailure(call=2, error="rate_limited", retry_after=30, message="limit")]
    )
    factory = FakeEngineFactory(script)

    first = factory(CONFIG)
    await first.translate(request())
    with pytest.raises(RateLimited) as excinfo:
        await first.translate(request())
    # A new engine (a resumed job) shares the call counter: no second failure.
    second = factory(CONFIG)
    result = await second.translate(request())

    assert excinfo.value.retry_after == 30
    assert excinfo.value.message == "limit"
    assert result.translations == {"b1": "[pt-BR] Hello"}
    assert factory.calls == 3


@pytest.mark.parametrize(
    ("kind", "error"),
    [
        ("rate_limited", RateLimited),
        ("auth_required", AuthRequired),
        ("unavailable", EngineUnavailable),
        ("refused", ContentRefused),
        ("invalid_output", InvalidOutput),
    ],
)
async def test_every_failure_kind_maps_to_its_engine_error(
    kind: str, error: type[Exception]
) -> None:
    script = FakeScript.model_validate({"failures": [{"call": 1, "error": kind}]})
    engine = FakeEngineFactory(script)(CONFIG)

    with pytest.raises(error):
        await engine.translate(request())


async def test_the_script_options_apply() -> None:
    script = FakeScript(mode="identity", prefix="ignored ")
    assert (await FakeEngineFactory(script)(CONFIG).translate(request())).translations == {
        "b1": "Hello"
    }
    custom = FakeScript(prefix=">> ")
    assert (await FakeEngineFactory(custom)(CONFIG).translate(request())).translations == {
        "b1": ">> Hello"
    }


async def test_json_requests_answer_the_quality_stages() -> None:
    script = FakeScript.model_validate(
        {
            "analysis": {
                "terms": [{"term": "Fox", "translation": "Raposa", "kind": "name"}],
                "style_notes": "Plain.",
            },
            "review_suffix": " (ok)",
            "failures": [{"call": 3, "error": "rate_limited"}],
        }
    )
    factory = FakeEngineFactory(script)
    engine = factory(CONFIG)
    review = json.dumps(
        {"blocks": [{"id": "b1", "source": "Hi", "translation": "[pt-BR] Hi", "findings": []}]}
    )

    analysis = await engine.complete_json("s", "{}", AnalysisResult)
    revised = await engine.complete_json("s", review, ReviewResult)
    with pytest.raises(RateLimited):
        await engine.complete_json("s", review, ReviewResult)

    assert analysis == script.analysis
    assert revised.blocks == [ReviewedBlock(id="b1", edits=[correction("[pt-BR] Hi", " (ok)")])]
    assert apply_edits("[pt-BR] Hi", revised.blocks[0].edits).text == "[pt-BR] Hi (ok)"
    assert factory.calls == 3


def correction(quote: str, suffix: str) -> SpanEdit:
    """The fake review's edit: append ``suffix`` after ``quote``."""
    return SpanEdit(
        quote=quote,
        fix=quote + suffix,
        category="grammar",
        severity="minor",
        reason="Scripted correction.",
    )


def test_the_fake_review_quotes_the_shortest_unique_end_of_a_translation() -> None:
    assert unique_tail("Oi") == "Oi"
    assert unique_tail("a long translation here") == "slation here"
    # The last 12 characters also occur earlier: the quote grows until it is unique.
    assert unique_tail("Z" + "abc" * 5) == "c" + "abc" * 4
    assert unique_tail("a" * 13) == "a" * 13  # unique only as a whole
    assert unique_tail("") == ""


async def test_the_review_can_call_scripted_checks_false_alarms() -> None:
    script = FakeScript.model_validate(
        {"review_suffix": " (ok)", "review_false_alarms": ["glossary"]}
    )
    engine = FakeEngineFactory(script)(CONFIG)
    glossary = {"check": "glossary", "message": "m"}
    review = json.dumps(
        {
            "blocks": [
                {"id": "b1", "source": "Hi", "translation": "Oi", "findings": [glossary]},
                {"id": "b2", "source": "Yo", "translation": "Ei", "findings": []},
            ]
        }
    )

    result = await engine.complete_json("s", review, ReviewResult)

    assert result.blocks == [
        ReviewedBlock(
            id="b1",
            false_alarms=[FalseAlarm(check="glossary", reason="Scripted false alarm.")],
        ),
        ReviewedBlock(id="b2", edits=[correction("Ei", " (ok)")]),
    ]


async def test_json_requests_default_to_no_terms_and_no_corrections() -> None:
    class Other(BaseModel):
        value: int = 1

    engine = FakeEngineFactory()(CONFIG)
    review = json.dumps({"blocks": [{"id": "b1", "source": "Hi", "translation": "Oi"}]})

    analysis = await engine.complete_json("s", "{}", AnalysisResult)
    revised = await engine.complete_json("s", review, ReviewResult)

    assert (analysis.terms, analysis.style_notes) == ([], "")
    assert revised.blocks == []
    assert await engine.complete_json("s", "{}", Other) == Other()
    assert await engine.complete_json("s", "{}", BookMetadataResult) == BookMetadataResult()


async def test_the_title_request_is_answered_but_not_counted_nor_delayed() -> None:
    script = FakeScript.model_validate(
        {
            "latency": 60,  # paces the jobs; the import's title request answers at once
            "book_metadata": {"title": "Três Fábulas de Esopo", "authors": ["Esopo"]},
            "failures": [{"call": 1, "error": "rate_limited"}],
        }
    )
    factory = FakeEngineFactory(script)
    engine = factory(CONFIG)
    assert isinstance(engine, ScriptedFakeEngine)

    answer = await asyncio.wait_for(
        engine.complete_json("system", '{"title": "x"}', BookMetadataResult), 5
    )

    assert answer == BookMetadataResult(title="Três Fábulas de Esopo", authors=["Esopo"])
    assert factory.calls == 0  # the scripted failure of call 1 is still to come
    assert engine.json_calls == [("system", '{"title": "x"}')]
    with pytest.raises(RateLimited):
        await engine.translate(request())


def test_the_override_reads_the_script_file(tmp_path: Path) -> None:
    path = tmp_path / "script.json"
    path.write_text(json.dumps({"latency": 0.5, "failures": []}), encoding="utf-8")

    factory = override_factory("fake", {FAKE_SCRIPT_ENV: str(path)})

    assert factory is not None
    assert factory.script.latency == 0.5
    assert override_factory(None) is None
    assert override_factory("fake", {}) is not None


@pytest.mark.parametrize(
    "content",
    ["not json", json.dumps({"mode": "scripted"}), json.dumps({"failures": [{"call": 0}]})],
)
def test_a_bad_script_is_refused(tmp_path: Path, content: str) -> None:
    path = tmp_path / "script.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(FakeScriptError, match=FAKE_SCRIPT_ENV):
        override_factory("fake", {FAKE_SCRIPT_ENV: str(path)})


def test_a_missing_script_is_refused(tmp_path: Path) -> None:
    with pytest.raises(FakeScriptError, match="cannot read"):
        override_factory("fake", {FAKE_SCRIPT_ENV: str(tmp_path / "missing.json")})


def test_only_fake_can_be_forced() -> None:
    with pytest.raises(FakeScriptError, match="only accepts fake"):
        override_factory("anthropic-api", {})


async def test_the_override_replaces_the_configured_engine(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project configured for claude-subscription still runs on the fake engine, and a
    scripted rate limit pauses the job (what the E06 e2e suite relies on)."""
    script = tmp_path / "script.json"
    script.write_text(
        json.dumps({"failures": [{"call": 2, "error": "rate_limited", "retry_after": 60}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv(FAKE_SCRIPT_ENV, str(script))
    source = tmp_path / "book.md"
    source.write_text(SAMPLE_MD, encoding="utf-8")
    project = await ProjectStore(data_dir).create_project(source, "pt-BR")
    assert project.load_pipeline().engine.id == "claude-subscription"
    app = create_app(
        Settings(data_dir=data_dir),
        options=ServerOptions(static_dir=None, engine_override="fake"),
    )
    manager = app.state.obt.manager

    async with client_for(app) as client:
        job = (await client.post(f"/api/projects/{project.slug}/jobs")).json()
        await manager.wait(project)
        paused = (await client.get(f"/api/projects/{project.slug}/jobs/{job['id']}")).json()
        await client.post(f"/api/projects/{project.slug}/jobs/{job['id']}/resume")
        await manager.wait(project)
        done = (await client.get(f"/api/projects/{project.slug}/jobs/{job['id']}")).json()
        page = (await client.get(f"/api/projects/{project.slug}/documents/1/blocks")).json()

    assert (paused["status"], paused["reason"]) == ("paused", "rate_limited")
    assert done["status"] == "completed"
    assert page["items"][1]["translation"] == "[pt-BR] Delta paragraph."
    await manager.shutdown()
