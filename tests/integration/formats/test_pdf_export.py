"""PDF export end to end (E16-8): EPUB (from any source format) → Typst → PDF, read back
with pypdf."""

from __future__ import annotations

import io
import logging
import re
from pathlib import Path
from typing import Any

import pypdf
import pytest
import typst
from PIL import Image

import openbooktranslation.formats.pdf_export as pdf_export
from openbooktranslation.formats.base import read_book, write_book_as_epub
from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.formats.pdf_export import (
    PdfOptions,
    PdfRenderError,
    PdfReport,
    render_pdf,
)
from tests.helpers.books import EPUB_TREES, TEXTS, build_epub
from tests.helpers.docx import build_sample_docx

FAST = PdfOptions(system_fonts=False)

HEADINGS = {
    "minimal-epub3": ["Chapter One", "Chapter Two"],
    "minimal-epub2-ncx": ["The First Chapter", "The Second Chapter"],
    "inline-heavy": ["The Inline Chapter", "Notes"],
    "public-domain-short": [
        "Three Fables of Aesop",
        "I. The Fox and the Grapes",
        "II. The Tortoise and the Hare",
        "III. The Boy Who Cried Wolf",
    ],
}
BODY = {
    "minimal-epub3": "Chapter One",
    "minimal-epub2-ncx": "The First Chapter",
    "inline-heavy": "Text directly in a div.",
    "public-domain-short": "Slow and steady wins the race.",
}


def render(epub: Path, out: Path, **kwargs: Any) -> tuple[pypdf.PdfReader, PdfReport]:
    args: dict[str, Any] = {
        "language": "pt-BR",
        "title": "Três Fábulas de Esopo",
        "authors": ["Esopo", "Outro Autor"],
        "cover": None,
        "options": FAST,
    }
    args.update(kwargs)
    report = render_pdf(epub, out, **args)
    data = out.read_bytes()
    assert data.startswith(b"%PDF-")
    return pypdf.PdfReader(io.BytesIO(data)), report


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


def text(reader: pypdf.PdfReader, page: int | None = None) -> str:
    pages = reader.pages if page is None else [reader.pages[page]]
    return re.sub(r"\s+", " ", " ".join(p.extract_text() for p in pages))


def png(size: tuple[int, int] = (300, 450)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (120, 40, 40)).save(out, format="PNG")
    return out.getvalue()


@pytest.mark.parametrize("tree", EPUB_TREES)
def test_fixture_books_become_pdfs(tmp_path: Path, tree: str) -> None:
    epub = build_epub(tree, tmp_path / "in.epub")

    reader, report = render(epub, tmp_path / "out" / "book.pdf")

    assert reader.metadata is not None
    assert reader.metadata.title == "Três Fábulas de Esopo"
    assert reader.metadata.author == "Esopo, Outro Autor"
    assert outline(reader) == HEADINGS[tree]
    assert BODY[tree] in text(reader)
    assert report.cover == "none"


def test_the_first_page_is_the_title_page_without_a_cover(tmp_path: Path) -> None:
    epub = build_epub("minimal-epub3", tmp_path / "in.epub")

    reader, _ = render(epub, tmp_path / "book.pdf")

    assert text(reader, 0) == "Três Fábulas de Esopo Esopo, Outro Autor"
    assert not reader.pages[0].images


def test_a_chosen_cover_is_the_first_page(tmp_path: Path) -> None:
    epub = build_epub("public-domain-short", tmp_path / "in.epub")

    reader, report = render(epub, tmp_path / "book.pdf", cover=png())

    assert report.cover == "custom"
    assert len(reader.pages[0].images) == 1
    assert text(reader, 0).strip() == ""
    assert "Três Fábulas de Esopo" in text(reader, 1)


def test_page_size_and_table_of_contents(tmp_path: Path) -> None:
    epub = build_epub("public-domain-short", tmp_path / "in.epub")

    a4, _ = render(
        epub, tmp_path / "a4.pdf", options=PdfOptions(page_size="a4", system_fonts=False)
    )
    letter, _ = render(
        epub, tmp_path / "l.pdf", options=PdfOptions("us-letter", toc=False, system_fonts=False)
    )

    box = a4.pages[0].mediabox
    assert (round(float(box.width)), round(float(box.height))) == (595, 842)
    box = letter.pages[0].mediabox
    assert (round(float(box.width)), round(float(box.height))) == (612, 792)
    assert "I. The Fox and the Grapes" in text(a4, 1)  # the table of contents
    assert len(letter.pages) == len(a4.pages) - 1


def test_translated_text_reaches_the_pdf(tmp_path: Path) -> None:
    source = build_epub("minimal-epub3", tmp_path / "in.epub")
    book = read_epub(source)
    heading = next(b for b in book.iter_blocks() if b.source == "Chapter One")
    translated = tmp_path / "pt.epub"

    write_book_as_epub(source, book, {heading.id: "Capítulo Um"}, translated, "pt-BR")
    reader, _ = render(translated, tmp_path / "book.pdf")

    assert outline(reader) == ["Capítulo Um", "Chapter Two"]


def source_books(tmp_path: Path) -> dict[str, Path]:
    return {
        "md": TEXTS / "book.md",
        "txt": TEXTS / "chapters.txt",
        "docx": build_sample_docx(tmp_path / "garden.docx"),
    }


@pytest.mark.parametrize(
    ("kind", "headings", "phrase"),
    [
        ("md", ["The Garden Book", "Planting", "Harvest"], "Plant the seeds in early spring"),
        ("txt", ["CHAPTER I", "Chapter II"], "Marta packed her bag"),
        ("docx", ["Spring", "Summer"], "seeds go in when the soil"),
    ],
)
def test_other_formats_go_through_an_epub(
    tmp_path: Path, kind: str, headings: list[str], phrase: str
) -> None:
    path = source_books(tmp_path)[kind]
    book = read_book(path)
    epub = tmp_path / "book.epub"

    write_book_as_epub(path, book, {}, epub, "pt-BR")
    reader, _ = render(epub, tmp_path / "book.pdf")

    titles = outline(reader)
    assert all(any(t.startswith(h) for t in titles) for h in headings), titles
    assert phrase in text(reader)


def test_right_to_left_text_compiles(tmp_path: Path) -> None:
    epub = build_epub("minimal-epub3", tmp_path / "in.epub")

    reader, _ = render(epub, tmp_path / "ar.pdf", language="ar", title="كتاب", authors=["مؤلف"])

    assert reader.metadata is not None
    assert reader.metadata.title == "كتاب"


def test_a_broken_image_becomes_a_warning(tmp_path: Path) -> None:
    epub = build_epub("inline-heavy", tmp_path / "in.epub", {"EPUB/images/dot.svg": b"<svg"})

    reader, report = render(epub, tmp_path / "book.pdf")

    assert "Text directly in a div." in text(reader)
    assert any("the image EPUB/images/dot.svg was left out" in w for w in report.warnings)


# ---------------------------------------------------------------- Typst failures


class FailingCompiler:
    error: Exception = RuntimeError("boom")
    result: object = None

    def __init__(self, **_kwargs: object) -> None:
        pass

    def compile_with_warnings(self, **_kwargs: object) -> tuple[object, list[object]]:
        if self.result is None:
            raise self.error
        return self.result, []


@pytest.mark.parametrize(
    ("error", "result", "message"),
    [
        (typst.TypstError("unknown variable: x", "diag"), None, "unknown variable: x"),
        (RuntimeError("failed to compile"), None, "failed to compile"),
        (None, [b"page1", b"page2"], "did not return a PDF"),
    ],
)
def test_typst_failures_raise_pdf_render_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception | None,
    result: object,
    message: str,
) -> None:
    epub = build_epub("minimal-epub3", tmp_path / "in.epub")
    monkeypatch.setattr(FailingCompiler, "error", error)
    monkeypatch.setattr(FailingCompiler, "result", result)
    monkeypatch.setattr(pdf_export.typst, "Compiler", FailingCompiler)

    with pytest.raises(PdfRenderError, match=message):
        render_pdf(
            epub,
            tmp_path / "book.pdf",
            language="en",
            title="T",
            authors=[],
            cover=None,
            options=FAST,
        )
    assert not (tmp_path / "book.pdf").exists()


def test_typst_errors_carry_typst_message(tmp_path: Path) -> None:
    main = tmp_path / "main.typ"
    main.write_text('#panic("stop here")', encoding="utf-8")

    with pytest.raises(PdfRenderError, match="stop here"):
        pdf_export._compile(main, tmp_path, system_fonts=False)  # pyright: ignore[reportPrivateUsage]


def test_typst_cannot_read_outside_the_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    main = root / "main.typ"
    main.write_text('#read("../secret.txt")', encoding="utf-8")

    with pytest.raises(PdfRenderError, match="escape the project root"):
        pdf_export._compile(main, root, system_fonts=False)  # pyright: ignore[reportPrivateUsage]


def test_typst_warnings_are_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    main = tmp_path / "main.typ"
    main.write_text('#set text(font: "No Such Font Family")\nHello', encoding="utf-8")

    with caplog.at_level(logging.INFO, logger="openbooktranslation.formats.pdf_export"):
        pdf = pdf_export._compile(main, tmp_path, system_fonts=False)  # pyright: ignore[reportPrivateUsage]

    assert pdf.startswith(b"%PDF-")
    assert any("typst: unknown font family" in r.getMessage() for r in caplog.records)
