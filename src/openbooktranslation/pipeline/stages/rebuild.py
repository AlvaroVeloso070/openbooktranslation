"""The rebuild stage: write the translated book (``obt export``).

The writer of the source's format (or one of its exporters, e.g. DOCX → EPUB) gets the
``Book`` stored at import (:meth:`Repository.book`), the import-time :class:`FormatOptions`
and every ``done`` or ``edited`` translation. Blocks without a translation keep their source
text and are reported.

``bilingual-epub`` (E07) uses :func:`write_bilingual_epub` instead, with the
``output.bilingual`` options.

Files are named after the book's title and authors in the target language (E16, see
:mod:`openbooktranslation.pipeline.stages.metadata`): ``output/<title> - <authors>.<ext>``
(``.bilingual.epub`` for the bilingual EPUB), made safe by
:func:`~openbooktranslation.storage.filenames.export_filename`. When the target language has
a stored title, it also replaces the original title and authors inside EPUB and DOCX files
(before the e-reader pass, so its cover page, navigation and NCX use it); without one, the
files are written exactly as before.

Every EPUB output then goes through the e-reader optimization pass (E11,
:func:`~openbooktranslation.formats.epub.ereader.optimize_epub`) unless
``output.ereader.enabled`` is off: cover, navigation, metadata and page numbers for Kindle and
Kobo. The cover chosen by the user (:func:`set_cover`, stored in the project folder) replaces
the book's own.

``pdf`` (E16) works for every source format: the book is first written as an EPUB
(:func:`~openbooktranslation.formats.base.write_book_as_epub`, into a hidden temporary file
next to the export), which :func:`~openbooktranslation.formats.pdf_export.render_pdf` turns
into a PDF with the ``output.pdf`` options. The PDF gets the export's title and authors (the
translated ones, or the original as a fallback) on its title page and in its metadata, and the
user's cover when there is one (else the book's own). The intermediate EPUB is always deleted.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from openbooktranslation.formats.base import (
    FormatOptions,
    WriteReport,
    write_book,
    write_book_as_epub,
)
from openbooktranslation.formats.docx import set_docx_metadata
from openbooktranslation.formats.epub.bilingual import BilingualOptions, write_bilingual_epub
from openbooktranslation.formats.epub.cover import EXTENSIONS, CoverError, prepare_cover
from openbooktranslation.formats.epub.ereader import (
    CoverStatus,
    EreaderOptions,
    EreaderReport,
    optimize_epub,
)
from openbooktranslation.formats.epub.metadata import set_epub_metadata
from openbooktranslation.formats.pdf_export import (
    PdfOptions,
    PdfRenderError,
    PdfReport,
    render_pdf,
)
from openbooktranslation.model import Book
from openbooktranslation.pipeline.config import (
    BilingualConfig,
    EreaderConfig,
    OutputFormat,
    valid_output_formats,
)
from openbooktranslation.pipeline.stages.metadata import ExportMetadata, export_metadata
from openbooktranslation.storage.filenames import MAX_STEM_CHARS, export_filename, export_stem
from openbooktranslation.storage.paths import COVER_SUFFIXES
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import TranslationStatus

logger = logging.getLogger(__name__)

_EXTENSIONS: dict[str, str] = {
    "epub": "epub",
    "bilingual-epub": "bilingual.epub",
    "md": "md",
    "txt": "txt",
    "docx": "docx",
    "pdf": "pdf",
}
_TRANSLATED = frozenset({TranslationStatus.DONE, TranslationStatus.EDITED})
_EPUB_FORMATS = frozenset({"epub", "bilingual-epub"})


class ExportError(Exception):
    """The book cannot be exported in the requested format."""


class ExportReport(BaseModel):
    """What an export wrote."""

    model_config = ConfigDict(frozen=True)

    path: Path
    format: OutputFormat
    total: int
    """Blocks in the book."""
    translated: int
    """Blocks written with their translation (``done`` or ``edited``, minus ``invalid``)."""
    untranslated: int
    """Blocks without a translation (``pending`` or ``failed``); they keep the source text."""
    failed: int
    """Blocks whose last translation attempt failed (included in ``untranslated``)."""
    edited: int
    """Blocks with a manual edit."""
    invalid: list[str]
    """Blocks whose translation broke placeholders; they keep the source text."""
    pages: int | None = None
    """Page numbers in the e-reader optimized EPUB (``None``: not an optimized EPUB, or page
    numbers are off)."""
    cover: CoverStatus | None = None
    """The cover of the optimized EPUB or of the PDF: the book's own (``found``), the user's
    (``custom``) or none (``None`` when the output is neither an optimized EPUB nor a PDF)."""
    warnings: list[str] = []
    """Problems found while optimizing an EPUB (e.g. an SVG cover Kindle does not show) or
    rendering a PDF (e.g. an image it cannot show)."""


MIN_NAME_CHARS = 40
"""Exports keep at least this many characters of their name, however deep the data folder."""
MAX_PATH_CHARS = 259
"""Windows' path limit (260 with the terminating NUL)."""
_LONGEST_SUFFIX = len(".") + len(".bilingual.epub") + len(".0123456789ab.meta.tmp")
"""What the writer's longest temporary file adds to a name stem: ``.<stem>.bilingual.epub``
plus its random suffix."""


def name_budget(output_dir: Path) -> int:
    """How many characters an export's name stem may have in ``output_dir``: the paths of the
    export and of its temporary files stay within :data:`MAX_PATH_CHARS` (unless the folder
    itself is too deep for that), between :data:`MIN_NAME_CHARS` and ``MAX_STEM_CHARS``."""
    room = MAX_PATH_CHARS - len(str(output_dir)) - len("/") - _LONGEST_SUFFIX
    return max(MIN_NAME_CHARS, min(MAX_STEM_CHARS, room))


def export_file_stem(project: Project, metadata: ExportMetadata) -> str:
    """The name of the project's exports, without the extension."""
    budget = name_budget(project.paths.output_dir)
    return export_stem(metadata.title, metadata.authors, max_chars=budget)


def output_path(project: Project, format: OutputFormat, metadata: ExportMetadata) -> Path:
    """``output/<title> - <authors>.<ext>`` inside the project folder."""
    output_dir = project.paths.output_dir
    name = export_filename(
        metadata.title,
        metadata.authors,
        _EXTENSIONS[format],
        max_chars=name_budget(output_dir),
    )
    return output_dir / name


@dataclass(frozen=True)
class _ExportPlan:
    """How :func:`_write_file` writes one export."""

    format: OutputFormat
    metadata: ExportMetadata
    """The title and authors to write inside the file (when ``metadata.translated``)."""
    bilingual: BilingualConfig | None = None
    """For ``bilingual-epub``: the bilingual writer's options."""
    ereader: EreaderOptions | None = None
    """The e-reader optimization pass of EPUB outputs (``None``: off)."""
    cover: Path | None = None
    """The user's cover image for the e-reader pass and the PDF."""
    pdf: PdfOptions | None = None
    """For ``pdf``: the renderer's options."""


def _write_pdf(
    out: Path,
    source: Path,
    book: Book,
    translations: Mapping[str, str],
    target_language: str,
    options: FormatOptions,
    plan: _ExportPlan,
    pdf: PdfOptions,
) -> tuple[WriteReport, PdfReport]:
    """Write the book as an EPUB into a hidden temporary file, render it as a PDF into
    another one, then move the PDF to ``out``. Neither temporary file outlives the call."""
    out.parent.mkdir(parents=True, exist_ok=True)
    intermediate = out.parent / f".{out.name}.{secrets.token_hex(6)}.epub.tmp"
    tmp = out.parent / f".{out.name}.{secrets.token_hex(6)}.tmp"
    try:
        report = write_book_as_epub(
            source, book, translations, intermediate, target_language, options
        )
        metadata = plan.metadata
        pdf_report = render_pdf(
            intermediate,
            tmp,
            language=target_language,
            title=metadata.title,
            authors=metadata.authors,
            cover=plan.cover.read_bytes() if plan.cover is not None else None,
            options=pdf,
        )
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        intermediate.unlink(missing_ok=True)
    return report, pdf_report


def _write_file(
    out: Path,
    source: Path,
    book: Book,
    translations: Mapping[str, str],
    target_language: str,
    options: FormatOptions,
    plan: _ExportPlan,
) -> tuple[WriteReport, EreaderReport | PdfReport | None]:
    """Write through a temporary file next to ``out``, so ``out`` is never half-written.

    With ``plan.bilingual``, the bilingual EPUB writer is used. A translated title and authors
    (``plan.metadata``) go into EPUB and DOCX files. With ``plan.ereader``, the written EPUB
    goes through the e-reader optimization pass (with the user's ``plan.cover``, if any). With
    ``plan.pdf``, a PDF is rendered from an intermediate EPUB (:func:`_write_pdf`). Synchronous
    and CPU-bound: :func:`export` runs it in a thread."""
    if plan.pdf is not None:
        return _write_pdf(out, source, book, translations, target_language, options, plan, plan.pdf)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Not mkstemp: the writer creates the file, so it gets the usual (umask) permissions.
    tmp = out.parent / f".{out.name}.{secrets.token_hex(6)}.tmp"
    optimized = out.parent / f".{out.name}.{secrets.token_hex(6)}.opt.tmp"
    titled = out.parent / f".{out.name}.{secrets.token_hex(6)}.meta.tmp"
    try:
        if plan.bilingual is None:
            report = write_book(
                source,
                book,
                translations,
                tmp,
                target_language,
                options,
                output_format=plan.format,
            )
        else:
            settings = BilingualOptions(headings=plan.bilingual.headings, css=plan.bilingual.css)
            report = write_bilingual_epub(
                source, book, translations, tmp, target_language, options, settings
            )
        metadata = plan.metadata
        if metadata.translated and plan.format in _EPUB_FORMATS:
            set_epub_metadata(tmp, titled, title=metadata.title, authors=metadata.authors)
            os.replace(titled, tmp)
        elif metadata.translated and plan.format == "docx":
            set_docx_metadata(tmp, title=metadata.title, authors=metadata.authors)
        ereader_report: EreaderReport | None = None
        if plan.ereader is not None:
            ereader_report = optimize_epub(
                tmp,
                optimized,
                plan.ereader,
                language=target_language,
                cover=plan.cover.read_bytes() if plan.cover is not None else None,
                bilingual=plan.bilingual is not None,
            )
            os.replace(optimized, tmp)
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        optimized.unlink(missing_ok=True)
        titled.unlink(missing_ok=True)
        raise
    return report, ereader_report


def _ereader_options(config: EreaderConfig, output_format: str) -> EreaderOptions | None:
    if not config.enabled or output_format not in _EPUB_FORMATS:
        return None
    return config.options()


def set_cover(project: Project, data: bytes) -> Path:
    """Store ``data`` as the cover of the project's EPUB and PDF exports.

    The image is checked and normalized for e-readers first (see
    :func:`~openbooktranslation.formats.epub.cover.prepare_cover`); it replaces a previous
    cover. Raises :class:`CoverError` when ``data`` is not a JPEG, PNG, WebP or GIF image
    Pillow can read.
    """
    prepared = prepare_cover(data)
    path = project.paths.cover_for(EXTENSIONS[prepared.media_type])
    tmp = path.parent / f".{path.name}.{secrets.token_hex(6)}.tmp"
    try:
        tmp.write_bytes(prepared.data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    for suffix in COVER_SUFFIXES:
        other = project.paths.cover_for(suffix)
        if other != path:
            other.unlink(missing_ok=True)
    return path


def remove_cover(project: Project) -> bool:
    """Forget the user's cover; ``False`` if there was none."""
    removed = False
    for suffix in COVER_SUFFIXES:
        path = project.paths.cover_for(suffix)
        if path.is_file():
            path.unlink()
            removed = True
    return removed


async def export(
    project: Project, format: OutputFormat | None = None, out: Path | None = None
) -> ExportReport:
    """Write the translated book to ``out`` (default: :func:`output_path`).

    ``format`` defaults to ``output.format`` from ``pipeline.yaml``; it must be valid for the
    source (see :func:`valid_output_formats`), otherwise :class:`ExportError` is raised. A PDF
    that Typst cannot render raises :class:`PdfRenderError` (nothing is left in ``output/``).
    """
    config = project.load_pipeline()
    info = await project.repo.project_info()
    chosen: OutputFormat = format or config.output.format
    valid = valid_output_formats(info.source_format)
    if chosen not in valid:
        allowed = ", ".join(valid) or "none"
        raise ExportError(
            f"cannot export a {info.source_format} book as {chosen}; valid formats: {allowed}"
        )
    if tuple(config.segmentation.skip_selectors) != info.format_options.segmentation.skip_selectors:
        logger.warning(
            "segmentation.skip_selectors in pipeline.yaml differ from the ones used at import;"
            " they only apply when a book is imported"
        )

    book = await project.repo.book()
    records = await project.repo.translation_records()
    translations = {
        record.block_id: record.text
        for record in records
        if record.status in _TRANSLATED and record.text is not None
    }
    target = config.target_language
    metadata = await export_metadata(project, target)
    destination = out or output_path(project, chosen, metadata)
    plan = _ExportPlan(
        format=chosen,
        metadata=metadata,
        bilingual=config.output.bilingual if chosen == "bilingual-epub" else None,
        ereader=_ereader_options(config.output.ereader, chosen),
        cover=project.paths.cover,
        pdf=config.output.pdf.options() if chosen == "pdf" else None,
    )
    written, finished = await asyncio.to_thread(
        _write_file,
        destination,
        project.paths.source,
        book,
        translations,
        target,
        info.format_options,
        plan,
    )
    invalid = list(written.invalid)
    counts = {status: 0 for status in TranslationStatus}
    for record in records:
        counts[record.status] += 1
    report = ExportReport(
        path=destination,
        format=chosen,
        total=len(records),
        translated=len(translations) - len(invalid),
        untranslated=len(records) - len(translations),
        failed=counts[TranslationStatus.FAILED],
        edited=counts[TranslationStatus.EDITED],
        invalid=invalid,
        pages=finished.pages if isinstance(finished, EreaderReport) else None,
        cover=finished.cover if finished is not None else None,
        warnings=list(finished.warnings) if finished is not None else [],
    )
    for warning in report.warnings:
        logger.warning("%s: %s", destination.name, warning)
    logger.info(
        "exported %s: %d/%d blocks translated", destination, report.translated, report.total
    )
    return report


__all__ = [
    "CoverError",
    "ExportError",
    "ExportReport",
    "PdfRenderError",
    "export",
    "export_file_stem",
    "name_budget",
    "output_path",
    "remove_cover",
    "set_cover",
]
