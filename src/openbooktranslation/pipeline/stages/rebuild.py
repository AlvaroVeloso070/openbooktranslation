"""The rebuild stage: write the translated book (``obt export``).

The writer of the source's format (or one of its exporters, e.g. DOCX → EPUB) gets the
``Book`` stored at import (:meth:`Repository.book`), the import-time :class:`FormatOptions`
and every ``done`` or ``edited`` translation. Blocks without a translation keep their source
text and are reported.

``bilingual-epub`` (E07) uses :func:`write_bilingual_epub` instead, with the
``output.bilingual`` options; its file is ``<slug>.<target>.bilingual.epub``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from openbooktranslation.formats.base import FormatOptions, WriteReport, write_book
from openbooktranslation.formats.epub.bilingual import BilingualOptions, write_bilingual_epub
from openbooktranslation.model import Book
from openbooktranslation.pipeline.config import (
    BilingualConfig,
    OutputFormat,
    valid_output_formats,
)
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import TranslationStatus

logger = logging.getLogger(__name__)

_EXTENSIONS: dict[str, str] = {
    "epub": "epub",
    "bilingual-epub": "bilingual.epub",
    "md": "md",
    "txt": "txt",
    "docx": "docx",
}
_TRANSLATED = frozenset({TranslationStatus.DONE, TranslationStatus.EDITED})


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


def output_path(project: Project, target_language: str, format: OutputFormat) -> Path:
    """``output/<slug>.<target>.<ext>`` inside the project folder."""
    return project.paths.output_dir / f"{project.slug}.{target_language}.{_EXTENSIONS[format]}"


def _write_file(
    out: Path,
    source: Path,
    book: Book,
    translations: Mapping[str, str],
    target_language: str,
    options: FormatOptions,
    output_format: str,
    bilingual: BilingualConfig | None = None,
) -> WriteReport:
    """Write through a temporary file next to ``out``, so ``out`` is never half-written.

    With ``bilingual``, the bilingual EPUB writer is used."""
    out.parent.mkdir(parents=True, exist_ok=True)
    # Not mkstemp: the writer creates the file, so it gets the usual (umask) permissions.
    tmp = out.parent / f".{out.name}.{secrets.token_hex(6)}.tmp"
    try:
        if bilingual is None:
            report = write_book(
                source,
                book,
                translations,
                tmp,
                target_language,
                options,
                output_format=output_format,
            )
        else:
            settings = BilingualOptions(headings=bilingual.headings, css=bilingual.css)
            report = write_bilingual_epub(
                source, book, translations, tmp, target_language, options, settings
            )
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return report


async def export(
    project: Project, format: OutputFormat | None = None, out: Path | None = None
) -> ExportReport:
    """Write the translated book to ``out`` (default: ``output/<slug>.<target>.<ext>``).

    ``format`` defaults to ``output.format`` from ``pipeline.yaml``; it must be valid for the
    source (see :func:`valid_output_formats`), otherwise :class:`ExportError` is raised.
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
    destination = out or output_path(project, target, chosen)
    written = await asyncio.to_thread(
        _write_file,
        destination,
        project.paths.source,
        book,
        translations,
        target,
        info.format_options,
        chosen,
        config.output.bilingual if chosen == "bilingual-epub" else None,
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
    )
    logger.info(
        "exported %s: %d/%d blocks translated", destination, report.translated, report.total
    )
    return report
