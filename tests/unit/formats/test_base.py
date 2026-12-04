"""Format registry, detection and dispatch."""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from pathlib import Path

import pytest

from openbooktranslation.formats import base
from openbooktranslation.formats.base import (
    BookFormatHandler,
    FormatOptions,
    WriteReport,
    available_formats,
    detect_format,
    get_format,
    read_book,
    register_format,
    write_book,
)
from openbooktranslation.formats.errors import UnsupportedBookError
from openbooktranslation.model import Book
from tests.helpers.books import TEXTS, build_epub


def test_builtin_formats_are_available() -> None:
    assert {"epub", "txt", "md"} <= set(available_formats())
    assert get_format("md").extensions == (".md", ".markdown")


@pytest.mark.parametrize(
    ("name", "expected"),
    [("book.EPUB", "epub"), ("a.txt", "txt"), ("notes.md", "md"), ("x.markdown", "md")],
)
def test_detect_format_by_extension(tmp_path: Path, name: str, expected: str) -> None:
    path = tmp_path / name
    path.write_bytes(b"")

    assert detect_format(path) == expected


def test_detect_format_by_magic(tmp_path: Path) -> None:
    path = build_epub("minimal-epub3", tmp_path / "download.bin")

    assert detect_format(path) == "epub"


@pytest.mark.parametrize("content", [b"not a zip", None])
def test_detect_format_rejects_unknown(tmp_path: Path, content: bytes | None) -> None:
    path = tmp_path / "file.bin"
    if content is None:  # a zip without the EPUB mimetype
        build_epub("minimal-epub3", path, {"mimetype": None})
    else:
        path.write_bytes(content)

    with pytest.raises(UnsupportedBookError) as info:
        detect_format(path)

    assert info.value.reason == "format"


def test_get_format_unknown() -> None:
    with pytest.raises(UnsupportedBookError, match="no handler for 'pdf'"):
        get_format("pdf")


def test_read_and_write_book_dispatch(tmp_path: Path) -> None:
    source = tmp_path / "plain.txt"
    shutil.copy(TEXTS / "plain.txt", source)

    book = read_book(source)
    report = write_book(source, book, {}, tmp_path / "out.txt", "pt-BR")

    assert book.format == "txt"
    assert report.untranslated == [b.id for b in book.iter_blocks()]
    assert (tmp_path / "out.txt").read_bytes() == source.read_bytes()


def test_register_custom_format(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base, "_REGISTRY", {})  # restored after the test

    def reader(path: Path, options: FormatOptions | None = None) -> Book:
        return Book(format="pdf", title=path.stem)

    def writer(
        source_path: Path,
        book: Book,
        translations: Mapping[str, str],
        out_path: Path,
        target_language: str,
        options: FormatOptions | None = None,
    ) -> WriteReport:
        return WriteReport(rewritten=[out_path.name])

    register_format(BookFormatHandler("pdf", (".pdf",), reader, writer))
    path = tmp_path / "scan.pdf"
    path.write_bytes(b"%PDF")

    book = read_book(path)

    assert book.title == "scan"
    assert write_book(path, book, {}, tmp_path / "o.pdf", "fr").rewritten == ["o.pdf"]
