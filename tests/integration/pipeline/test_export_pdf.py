"""``export(project, "pdf")`` (E16-8): every source format becomes a PDF made from the
translated EPUB, named and titled like the other exports, read back with pypdf."""

from __future__ import annotations

import io
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pypdf
import pytest
from PIL import Image

from openbooktranslation.formats.pdf_export import PdfRenderError
from openbooktranslation.pipeline.config import save_config
from openbooktranslation.pipeline.stages import rebuild
from openbooktranslation.pipeline.stages.metadata import export_metadata
from openbooktranslation.pipeline.stages.rebuild import (
    ExportReport,
    export,
    output_path,
    remove_cover,
    set_cover,
)
from openbooktranslation.storage.project import Project, ProjectStore
from tests.helpers import fake_docling
from tests.helpers.books import TEXTS, build_epub, fables_with_cover
from tests.helpers.docx import build_sample_docx

PREFIX = "[pt-BR] "


async def translate_all(project: Project, skip: int = 0) -> None:
    """Translate every block but the first ``skip`` ones (they stay pending)."""
    repo = project.repo
    blocks = [b for d in await repo.documents() for b in await repo.blocks(d.idx)][skip:]
    job = await repo.create_job({})
    await repo.mark_in_progress([b.id for b in blocks], job.id)
    await repo.save_translations({b.id: PREFIX + b.source for b in blocks}, "fake", "m", job.id)


def png(size: tuple[int, int] = (300, 450), colour: tuple[int, int, int] = (20, 90, 40)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, format="PNG")
    return out.getvalue()


def read_pdf(path: Path) -> pypdf.PdfReader:
    data = path.read_bytes()
    assert data.startswith(b"%PDF-")
    return pypdf.PdfReader(io.BytesIO(data))


def pdf_text(reader: pypdf.PdfReader) -> str:
    return re.sub(r"\s+", " ", " ".join(page.extract_text() for page in reader.pages))


def outline(reader: pypdf.PdfReader) -> list[str]:
    titles: list[str] = []

    def walk(items: list[Any]) -> None:
        for item in items:
            if isinstance(item, list):
                walk(item)  # type: ignore[arg-type]
            else:
                titles.append(item.title)

    walk(reader.outline)  # type: ignore[arg-type]
    return titles


def leftovers(project: Project) -> list[str]:
    return sorted(p.name for p in project.paths.output_dir.iterdir() if p.name.startswith("."))


# ---------------------------------------------------------------- every source format

ProjectFactory = Callable[[ProjectStore, Path, pytest.MonkeyPatch], Awaitable[Project]]


async def epub3(store: ProjectStore, tmp_path: Path, _mp: pytest.MonkeyPatch) -> Project:
    return await store.create_project(
        build_epub("public-domain-short", tmp_path / "in" / "Fables.epub"), "pt-BR"
    )


async def epub2(store: ProjectStore, tmp_path: Path, _mp: pytest.MonkeyPatch) -> Project:
    return await store.create_project(
        build_epub("minimal-epub2-ncx", tmp_path / "in" / "Old.epub"), "pt-BR"
    )


async def markdown(store: ProjectStore, _tmp: Path, _mp: pytest.MonkeyPatch) -> Project:
    return await store.create_project(TEXTS / "book.md", "pt-BR")


async def text(store: ProjectStore, _tmp: Path, _mp: pytest.MonkeyPatch) -> Project:
    return await store.create_project(TEXTS / "chapters.txt", "pt-BR")


async def word(store: ProjectStore, tmp_path: Path, _mp: pytest.MonkeyPatch) -> Project:
    return await store.create_project(build_sample_docx(tmp_path / "in" / "Garden.docx"), "pt-BR")


async def pdf_book(store: ProjectStore, tmp_path: Path, mp: pytest.MonkeyPatch) -> Project:
    fake_docling.install(mp)
    return await store.create_project(
        fake_docling.write_fake_pdf(tmp_path / "in" / "Keeper.pdf"), "pt-BR"
    )


COVERS = {  # Fables' cover is SVG (the EPUB export finds it too); the others have none
    "epub3": "found",
    "epub2": "none",
    "md": "none",
    "txt": "none",
    "docx": "none",
    "pdf": "none",
}
SOURCES: dict[str, ProjectFactory] = {
    "epub3": epub3,
    "epub2": epub2,
    "md": markdown,
    "txt": text,
    "docx": word,
    "pdf": pdf_book,
}


def counts(report: ExportReport) -> tuple[Any, ...]:
    return (
        report.total,
        report.translated,
        report.untranslated,
        report.failed,
        report.edited,
        report.invalid,
    )


@pytest.mark.parametrize("source", list(SOURCES))
async def test_every_source_format_exports_as_pdf(
    store: ProjectStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    project = await SOURCES[source](store, tmp_path, monkeypatch)
    await translate_all(project, skip=1)
    info = await project.repo.project_info()
    metadata = await export_metadata(project, "pt-BR")
    own_format = (await project.repo.project_info()).source_format

    report = await export(project, "pdf")
    reference = await export(project, own_format)  # type: ignore[arg-type]

    assert report.format == "pdf"
    assert report.path == output_path(project, "pdf", metadata)
    assert report.path.name == f"{report.path.stem}.pdf"
    assert report.path.stem == reference.path.stem
    assert counts(report) == counts(reference)
    assert report.untranslated == 1
    assert report.pages is None
    assert report.cover == COVERS[source]
    if source == "epub3":
        assert reference.cover == report.cover
    reader = read_pdf(report.path)
    assert reader.metadata is not None
    assert reader.metadata.title == metadata.title == info.title
    assert (reader.metadata.author or "") == ", ".join(metadata.authors)  # none: no /Author
    assert len(reader.pages) > 1  # more than the title page
    assert PREFIX.strip() in pdf_text(reader)
    titles = outline(reader)
    assert titles
    assert all(title.startswith(PREFIX.strip()) for title in titles[1:])
    assert leftovers(project) == []


async def test_a_translated_title_names_and_titles_the_pdf(epub_project: Project) -> None:
    await epub_project.repo.save_book_metadata(
        "pt-BR", "Três Fábulas de Esopo", ["Esopo", "Outro"], origin="user", mode="replace"
    )

    report = await export(epub_project, "pdf")

    assert report.path.name == "Três Fábulas de Esopo - Esopo, Outro.pdf"
    reader = read_pdf(report.path)
    assert reader.metadata is not None
    assert reader.metadata.title == "Três Fábulas de Esopo"
    assert reader.metadata.author == "Esopo, Outro"
    assert reader.pages[0].extract_text() == ""  # the book's SVG cover
    assert "Três Fábulas de Esopo" in reader.pages[1].extract_text()


# ---------------------------------------------------------------- cover


async def test_the_users_cover_replaces_the_books_own_until_it_is_removed(
    store: ProjectStore, tmp_path: Path
) -> None:
    epub = build_epub(
        "public-domain-short", tmp_path / "in" / "Fables.epub", fables_with_cover(png())
    )
    project = await store.create_project(epub, "pt-BR")

    found = await export(project, "pdf")
    assert found.cover == "found"
    # the fixture's title page still points at the SVG cover it replaced: a warning, no failure
    assert found.warnings == ["OEBPS/title.xhtml: the image OEBPS/cover.svg is missing; left out"]

    set_cover(project, png((400, 600), (200, 30, 30)))
    custom = await export(project, "pdf")
    assert custom.cover == "custom"
    first_page = read_pdf(custom.path).pages[0]
    assert first_page.extract_text().strip() == ""  # the cover image, alone on its page
    assert list(first_page.images)

    assert remove_cover(project)  # `obt export --no-cover`, `DELETE /cover`
    assert (await export(project, "pdf")).cover == "found"


async def test_a_book_without_a_cover_gets_none_and_starts_with_its_title_page(
    md_project: Project,
) -> None:
    report = await export(md_project, "pdf")

    assert report.cover == "none"
    first_page = read_pdf(report.path).pages[0]
    assert "One" in first_page.extract_text()  # the book's title


# ---------------------------------------------------------------- options


def configure_pdf(project: Project, **pdf: Any) -> None:
    config = project.load_pipeline()
    data = config.model_dump()
    data["output"]["pdf"] = pdf
    data["output"]["format"] = "pdf"
    save_config(project.paths.pipeline, config.model_validate(data))


async def test_page_size_and_contents_come_from_pipeline_yaml(epub_project: Project) -> None:
    default = read_pdf((await export(epub_project, "pdf")).path)
    assert round(float(default.pages[0].mediabox.width)) == 420  # A5: 148 mm

    configure_pdf(epub_project, page_size="a4", toc=True)
    report = await export(epub_project)  # the default format is now pdf
    assert report.format == "pdf"
    with_contents = read_pdf(report.path)
    assert round(float(with_contents.pages[0].mediabox.width)) == 595  # A4: 210 mm
    # the contents come after the cover and the title page
    assert "I. The Fox and the Grapes" in with_contents.pages[2].extract_text()

    configure_pdf(epub_project, page_size="a4", toc=False)
    without = read_pdf((await export(epub_project)).path)
    assert len(without.pages) == len(with_contents.pages) - 1


async def test_production_options_use_the_systems_fonts(
    epub_project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []
    real = rebuild.render_pdf

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(rebuild, "render_pdf", spy)

    await export(epub_project, "pdf")

    (kwargs,) = seen
    assert kwargs["options"].system_fonts is True
    assert kwargs["language"] == "pt-BR"
    assert kwargs["cover"] is None


# ---------------------------------------------------------------- failures


async def test_a_render_failure_leaves_no_temporary_files(
    epub_project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = await export(epub_project, "pdf")
    before = previous.path.read_bytes()
    intermediates: list[Path] = []

    def broken(epub: Path, out: Path, **_kwargs: Any) -> Any:
        intermediates.append(epub)
        assert epub.is_file()
        assert epub.name.startswith(".")
        assert epub.name.endswith(".epub.tmp")
        out.write_bytes(b"%PDF-half")
        raise PdfRenderError("Typst could not render the PDF: boom")

    monkeypatch.setattr(rebuild, "render_pdf", broken)

    with pytest.raises(PdfRenderError, match="boom"):
        await export(epub_project, "pdf")

    assert intermediates
    assert not intermediates[0].exists()
    assert leftovers(epub_project) == []
    assert previous.path.read_bytes() == before  # the last good PDF is kept


async def test_the_intermediate_epub_is_deleted_after_a_success(
    md_project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Path] = []
    real = rebuild.render_pdf

    def spy(epub: Path, out: Path, **kwargs: Any) -> Any:
        seen.append(epub)
        return real(epub, out, **kwargs)

    monkeypatch.setattr(rebuild, "render_pdf", spy)

    report = await export(md_project, "pdf")

    assert report.path.is_file()
    assert seen
    assert not seen[0].exists()
    assert sorted(p.name for p in md_project.paths.output_dir.iterdir()) == [report.path.name]
