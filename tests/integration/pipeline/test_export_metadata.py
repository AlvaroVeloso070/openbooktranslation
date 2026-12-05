"""The translated title and authors (E16) in exports: inside the files and in their names."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import docx
import pytest
from PIL import Image

from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.pipeline.config import PipelineConfig, save_config
from openbooktranslation.pipeline.stages import rebuild
from openbooktranslation.pipeline.stages.metadata import ExportMetadata, export_metadata
from openbooktranslation.pipeline.stages.rebuild import (
    MIN_NAME_CHARS,
    export,
    export_file_stem,
    name_budget,
    output_path,
    set_cover,
)
from openbooktranslation.storage.project import Project, ProjectStore
from tests.helpers.docx import build_sample_docx

TITLE = "Três Fábulas de Esopo"


async def store_title(project: Project, title: str = TITLE, authors: list[str] | None = None):
    record = await project.repo.save_book_metadata(
        project.load_pipeline().target_language,
        title,
        ["Esopo"] if authors is None else authors,
        origin="user",
        mode="replace",
    )
    assert record is not None
    return record


def read(path: Path, name: str) -> str:
    with zipfile.ZipFile(path) as archive:
        return archive.read(name).decode()


def names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        return archive.namelist()


async def test_export_metadata_is_the_original_without_a_row(epub_project: Project) -> None:
    metadata = await export_metadata(epub_project, "pt-BR")

    assert metadata == ExportMetadata(
        title="Three Fables of Aesop", authors=("Aesop",), translated=False
    )
    assert export_file_stem(epub_project, metadata) == "Three Fables of Aesop - Aesop"


async def test_export_metadata_is_the_stored_row(epub_project: Project) -> None:
    record = await store_title(epub_project)

    metadata = await export_metadata(epub_project, "pt-BR")

    assert metadata == ExportMetadata(
        title=TITLE,
        authors=("Esopo",),
        translated=True,
        origin="user",
        updated_at=record.updated_at,
    )
    assert (await export_metadata(epub_project, "de")).translated is False


def jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (500, 800), (40, 90, 160)).save(out, format="JPEG")
    return out.getvalue()


async def test_an_epub_gets_the_title_before_the_e_reader_pass(epub_project: Project) -> None:
    await store_title(epub_project)
    set_cover(epub_project, jpeg())

    report = await export(epub_project)

    assert report.path.name == "Três Fábulas de Esopo - Esopo.epub"
    assert report.cover == "custom"  # optimized, with a cover page
    book = read_epub(report.path)
    assert (book.title, book.authors) == (TITLE, ["Esopo"])
    assert "<docTitle><text>Três Fábulas de Esopo</text></docTitle>" in read(
        report.path, "OEBPS/toc.ncx"
    )
    cover_page = read(report.path, "OEBPS/obt-cover.xhtml")  # made by the e-reader pass
    assert f"<title>{TITLE}</title>" in cover_page
    assert "Three Fables" not in read(report.path, "OEBPS/content.opf").split("<dc:source")[0]


async def test_a_bilingual_epub_gets_the_translated_title(epub_project: Project) -> None:
    await store_title(epub_project)

    report = await export(epub_project, "bilingual-epub")

    assert report.path.name == "Três Fábulas de Esopo - Esopo.bilingual.epub"
    book = read_epub(report.path)
    assert (book.title, book.authors) == (TITLE, ["Esopo"])


async def test_the_title_goes_in_even_without_the_e_reader_pass(epub_project: Project) -> None:
    data = epub_project.load_pipeline().model_dump()
    data["output"]["ereader"]["enabled"] = False
    save_config(epub_project.paths.pipeline, PipelineConfig.model_validate(data))
    await store_title(epub_project)

    report = await export(epub_project)

    assert report.cover is None
    assert read_epub(report.path).title == TITLE
    assert not list(report.path.parent.glob(".*.tmp"))


async def test_without_a_row_the_metadata_writers_are_not_used(
    epub_project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("no translated title: nothing to write")

    monkeypatch.setattr(rebuild, "set_epub_metadata", refuse)
    monkeypatch.setattr(rebuild, "set_docx_metadata", refuse)

    report = await export(epub_project)

    assert report.path.name == "Three Fables of Aesop - Aesop.epub"
    assert read_epub(report.path).title == "Three Fables of Aesop"


async def test_a_failed_metadata_write_leaves_no_file(
    epub_project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    await store_title(epub_project)

    def broken(source: Path, out: Path, **_kwargs: Any) -> None:
        out.write_bytes(b"half")
        raise OSError("disk full")

    monkeypatch.setattr(rebuild, "set_epub_metadata", broken)

    with pytest.raises(OSError, match="disk full"):
        await export(epub_project)

    output = epub_project.paths.output_dir
    assert list(output.iterdir()) == []


async def test_a_docx_gets_the_title_in_its_core_properties(data_dir: Path, tmp_path: Path) -> None:
    project = await ProjectStore(data_dir).create_project(
        build_sample_docx(tmp_path / "Garden.docx"), "pt-BR"
    )
    await store_title(project, "O Caderno do Jardim", ["Um Jardineiro", "Outra Pessoa"])

    report = await export(project, "docx")

    assert report.path.name == "O Caderno do Jardim - Um Jardineiro, Outra Pessoa.docx"
    core = docx.Document(str(report.path)).core_properties
    assert (core.title, core.author) == ("O Caderno do Jardim", "Um Jardineiro; Outra Pessoa")
    assert core.language == "pt-BR"
    as_epub = await export(project, "epub")
    assert read_epub(as_epub.path).title == "O Caderno do Jardim"
    assert "EPUB/obt-toc.ncx" in names(as_epub.path)
    assert "<text>O Caderno do Jardim</text>" in read(as_epub.path, "EPUB/obt-toc.ncx")


async def test_text_formats_only_get_the_new_name(md_project: Project) -> None:
    before = await export(md_project)
    await store_title(md_project, "Um e Dois", [])

    after = await export(md_project)

    assert (before.path.name, after.path.name) == ("One.md", "Um e Dois.md")
    assert after.path.read_bytes() == before.path.read_bytes()


async def test_long_names_fit_the_path_budget(epub_project: Project) -> None:
    await store_title(epub_project, "Uma História " * 30, ["Esopo"])

    report = await export(epub_project)

    budget = name_budget(epub_project.paths.output_dir)
    assert MIN_NAME_CHARS <= budget <= 150
    assert len(report.path.stem) <= budget
    assert report.path.name.endswith(" - Esopo.epub")
    metadata = await export_metadata(epub_project, "pt-BR")
    assert report.path == output_path(epub_project, "epub", metadata)


def test_the_name_budget_depends_on_the_folder() -> None:
    assert name_budget(Path("/d")) == 150
    folder = Path("/" + "x" * 120)
    budget = name_budget(folder)
    assert 40 < budget < 150
    # The longest temporary file of an export still fits Windows' 260-character limit.
    name = "s" * budget + ".bilingual.epub"
    longest = folder / f".{name}.0123456789ab.meta.tmp"
    assert len(str(longest)) == 259
    assert name_budget(Path("/" + "x" * 400)) == MIN_NAME_CHARS
