"""E16 endpoints: the title and authors in the target language (show, edit, suggest, reset)."""

from __future__ import annotations

import asyncio
from datetime import datetime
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
from openbooktranslation.pipeline.stages.metadata import BookMetadataResult
from openbooktranslation.storage.project import Project
from tests.helpers.books import build_epub
from tests.helpers.engines import JsonEngine

from .conftest import Api, wait_until_idle


class Titles:
    """What the engine answers to the title request: a payload or an exception."""

    def __init__(self) -> None:
        self.answer: Any = {"title": "Três Fábulas de Esopo", "authors": ["Esopo"]}

    def __call__(self, _system: str, _user: str, schema: type[BaseModel]) -> Any:
        assert schema is BookMetadataResult
        return self.answer


@pytest.fixture
def titles() -> Titles:
    return Titles()


@pytest.fixture
def engine(titles: Titles) -> JsonEngine:
    return JsonEngine(titles)


def url(project: Project, path: str = "/metadata") -> str:
    return f"/api/projects/{project.slug}{path}"


ORIGINAL = {
    "language": "pt-BR",
    "title": "Three Fables of Aesop",
    "authors": ["Aesop"],
    "origin": None,
    "updated_at": None,
    "file_stem": "Three Fables of Aesop - Aesop",
}


async def test_without_a_row_the_original_title_is_shown(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)

    response = await api.client.get(url(project))

    assert response.status_code == 200
    assert response.json() == ORIGINAL
    assert (await api.client.get(url(project, ""))).json()["metadata"] == ORIGINAL


async def test_an_edit_is_saved_normalized_and_shown(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)

    response = await api.client.put(
        url(project),
        json={"title": "  Fábulas:   Três\n", "authors": [" Esopo ", "Fedro"]},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    stored = await project.repo.book_metadata("pt-BR")
    assert stored is not None
    assert body == {
        "language": "pt-BR",
        "title": "Fábulas: Três",
        "authors": ["Esopo", "Fedro"],
        "origin": "user",
        "updated_at": body["updated_at"],
        "file_stem": "Fábulas - Três - Esopo, Fedro",
    }
    assert datetime.fromisoformat(body["updated_at"]) == stored.updated_at
    assert (await api.client.get(url(project))).json() == response.json()
    assert (await api.client.get(url(project, ""))).json()["metadata"] == response.json()
    assert stored.origin == "user"


async def test_an_edit_may_have_no_authors(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)

    body = (await api.client.put(url(project), json={"title": "Fábulas", "authors": []})).json()

    assert (body["authors"], body["file_stem"]) == ([], "Fábulas")


@pytest.mark.parametrize(
    ("payload", "path"),
    [
        ({"title": "", "authors": []}, "title"),
        ({"title": "   ", "authors": []}, "title"),
        ({"title": "x" * 501, "authors": []}, "title"),
        ({"title": "T"}, "authors"),
        ({"title": "T", "authors": [""]}, "authors.0"),
        ({"title": "T", "authors": ["x" * 301]}, "authors.0"),
        ({"title": "T", "authors": ["a"] * 21}, "authors"),
        ({"title": "T", "authors": [], "origin": "engine"}, "origin"),
    ],
)
async def test_invalid_edits_are_a_422(
    api: Api, tmp_path: Path, payload: dict[str, Any], path: str
) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.put(url(project), json=payload)

    assert response.status_code == 422
    assert [field["path"] for field in response.json()["error"]["fields"]] == [path]
    assert await project.repo.book_metadata("pt-BR") is None


async def test_delete_goes_back_to_the_original(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)
    await api.client.put(url(project), json={"title": "Fábulas", "authors": ["Esopo"]})

    deleted = await api.client.delete(url(project))

    assert deleted.status_code == 204
    assert (await api.client.get(url(project))).json() == ORIGINAL
    assert (await api.client.delete(url(project))).status_code == 204


async def test_the_metadata_follows_the_target_language(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)
    await api.client.put(url(project), json={"title": "Fábulas", "authors": ["Esopo"]})
    data = project.load_pipeline().model_dump()
    data["target_language"] = "de"
    save_config(project.paths.pipeline, PipelineConfig.model_validate(data))

    body = (await api.client.get(url(project))).json()

    assert body == ORIGINAL | {"language": "de"}


async def test_the_summary_carries_the_translation_of_the_target_language(
    api: Api, tmp_path: Path
) -> None:
    project = await api.import_epub(tmp_path)
    [before] = (await api.client.get("/api/projects")).json()
    assert (before["translated_title"], before["translated_authors"]) == (None, None)
    await api.client.put(url(project), json={"title": "Fábulas", "authors": ["Esopo"]})

    [item] = (await api.client.get("/api/projects")).json()
    details = (await api.client.get(url(project, ""))).json()

    assert (item["title"], item["authors"]) == ("Three Fables of Aesop", ["Aesop"])
    assert (item["translated_title"], item["translated_authors"]) == ("Fábulas", ["Esopo"])
    assert (details["translated_title"], details["translated_authors"]) == ("Fábulas", ["Esopo"])

    data = project.load_pipeline().model_dump()
    data["target_language"] = "de"
    await project.save_pipeline(PipelineConfig.model_validate(data))

    [other] = (await api.client.get("/api/projects")).json()
    assert (other["translated_title"], other["translated_authors"]) == (None, None)


# ---------------------------------------------------------------- at import


async def upload_epub(api: Api, tmp_path: Path) -> Any:
    epub = build_epub("public-domain-short", tmp_path / "fables.epub")
    files = {"file": ("fables.epub", epub.read_bytes(), "application/epub+zip")}
    response = await api.client.post(
        "/api/projects", data={"target_language": "pt-BR"}, files=files
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_the_import_asks_for_the_title_in_the_target_language(
    api: Api, tmp_path: Path
) -> None:
    body = await upload_epub(api, tmp_path)

    assert (body["title"], body["authors"]) == ("Three Fables of Aesop", ["Aesop"])
    assert (body["translated_title"], body["translated_authors"]) == (
        "Três Fábulas de Esopo",
        ["Esopo"],
    )
    assert body["metadata"]["origin"] == "engine"
    [item] = (await api.client.get("/api/projects")).json()
    assert item["translated_title"] == "Três Fábulas de Esopo"
    assert isinstance(api.engine, JsonEngine)
    assert len(api.engine.json_log) == 1


@pytest.mark.parametrize(
    "answer",
    [
        AuthRequired("sign in", hint="run claude"),
        EngineUnavailable("not installed"),
        RateLimited("slow down", retry_after=60),
        {},
    ],
    ids=["auth", "unavailable", "rate-limited", "empty"],
)
async def test_the_import_succeeds_without_a_title(
    api: Api, tmp_path: Path, titles: Titles, answer: Any
) -> None:
    titles.answer = answer

    body = await upload_epub(api, tmp_path)

    assert (body["translated_title"], body["translated_authors"]) == (None, None)
    assert body["metadata"] == ORIGINAL


# ---------------------------------------------------------------- suggest


async def test_suggest_stores_the_engine_answer(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)

    response = await api.client.post(url(project, "/metadata/suggest"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["title"], body["authors"], body["origin"]) == (
        "Três Fábulas de Esopo",
        ["Esopo"],
        "engine",
    )
    assert body["file_stem"] == "Três Fábulas de Esopo - Esopo"
    assert body["updated_at"] is not None
    assert api.engines_built == ["fake"]


async def test_suggest_over_an_edit_needs_replace_edit(
    api: Api, titles: Titles, tmp_path: Path
) -> None:
    project = await api.import_epub(tmp_path)
    await api.client.put(url(project), json={"title": "Minhas Fábulas", "authors": ["Esopo"]})

    refused = await api.client.post(url(project, "/metadata/suggest"))
    also = await api.client.post(url(project, "/metadata/suggest"), json={"replace_edit": False})

    assert refused.status_code == also.status_code == 409
    assert refused.json()["error"]["code"] == "metadata_edited"
    assert "pt-BR" in refused.json()["error"]["message"]
    assert (await api.client.get(url(project))).json()["title"] == "Minhas Fábulas"

    replaced = await api.client.post(url(project, "/metadata/suggest"), json={"replace_edit": True})

    assert replaced.status_code == 200
    assert (replaced.json()["title"], replaced.json()["origin"]) == (
        "Três Fábulas de Esopo",
        "engine",
    )


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        ({}, 502, "suggestion_failed"),
        (InvalidOutput(InvalidOutputReason.SCHEMA, "no title"), 502, "suggestion_failed"),
        (EngineUnavailable("down"), 502, "suggestion_failed"),
        (RateLimited(retry_after=30), 429, "rate_limited"),
        (AuthRequired(hint="sign in"), 503, "auth_required"),
    ],
)
async def test_suggest_engine_errors(
    api: Api, titles: Titles, tmp_path: Path, error: Any, status: int, code: str
) -> None:
    project = await api.import_epub(tmp_path)
    titles.answer = error

    response = await api.client.post(url(project, "/metadata/suggest"))

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert (await api.client.get(url(project))).json() == ORIGINAL


async def test_suggest_is_a_409_while_a_job_runs(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    release = asyncio.Event()

    async def hold(call: int, req: TranslationRequest) -> None:
        await release.wait()

    api.engine.hook = hold
    await api.client.post(url(project, "/jobs"))

    response = await api.client.post(url(project, "/metadata/suggest"))

    assert (response.status_code, response.json()["error"]["code"]) == (409, "job_running")
    release.set()
    await wait_until_idle(api, project)


async def test_a_job_suggests_the_title_the_exports_then_use(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)

    await api.client.post(url(project, "/jobs"))
    await wait_until_idle(api, project)
    built = (await api.client.post(url(project, "/exports"))).json()

    assert built["name"] == "Três Fábulas de Esopo - Esopo.epub"
    assert (await api.client.get(url(project))).json()["origin"] == "engine"
