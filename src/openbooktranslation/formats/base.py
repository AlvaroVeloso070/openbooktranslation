"""Reader and writer protocols, shared options and the format registry.

A *reader* turns a file into a :class:`~openbooktranslation.model.Book`. A *writer* takes the
original file, the ``Book`` read from it and a ``{block_id: translated text}`` mapping, and
produces a translated copy of the file. Formats register a :class:`BookFormatHandler`; the
built-in ones (EPUB, TXT, Markdown, DOCX, PDF) are registered on first use.

A handler may also offer *exporters* (writers for other output formats, e.g. DOCX → EPUB) and
a *converter*: a format that cannot be rewritten (PDF) is converted at import into a format
that can (``import_as``, e.g. EPUB), and the project stores the converted file.
"""

from __future__ import annotations

import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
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


class BookConverter(Protocol):
    def __call__(
        self,
        path: Path,
        out_path: Path,
        options: FormatOptions | None = None,
        progress: Callable[[int, int], None] | None = None,
    ) -> None: ...


@dataclass(frozen=True)
class BookFormatHandler:
    id: str
    extensions: tuple[str, ...]
    reader: BookReader
    writer: BookWriter
    exporters: Mapping[str, BookWriter] = field(default_factory=dict[str, BookWriter])
    """Writers for other output formats, by output format id (e.g. ``{"epub": ...}``)."""
    converter: BookConverter | None = None
    """Converts the file at import into an ``import_as`` file (PDF → EPUB)."""
    import_as: str | None = None


_REGISTRY: dict[str, BookFormatHandler] = {}


def register_format(handler: BookFormatHandler) -> None:
    """Register (or replace) the handler for ``handler.id``."""
    _REGISTRY[handler.id] = handler


_BUILTIN = frozenset({"epub", "txt", "md", "docx", "pdf"})


def _ensure_builtin() -> None:
    if _REGISTRY.keys() >= _BUILTIN:
        return
    from openbooktranslation.formats.docx import read_docx, write_docx, write_docx_as_epub
    from openbooktranslation.formats.epub.reader import read_epub
    from openbooktranslation.formats.epub.writer import write_epub
    from openbooktranslation.formats.pdf import convert_pdf, read_pdf, write_pdf
    from openbooktranslation.formats.text import read_md, read_txt, write_md, write_txt

    builtins = [
        BookFormatHandler("epub", (".epub",), read_epub, write_epub),
        BookFormatHandler("txt", (".txt",), read_txt, write_txt),
        BookFormatHandler("md", (".md", ".markdown"), read_md, write_md),
        BookFormatHandler(
            "docx", (".docx",), read_docx, write_docx, exporters={"epub": write_docx_as_epub}
        ),
        BookFormatHandler(
            "pdf", (".pdf",), read_pdf, write_pdf, converter=convert_pdf, import_as="epub"
        ),
    ]
    for handler in builtins:
        if handler.id not in _REGISTRY:  # a registered handler replaces the built-in one
            register_format(handler)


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


def _is_docx_zip(path: Path) -> bool:
    if not zipfile.is_zipfile(path):
        return False
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
    return "[Content_Types].xml" in names and "word/document.xml" in names


def _is_pdf(path: Path) -> bool:
    with path.open("rb") as handle:
        return handle.read(1024).lstrip().startswith(b"%PDF-")


def detect_format(path: Path) -> str:
    """Detect a book's format from its extension, then from its content (magic)."""
    _ensure_builtin()
    suffix = path.suffix.lower()
    for handler in _REGISTRY.values():
        if suffix in handler.extensions:
            return handler.id
    if _is_epub_zip(path):
        return "epub"
    if _is_docx_zip(path):
        return "docx"
    if _is_pdf(path):
        return "pdf"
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
    *,
    output_format: str | None = None,
) -> WriteReport:
    """Write a translated copy of ``source_path`` with the handler for ``book.format``.

    ``output_format`` (default: the book's format) picks one of the handler's exporters
    instead, e.g. ``"epub"`` for a DOCX book.
    """
    handler = get_format(book.format)
    writer = handler.writer
    if output_format is not None and output_format != book.format:
        exporter = handler.exporters.get(output_format)
        if exporter is None:
            raise UnsupportedBookError(
                "format", f"a {book.format} book cannot be written as {output_format}"
            )
        writer = exporter
    return writer(source_path, book, translations, out_path, target_language, options)


def write_book_as_epub(
    source_path: Path,
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str,
    options: FormatOptions | None = None,
) -> WriteReport:
    """Write the translation of a book of any format as an EPUB (the PDF export's input).

    An EPUB is rewritten in place (its own writer); a format with an ``epub`` exporter (DOCX)
    uses it; any other format (Markdown, plain text) is built into a new EPUB from the model.
    """
    handler = get_format(book.format)
    writer = handler.writer if handler.id == "epub" else handler.exporters.get("epub")
    if writer is not None:
        return writer(source_path, book, translations, out_path, target_language, options)
    from openbooktranslation.formats.epub.builder import build_epub

    return build_epub(book, translations, out_path, target_language)


def output_formats(format_id: str) -> tuple[str, ...]:
    """The formats a book of ``format_id`` can be written as (its own format first)."""
    handler = get_format(format_id)
    if handler.import_as is not None:
        return output_formats(handler.import_as)
    return (handler.id, *handler.exporters)
