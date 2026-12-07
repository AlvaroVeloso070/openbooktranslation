"""Importing DOCX and PDF books: what the project stores and its default output format."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest

from openbooktranslation.formats.errors import InvalidBookError, MissingExtraError
from openbooktranslation.storage.project import ProjectStore
from tests.helpers import fake_docling
from tests.helpers.docx import build_sample_docx
from tests.helpers.pdf import build_sample_pdf


@pytest.fixture
def store(data_dir: Path) -> ProjectStore:
    return ProjectStore(data_dir)


async def test_docx_is_stored_as_is_and_written_back_as_docx(
    store: ProjectStore, tmp_path: Path
) -> None:
    source = build_sample_docx(tmp_path / "Garden.docx")

    project = await store.create_project(source, "fr")

    assert project.paths.source.name == "source.docx"
    assert project.paths.source.read_bytes() == source.read_bytes()
    info = await project.repo.project_info()
    assert info.source_format == "docx"
    assert info.book_language == "en-GB"
    assert project.load_pipeline().output.format == "docx"


async def test_pdf_is_converted_to_epub_at_import(
    store: ProjectStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.install(monkeypatch)
    source = fake_docling.write_fake_pdf(tmp_path / "Keeper.pdf")
    progress: list[tuple[int, int]] = []

    project = await store.create_project(
        source, "de", progress=lambda done, total: progress.append((done, total))
    )

    assert progress == [(2, 4), (4, 4)]
    assert project.slug == "the-lighthouse-keeper"
    assert project.paths.source.name == "source.epub"
    info = await project.repo.project_info()
    assert info.source_format == "epub"
    assert info.original_filename == "Keeper.pdf"
    assert info.book_language is None
    assert info.source_sha256 == hashlib.sha256(source.read_bytes()).hexdigest()
    assert project.load_pipeline().output.format == "epub"
    documents = await project.repo.documents()
    assert len(documents) == 3  # two chapters and the navigation document

    matches = await store.find_by_source(source, "de")
    assert [m.info.slug for m in matches] == ["the-lighthouse-keeper"]


async def test_without_docling_the_built_in_reader_converts_the_pdf(
    store: ProjectStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.remove(monkeypatch)
    source = build_sample_pdf(tmp_path / "Keeper.pdf")
    progress: list[tuple[int, int]] = []

    project = await store.create_project(
        source, "de", progress=lambda done, total: progress.append((done, total))
    )

    assert progress == [(4, 4)]
    assert project.slug == "the-lighthouse-keeper"
    assert project.paths.source.name == "source.epub"
    info = await project.repo.project_info()
    assert info.source_format == "epub"
    assert info.original_filename == "Keeper.pdf"
    documents = await project.repo.documents()
    assert len(documents) == 3  # two chapters and the navigation document
    with zipfile.ZipFile(project.paths.source) as archive:
        assert "EPUB/images/image-0001.png" in archive.namelist()


@pytest.mark.parametrize("forced_docling", [False, True])
async def test_a_pdf_that_cannot_be_read_leaves_nothing_behind(
    store: ProjectStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    data_dir: Path,
    forced_docling: bool,
) -> None:
    if forced_docling:
        fake_docling.force_docling_without_the_extra(monkeypatch)
    else:
        fake_docling.remove(monkeypatch)

    with pytest.raises(MissingExtraError if forced_docling else InvalidBookError):
        await store.create_project(fake_docling.write_fake_pdf(tmp_path / "a.pdf"), "de")

    assert [p.name for p in (data_dir / "projects").iterdir()] == []
