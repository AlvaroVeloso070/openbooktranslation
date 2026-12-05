"""Title and authors suggestion (E16): the prompt, the result schema and the stage."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from openbooktranslation.engines.errors import InvalidOutput, InvalidOutputReason
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.pipeline.config import PipelineConfig, save_config
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.prompts import filter_glossary, render_metadata_system
from openbooktranslation.pipeline.stages.metadata import (
    MAX_HEADINGS,
    BookMetadataResult,
    MetadataEditedError,
    normalize_metadata,
    render_metadata_user,
    suggest_metadata,
)
from openbooktranslation.storage.project import Project, ProjectStore
from tests.helpers.books import build_epub
from tests.helpers.engines import JsonEngine

from .test_prompts import assert_snapshot

GLOSSARY = [
    GlossaryEntry(term="Aesop", translation="Esopo", note="the fabulist"),
    GlossaryEntry(term="Fox", translation="Raposa"),
    GlossaryEntry(term="Fables", translation="Fábulas"),
]


# ---------------------------------------------------------------- prompt


def test_metadata_prompt_snapshot() -> None:
    glossary = filter_glossary(GLOSSARY, ["Three Fables of Aesop", "Aesop"])
    text = render_metadata_system(
        source_language="en",
        target_language="pt-BR",
        style_prompt="  Use European Portuguese spelling.\n",
        glossary=glossary,
    )

    assert_snapshot("metadata.txt", text)
    assert "- Aesop → Esopo (the fabulist)" in text
    assert "- Fables → Fábulas" in text
    assert "Raposa" not in text  # not in the title or the authors
    assert "Use European Portuguese spelling." in text
    assert '{"title": "...", "authors": ["..."]}' in text


def test_metadata_prompt_minimal() -> None:
    text = render_metadata_system(source_language="auto", target_language="ja")

    assert "translated from its original language into ja" in text
    assert "Names and terms already chosen" not in text
    assert "style instructions" not in text
    for rule in (
        "well-known title",
        "keep a subtitle",
        "no quotation marks, no author name, no language name",
        "exactly one entry per input author, in the same order",
        "Never translate the meaning of a name",
        "transliterate",
        "established form",
    ):
        assert rule in text


def test_metadata_user_message() -> None:
    headings = [f"Chapter {i}" for i in range(30)]

    payload = json.loads(
        render_metadata_user(
            title="Three Fables", authors=["Aesop"], book_language="en", headings=headings
        )
    )

    assert payload == {
        "title": "Three Fables",
        "authors": ["Aesop"],
        "book_language": "en",
        "headings": headings[:MAX_HEADINGS],
    }


# ---------------------------------------------------------------- schema


def test_the_result_defaults_mean_no_suggestion() -> None:
    assert BookMetadataResult.model_validate({}) == BookMetadataResult(title="", authors=[])
    stripped = BookMetadataResult.model_validate({"title": "  Fábulas ", "authors": [" Esopo "]})
    assert (stripped.title, stripped.authors) == ("Fábulas", ["Esopo"])


@pytest.mark.parametrize(
    "payload", [{"title": "x" * 501}, {"title": "t", "authors": ["a"] * 21}, {"title": 3}]
)
def test_the_result_is_bounded(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        BookMetadataResult.model_validate(payload)


def test_normalize_metadata() -> None:
    assert normalize_metadata(" Três\n Fábulas ", ["  Esopo ", "", " \t"]) == (
        "Três Fábulas",
        ["Esopo"],
    )


def test_metadata_edited_error_names_the_language() -> None:
    error = MetadataEditedError("pt-BR")
    assert error.language == "pt-BR"
    assert "replace_edit" in str(error)


# ---------------------------------------------------------------- stage


@pytest.fixture
async def project(data_dir: Path, tmp_path: Path) -> Project:
    epub = build_epub("public-domain-short", tmp_path / "in" / "fables.epub")
    project = await ProjectStore(data_dir).create_project(epub, "pt-BR")
    data = project.load_pipeline().model_dump()
    data["engine"]["id"] = "fake"
    data["engine"]["model"] = "fake-model"
    data["stages"]["translate"]["style_prompt"] = "Formal register."
    save_config(project.paths.pipeline, PipelineConfig.model_validate(data))
    return project


def answering(answer: Any) -> JsonEngine:
    def respond(system: str, user: str, schema: type[BaseModel]) -> Any:
        assert schema is BookMetadataResult
        return answer

    return JsonEngine(respond)


async def test_a_suggestion_is_stored(project: Project) -> None:
    project.save_glossary(GLOSSARY)
    engine = answering({"title": " Três Fábulas de Esopo ", "authors": ["Esopo"]})

    outcome = await suggest_metadata(project, engine, project.load_pipeline(), mode="insert")

    assert outcome.suggested == BookMetadataResult(title="Três Fábulas de Esopo", authors=["Esopo"])
    record = outcome.record
    assert record is not None
    assert (record.language, record.title, record.authors) == (
        "pt-BR",
        "Três Fábulas de Esopo",
        ["Esopo"],
    )
    assert (record.origin, record.engine, record.model) == ("engine", "fake", "fake-model")
    assert await project.repo.book_metadata("pt-BR") == record
    [(system, user, _schema)] = engine.json_log
    assert "into pt-BR" in system
    assert "Formal register." in system
    assert "- Aesop → Esopo (the fabulist)" in system
    assert "Raposa" not in system
    assert user["title"] == "Three Fables of Aesop"
    assert user["authors"] == ["Aesop"]
    assert user["book_language"] == "en"
    assert user["headings"][:2] == ["Three Fables of Aesop", "I. The Fox and the Grapes"]


async def test_the_request_is_a_low_effort_one(project: Project) -> None:
    seen: list[tuple[str | None, str | None]] = []

    class Spy(FakeEngine):
        async def complete_json(self, system, user, schema, *, model=None, effort=None):  # type: ignore[override]
            seen.append((model, effort))
            return await super().complete_json(system, user, schema, model=model, effort=effort)

    await suggest_metadata(project, Spy(), project.load_pipeline(), mode="insert")

    assert seen == [("fake-model", "low")]


async def test_an_empty_suggestion_is_not_stored(project: Project) -> None:
    outcome = await suggest_metadata(project, FakeEngine(), project.load_pipeline(), mode="insert")

    assert outcome.record is None
    assert outcome.suggested == BookMetadataResult()
    assert await project.repo.book_metadata("pt-BR") is None


@pytest.mark.parametrize("authors", [[], ["Esopo", "Fedro"]])
async def test_a_wrong_number_of_authors_keeps_the_original_names(
    project: Project, authors: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    engine = answering({"title": "Fábulas", "authors": authors})

    outcome = await suggest_metadata(project, engine, project.load_pipeline(), mode="insert")

    assert outcome.record is not None
    assert outcome.record.authors == ["Aesop"]
    assert outcome.suggested.authors == authors
    assert "keeping the original names" in caplog.text


async def test_insert_keeps_an_existing_row(project: Project) -> None:
    await project.repo.save_book_metadata("pt-BR", "Minha", [], origin="user", mode="insert")
    engine = answering({"title": "Fábulas", "authors": ["Esopo"]})

    outcome = await suggest_metadata(project, engine, project.load_pipeline(), mode="insert")

    assert outcome.record is None
    stored = await project.repo.book_metadata("pt-BR")
    assert stored is not None
    assert stored.title == "Minha"


async def test_engine_errors_propagate(project: Project) -> None:
    engine = answering(InvalidOutput(InvalidOutputReason.SCHEMA, "bad"))

    with pytest.raises(InvalidOutput):
        await suggest_metadata(project, engine, project.load_pipeline(), mode="insert")

    assert await project.repo.book_metadata("pt-BR") is None
