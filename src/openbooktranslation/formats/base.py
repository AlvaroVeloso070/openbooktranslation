"""Reader and writer protocols, shared options and the format registry.

A *reader* turns a file into a :class:`~openbooktranslation.model.Book`. A *writer* takes the
original file, the ``Book`` read from it and a ``{block_id: translated text}`` mapping, and
produces a translated copy of the file. Formats register a :class:`BookFormatHandler`; the
built-in ones (EPUB, TXT, Markdown) are registered on first use.
"""

from __future__ import annotations

import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from openbooktranslation.formats.errors import UnsupportedBookError
from openbooktranslation.model import Book

DEFAULT_SKIP_TAGS = ("script", "style", "pre", "code", "math", "svg")
DEFAULT_CHAPTER_PATTERNS = (r"^(chapter|capítulo|chapitre|kapitel)\b", r"^#+ ")

MiB = 1024 * 1024


class SegmentOptions(BaseModel):
    """How (X)HTML documents are split into blocks (architecture §3)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    skip_tags: tuple[str, ...] = DEFAULT_SKIP_TAGS
    """Local names of elements whose content is never translated."""
    skip_selectors: tuple[str, ...] = ()
    """Extra CSS selectors for elements to skip (e.g. ``"span.latin"``, ``"div.poem"``)."""


class ArchiveLimits(BaseModel):
    """Limits that protect against zip bombs and absurd inputs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_entries: int = Field(default=10_000, ge=1)
    max_entry_bytes: int = Field(default=256 * MiB, ge=1)
    """Largest uncompressed size of a single entry."""
    max_total_bytes: int = Field(default=1024 * MiB, ge=1)
    """Largest total uncompressed size of the archive."""


class FormatOptions(BaseModel):
    """Options for every reader and writer; each format uses the fields it needs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    segmentation: SegmentOptions = SegmentOptions()
    limits: ArchiveLimits = ArchiveLimits()
    chapter_patterns: tuple[str, ...] = DEFAULT_CHAPTER_PATTERNS
    """TXT only: regular expressions (case-insensitive) for lines that start a chapter."""


class WriteReport(BaseModel):
    """What a writer did."""

    model_config = ConfigDict(extra="forbid")

    untranslated: list[str] = Field(default_factory=list[str])
    """Block ids without a translation; they keep the source text."""
    invalid: list[str] = Field(default_factory=list[str])
    """Block ids whose translation failed placeholder validation; they keep the source text."""
    rewritten: list[str] = Field(default_factory=list[str])
    """Files (archive entries) that were rewritten."""


class BookReader(Protocol):
    def __call__(self, path: Path, options: FormatOptions | None = None) -> Book: ...


class BookWriter(Protocol):
    def __call__(
        self,
        source_path: Path,
        book: Book,
        translations: Mapping[str, str],
        out_path: Path,
        target_language: str,
        options: FormatOptions | None = None,
    ) -> WriteReport: ...


@dataclass(frozen=True)
class BookFormatHandler:
    id: str
    extensions: tuple[str, ...]
    reader: BookReader
    writer: BookWriter


_REGISTRY: dict[str, BookFormatHandler] = {}


def register_format(handler: BookFormatHandler) -> None:
    """Register (or replace) the handler for ``handler.id``."""
    _REGISTRY[handler.id] = handler


def _ensure_builtin() -> None:
    if {"epub", "txt", "md"} <= _REGISTRY.keys():
        return
    from openbooktranslation.formats.epub.reader import read_epub
    from openbooktranslation.formats.epub.writer import write_epub
    from openbooktranslation.formats.text import read_md, read_txt, write_md, write_txt

    register_format(BookFormatHandler("epub", (".epub",), read_epub, write_epub))
    register_format(BookFormatHandler("txt", (".txt",), read_txt, write_txt))
    register_format(BookFormatHandler("md", (".md", ".markdown"), read_md, write_md))


def get_format(format_id: str) -> BookFormatHandler:
    _ensure_builtin()
    try:
        return _REGISTRY[format_id]
    except KeyError:
        raise UnsupportedBookError("format", f"no handler for {format_id!r}") from None


def available_formats() -> list[str]:
    _ensure_builtin()
    return sorted(_REGISTRY)


def _is_epub_zip(path: Path) -> bool:
    if not zipfile.is_zipfile(path):
        return False
    with zipfile.ZipFile(path) as archive:
        try:
            return archive.read("mimetype").strip() == b"application/epub+zip"
        except KeyError:
            return False


def detect_format(path: Path) -> str:
    """Detect a book's format from its extension, then from its content (magic)."""
    _ensure_builtin()
    suffix = path.suffix.lower()
    for handler in _REGISTRY.values():
        if suffix in handler.extensions:
            return handler.id
    if _is_epub_zip(path):
        return "epub"
    raise UnsupportedBookError("format", f"cannot detect the format of {path.name}")


def read_book(
    path: Path, options: FormatOptions | None = None, *, format_id: str | None = None
) -> Book:
    """Read a book with the handler for its (detected) format."""
    handler = get_format(format_id or detect_format(path))
    return handler.reader(path, options)


def write_book(
    source_path: Path,
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str,
    options: FormatOptions | None = None,
) -> WriteReport:
    """Write a translated copy of ``source_path`` with the handler for ``book.format``."""
    handler = get_format(book.format)
    return handler.writer(source_path, book, translations, out_path, target_language, options)
