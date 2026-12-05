"""Exports of DOCX and PDF books (E08) in the output formats added by E07 (bilingual EPUB)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from openbooktranslation.pipeline.stages.rebuild import ExportError, export
from openbooktranslation.storage.project import Project, ProjectStore
from tests.helpers import fake_docling
from tests.helpers.docx import build_sample_docx


async def translate_all(project: Project) -> int:
    repo = project.repo
    blocks = [
        block for document in await repo.documents() for block in await repo.blocks(document.idx)
    ]
    job = await repo.create_job({})
    await repo.mark_in_progress([b.id for b in blocks], job.id)
    await repo.save_translations({b.id: "[de] " + b.source for b in blocks}, "fake", "m", job.id)
    return len(blocks)


async def test_a_pdf_book_exports_as_a_bilingual_epub(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.install(monkeypatch)
    project = await ProjectStore(data_dir).create_project(
        fake_docling.write_fake_pdf(tmp_path / "Keeper.pdf"), "de"
    )
    total = await translate_all(project)

    report = await export(project, "bilingual-epub")

    assert report.format == "bilingual-epub"
    assert report.path.name == "The Lighthouse Keeper - Ann Keeper, Bo Lamp.bilingual.epub"
    assert report.translated == total
    with zipfile.ZipFile(report.path) as archive:
        chapters = [
            archive.read(name).decode()
            for name in archive.namelist()
            if name.endswith(".xhtml") and "obt-translation" in archive.read(name).decode()
        ]
    assert chapters
    assert any("[de] " in chapter for chapter in chapters)


async def test_a_docx_book_exports_as_epub_but_not_as_a_bilingual_epub(
    data_dir: Path, tmp_path: Path
) -> None:
    project = await ProjectStore(data_dir).create_project(
        build_sample_docx(tmp_path / "Garden.docx"), "de"
    )
    await translate_all(project)

    epub = await export(project, "epub")
    assert epub.path.name == "The Garden Notebook - A. Gardener.epub"
    assert zipfile.is_zipfile(epub.path)

    with pytest.raises(ExportError, match="valid formats: docx, epub, pdf"):
        await export(project, "bilingual-epub")


async def test_a_docx_book_exported_as_epub_is_optimized(data_dir: Path, tmp_path: Path) -> None:
    project = await ProjectStore(data_dir).create_project(
        build_sample_docx(tmp_path / "Garden.docx"), "de"
    )
    await translate_all(project)

    report = await export(project, "epub")

    assert report.pages
    assert report.cover == "none"
    with zipfile.ZipFile(report.path) as archive:
        names = archive.namelist()
        nav = archive.read("EPUB/nav.xhtml").decode()
    assert "EPUB/obt-toc.ncx" in names
    assert 'epub:type="page-list"' in nav
    assert 'epub:type="landmarks"' in nav
