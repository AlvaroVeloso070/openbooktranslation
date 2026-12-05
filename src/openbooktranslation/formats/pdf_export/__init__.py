"""PDF export with Typst (E16).

The PDF is made from the translated EPUB, whatever the book's source format: the EPUB is
converted to Typst markup (:mod:`.document`, :mod:`.typst_markup`) and compiled by the
``typst`` package. The compilation runs in a temporary directory that holds only the markup
and the book's images; Typst cannot read files outside it, and no ``@preview`` package is
imported, so there is no network access.
"""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Sequence
from pathlib import Path

import typst

from openbooktranslation.formats.pdf_export.document import (
    PageSize,
    PdfOptions,
    PdfRenderError,
    PdfReport,
    epub_to_typst,
)

__all__ = ["PageSize", "PdfOptions", "PdfRenderError", "PdfReport", "render_pdf"]

logger = logging.getLogger(__name__)


def render_pdf(
    epub: Path,
    out: Path,
    *,
    language: str,
    title: str,
    authors: Sequence[str],
    cover: bytes | None,
    options: PdfOptions,
) -> PdfReport:
    """Render the EPUB ``epub`` as a PDF at ``out``.

    ``language`` is the language of the text (hyphenation, direction, quotes); ``title`` and
    ``authors`` go on the title page and into the PDF's metadata; ``cover`` is a cover image
    chosen by the user (default: the book's own). Synchronous and CPU-bound: run it in a
    thread from async code. Raises :class:`PdfRenderError` when Typst fails, and the
    :mod:`~openbooktranslation.formats.errors` errors for a broken EPUB.
    """
    with tempfile.TemporaryDirectory(prefix="obt-pdf-") as tmp:
        root = Path(tmp)
        markup, report = epub_to_typst(
            epub,
            root / "assets",
            language=language,
            title=title,
            authors=authors,
            cover=cover,
            options=options,
        )
        main = root / "main.typ"
        main.write_text(markup, encoding="utf-8")
        pdf = _compile(main, root, system_fonts=options.system_fonts)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(pdf)
    return report


def _compile(main: Path, root: Path, *, system_fonts: bool) -> bytes:
    """Compile ``main`` to PDF bytes; the only place that calls Typst."""
    try:
        compiler = typst.Compiler(root=str(root), ignore_system_fonts=not system_fonts)
        pdf, warnings = compiler.compile_with_warnings(input=str(main), format="pdf")
    except typst.TypstError as exc:
        # the extension sets ``message``; fall back to the arguments for other instances
        message = getattr(exc, "message", None) or str(exc)
        raise PdfRenderError(f"Typst could not render the PDF: {message}") from exc
    except RuntimeError as exc:
        raise PdfRenderError(f"Typst could not render the PDF: {exc}") from exc
    for warning in warnings:
        logger.info("typst: %s", warning.message)
    if not isinstance(pdf, bytes):
        raise PdfRenderError("Typst did not return a PDF")
    return pdf
