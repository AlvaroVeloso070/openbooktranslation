"""DOCX and PDF uploads, and their exports."""

from __future__ import annotations

import json
import zipfile
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from starlette.requests import Request

from openbooktranslation.formats.errors import MissingExtraError
from openbooktranslation.server.errors import _domain_error  # pyright: ignore[reportPrivateUsage]
from openbooktranslation.server.routers.projects import PDF_EXTRA_MESSAGE, check_magic
from tests.helpers import fake_docling
from tests.helpers.docx import build_sample_docx
from tests.helpers.pdf import build_sample_pdf

from .conftest import Api, wait_until_idle

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


async def upload(
    client: httpx.AsyncClient, path: Path, filename: str | None = None
) -> httpx.Response:
    files = {"file": (filename or path.name, path.read_bytes(), "application/octet-stream")}
    return await client.post("/api/projects", data={"target_language": "pt-BR"}, files=files)


async def test_a_docx_upload_translates_and_exports_as_docx_or_epub(
    api: Api, tmp_path: Path
) -> None:
    response = await upload(api.client, build_sample_docx(tmp_path / "Garden.docx"))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["source_format"] == "docx"
    assert body["output_formats"] == ["docx", "epub", "pdf"]
    slug = body["slug"]
    source = await api.client.get(f"/api/projects/{slug}/source")
    assert source.headers["content-type"] == DOCX_TYPE

    project = await api.store.open_project(slug)
    await api.client.post(f"/api/projects/{slug}/jobs")
    await wait_until_idle(api, project)
    docx = (await api.client.post(f"/api/projects/{slug}/exports")).json()
    epub = (await api.client.post(f"/api/projects/{slug}/exports", json={"format": "epub"})).json()

    assert docx["format"] == "docx"
    assert docx["name"] == "The Garden Notebook - A. Gardener.docx"
    download = await api.client.get(docx["url"], params={"download": 1})
    assert download.headers["content-type"] == DOCX_TYPE
    with zipfile.ZipFile(BytesIO(download.content)) as archive:
        assert "[xx] " in archive.read("word/document.xml").decode()
    assert epub["name"] == "The Garden Notebook - A. Gardener.epub"
    wrong = await api.client.post(f"/api/projects/{slug}/exports", json={"format": "md"})
    assert wrong.status_code == 400


async def test_forcing_docling_without_the_extra_is_a_415_that_names_the_addon(
    api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.force_docling_without_the_extra(monkeypatch)

    response = await upload(api.client, fake_docling.write_fake_pdf(tmp_path / "book.pdf"))

    assert response.status_code == 415
    error = response.json()["error"]
    assert error["code"] == "missing_extra"
    assert error["message"] == PDF_EXTRA_MESSAGE
    # The UI offers a one-click install of the add-on; it never shows a command to run.
    assert error["addon"] == "pdf"
    assert "uv " not in error["message"]
    assert "hint" not in error
    assert not (api.settings.data_dir / "projects").exists()


async def test_without_the_extra_a_pdf_is_read_by_the_built_in_reader(
    api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.remove(monkeypatch)

    response = await upload(api.client, build_sample_pdf(tmp_path / "Keeper.pdf"))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["slug"] == "the-lighthouse-keeper"
    assert body["source_format"] == "epub"
    assert body["original_filename"] == "Keeper.pdf"
    assert body["cover"] == "found"  # the first page, rendered at import
    cover = await api.client.get(body["cover_url"])
    assert cover.status_code == 200
    assert cover.headers["content-type"] == "image/jpeg"


async def test_a_broken_pdf_is_a_422(
    api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.remove(monkeypatch)

    response = await upload(api.client, fake_docling.write_fake_pdf(tmp_path / "book.pdf"))

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_book"
    assert not any((api.settings.data_dir / "projects").glob("*"))


async def test_a_pdf_is_imported_as_an_epub_project(
    api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.install(monkeypatch)

    response = await upload(api.client, fake_docling.write_fake_pdf(tmp_path / "Keeper.pdf"))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["slug"] == "the-lighthouse-keeper"
    assert body["source_format"] == "epub"
    assert body["original_filename"] == "Keeper.pdf"
    assert body["output_formats"] == ["epub", "bilingual-epub", "pdf"]
    source = await api.client.get(f"/api/projects/{body['slug']}/source")
    assert source.headers["content-type"] == "application/epub+zip"


async def test_a_pdf_named_file_that_is_not_a_pdf_is_a_415(
    api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.install(monkeypatch)
    path = tmp_path / "fake.pdf"
    path.write_bytes(b"PK\x03\x04 a zip in disguise")

    response = await upload(api.client, path)

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_magic_checks_for_docx_and_pdf() -> None:
    assert check_magic(b"PK\x03\x04rest", "docx")
    assert not check_magic(b"plain text", "docx")
    assert check_magic(b"%PDF-1.7\n", "pdf")
    assert not check_magic(b"PK\x03\x04", "pdf")


async def test_a_missing_extra_raised_while_reading_names_the_addon() -> None:
    """A ``MissingExtraError`` from a reader (e.g. docling forced in a running job) reaches the
    UI with the add-on to install, so it can offer the one-click install (ADR 0019)."""
    response = await _domain_error(
        Request({"type": "http", "method": "GET", "path": "/", "headers": []}),
        MissingExtraError("pdf", "OBT_PDF_READER=docling needs docling"),
    )

    assert response.status_code == 415
    error = json.loads(bytes(response.body))["error"]
    assert (error["code"], error["addon"]) == ("missing_extra", "pdf")
