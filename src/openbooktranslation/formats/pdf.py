"""PDF books: converted to EPUB at import (E08, ADR 0007, ADR 0016).

Rewriting a PDF's layout in place is out of scope, so a PDF is **converted to an EPUB at
import** (:func:`convert_pdf`). A reader turns the pages into a :class:`Book` plus the extracted
images, and the EPUB builder writes a clean EPUB 3, with the first page rendered as its cover
(:func:`~openbooktranslation.formats.pdf_basic.render_cover`). The project then stores and
translates that EPUB like any other.

Two readers:

- **basic** (:mod:`~openbooktranslation.formats.pdf_basic`): pypdfium2, part of the core
  install. It reads the text layer of born-digital PDFs; no OCR.
- **docling**, behind the optional ``pdf`` extra: layout models and OCR, much heavier. Docling
  analyses the pages and :func:`map_docling` maps its JSON export (a pure function).

:func:`pdf_reader` picks docling when it is installed and the basic reader otherwise; the
``OBT_PDF_READER`` environment variable (``basic`` or ``docling``) forces one. Both readers
produce the entries of :mod:`~openbooktranslation.formats.pdf_entries`, which share the
clean-up (running headers, page numbers, footnotes, captions) and the chapter layout.

docling mapping rules (:func:`map_docling`):

- docling's page headers and footers (its ``furniture`` layer) are skipped.
- **Images** of pictures become ``img`` spans inside a ``figure``; captions (docling's, or a
  ``Figure 1.`` line right after the picture) become its ``figcaption``.
- Paragraphs, list items (grouped into ``ul``/``ol``), table cells (with table captions),
  code and formulas (as ``pre``, which is not translated) keep their order.

Conversions are slow with docling (seconds per page on a CPU, plus a model download on first
use) and take a few seconds per hundred pages with the basic reader; callers run them in a
worker thread, and progress is reported per batch of pages.
"""

from __future__ import annotations

import base64
import binascii
import importlib
import importlib.util
import logging
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, cast

from openbooktranslation.formats.base import FormatOptions, WriteReport
from openbooktranslation.formats.epub.builder import build_epub
from openbooktranslation.formats.errors import (
    InvalidBookError,
    MissingExtraError,
    UnsupportedBookError,
)
from openbooktranslation.formats.pdf_basic import (
    document_metadata,
    load_basic,
    open_document,
    render_cover,
)
from openbooktranslation.formats.pdf_entries import (
    Entry,
    Ids,
    PdfContent,
    build_content,
    plain_entry,
)
from openbooktranslation.model import Book, InlineSpan
from openbooktranslation.placeholders import escape, placeholder, strip_placeholders
from openbooktranslation.xmlutil import normalize_ws

logger = logging.getLogger(__name__)

__all__ = [
    "PDF_EXTRA",
    "PDF_READER_ENV",
    "PdfContent",
    "PdfReaderName",
    "convert_pdf",
    "docling_available",
    "load_pdf",
    "map_docling",
    "pdf_reader",
    "pdf_support_available",
    "read_pdf",
    "require_pdf_support",
    "write_pdf",
]

PDF_EXTRA = "pdf"
PDF_READER_ENV = "OBT_PDF_READER"
PAGE_BATCH = 8
"""Pages converted per docling call; progress is reported after each batch."""

PdfReaderName = Literal["basic", "docling"]

Progress = Callable[[int, int], None]
"""``progress(done_pages, total_pages)``."""

Json = Mapping[str, Any]

_IMAGE_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}
_SKIPPED_LABELS = frozenset({"page_header", "page_footer", "marker", "empty_value"})


def docling_available() -> bool:
    """Whether the ``pdf`` extra (docling) is installed."""
    return importlib.util.find_spec("docling") is not None


def pdf_reader() -> PdfReaderName:
    """The reader PDF imports use: ``OBT_PDF_READER`` when it names one, else docling when it
    is installed, else the built-in basic reader."""
    choice = os.environ.get(PDF_READER_ENV, "").strip().lower()
    if choice in ("basic", "docling"):
        return "basic" if choice == "basic" else "docling"
    if choice:
        logger.warning("ignoring %s=%r (expected basic or docling)", PDF_READER_ENV, choice)
    return "docling" if docling_available() else "basic"


def pdf_support_available() -> bool:
    """Whether PDF books can be read: always, unless docling is forced but not installed."""
    return pdf_reader() == "basic" or docling_available()


def require_pdf_support() -> None:
    """Raise :class:`MissingExtraError` when docling is forced but the ``pdf`` extra is not
    installed."""
    if not pdf_support_available():
        raise MissingExtraError(PDF_EXTRA, f"{PDF_READER_ENV}=docling needs docling")


# ---------------------------------------------------------------- docling JSON → entries


def _obj(value: object) -> dict[str, Any]:
    """``value`` if it is a JSON object, else an empty one."""
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _list(value: object) -> list[Any]:
    """``value`` if it is a JSON array, else an empty one."""
    return cast(list[Any], value) if isinstance(value, list) else []


def _ref_target(ref: object) -> tuple[str, int] | None:
    value = _obj(ref).get("$ref")
    if not isinstance(value, str):
        return None
    parts = value.lstrip("#/").split("/")
    if len(parts) != 2 or not parts[1].isdigit():
        return None
    return parts[0], int(parts[1])


class _DoclingReader:
    """Walks one docling document (``export_to_dict()``) in reading order."""

    def __init__(self, data: Json, ids: Ids, images: dict[str, bytes]) -> None:
        self.data = data
        self.ids = ids
        self.images = images
        self.entries: list[Entry] = []
        self.consumed: set[tuple[str, int]] = set()
        self.page_sizes: dict[int, tuple[float, float]] = {}
        for key, page in _obj(data.get("pages")).items():
            size = _obj(_obj(page).get("size"))
            try:
                self.page_sizes[int(key)] = (
                    float(size.get("width", 0)),
                    float(size.get("height", 0)),
                )
            except (TypeError, ValueError):
                continue

    def item(self, ref: tuple[str, int]) -> Json | None:
        collection = _list(self.data.get(ref[0]))
        if ref[1] >= len(collection):
            return None
        return _obj(collection[ref[1]]) or None

    def position(self, item: Json) -> dict[str, Any]:
        provenance = _list(item.get("prov"))
        if not provenance:
            return {}
        first = _obj(provenance[0])
        page = first.get("page_no")
        bbox = _obj(first.get("bbox"))
        if not isinstance(page, int):
            return {}
        width_height = self.page_sizes.get(page)
        if not width_height or not width_height[1] or not bbox:
            return {"page": page}
        height = width_height[1]
        top, bottom = float(bbox.get("t", 0)), float(bbox.get("b", 0))
        if str(bbox.get("coord_origin", "BOTTOMLEFT")).upper() == "TOPLEFT":
            top, bottom = height - top, height - bottom
        return {"page": page, "top": top / height, "bottom": bottom / height}

    def children(self, node: Json) -> Iterable[tuple[tuple[str, int], Json]]:
        for ref in _list(node.get("children")):
            target = _ref_target(ref)
            if target is None or target in self.consumed:
                continue
            item = self.item(target)
            if item is not None:
                yield target, item

    def walk(self, node: Json, list_id: int | None = None, ordered: bool = False) -> None:
        for ref, item in self.children(node):
            if item.get("content_layer", "body") != "body":
                continue
            collection = ref[0]
            if collection == "groups":
                self.group(item)
            elif collection == "texts":
                self.text(ref, item, list_id, ordered)
            elif collection == "pictures":
                self.picture(item)
            elif collection == "tables":
                self.table(item)
            else:
                self.walk(item)

    def group(self, item: Json) -> None:
        label = item.get("label")
        if label in ("list", "ordered_list"):
            self.walk(item, list_id=self.ids.next("list"), ordered=label == "ordered_list")
        elif label == "inline":
            entry = self.inline(item)
            if entry is not None:
                self.entries.append(entry)
        else:
            self.walk(item)

    def inline(self, group: Json) -> Entry | None:
        """An ``inline`` group: one paragraph whose children carry formatting and links."""
        parts: list[str] = []
        spans: list[InlineSpan] = []
        plain: list[str] = []
        position: dict[str, Any] = {}
        for _, child in self.children(group):
            text = normalize_ws(str(child.get("text") or ""))
            if not text:
                continue
            position = position or self.position(child)
            plain.append(text)
            tags = _formatting_tags(child)
            opened: list[int] = []
            chunk: list[str] = []
            for tag, attrs in tags:
                n = len(spans) + 1
                spans.append(InlineSpan(n=n, tag=tag, attrs=attrs))
                chunk.append(placeholder("open", n))
                opened.append(n)
            chunk.append(escape(text))
            chunk.extend(placeholder("close", n) for n in reversed(opened))
            parts.append("".join(chunk))
        source = " ".join(parts)
        if not strip_placeholders(source).strip():
            return None
        return Entry("paragraph", source, spans, plain=" ".join(plain), **position)

    def text(self, ref: tuple[str, int], item: Json, list_id: int | None, ordered: bool) -> None:
        label = str(item.get("label") or "text")
        if label in _SKIPPED_LABELS:
            return
        text = str(item.get("text") or "")
        position = self.position(item)
        entry: Entry | None
        if label in ("title", "section_header"):
            level = item.get("level")
            entry = plain_entry(
                "heading",
                text,
                level=level if isinstance(level, int) and level > 0 else 1,
                title=label == "title",
                **position,
            )
        elif label == "list_item":
            enumerated = bool(item.get("enumerated")) or ordered
            if list_id is None:
                list_id = self.ids.next("list")
            entry = plain_entry("list_item", text, group=list_id, ordered=enumerated, **position)
        elif label == "footnote":
            entry = plain_entry("footnote", text, **position)
        elif label in ("code", "formula"):
            entry = plain_entry("pre", str(item.get("orig") or text), **position)
        elif label == "caption":
            entry = plain_entry("caption", text, **position)
        else:
            entry = plain_entry("paragraph", text, **position)
        if entry is not None:
            self.entries.append(entry)
        self.consumed.add(ref)
        self.walk(item, list_id if label == "list_item" else None, ordered)

    def captions(self, item: Json) -> list[str]:
        texts: list[str] = []
        for ref in _list(item.get("captions")):
            target = _ref_target(ref)
            caption = self.item(target) if target is not None else None
            if target is None or caption is None:
                continue
            self.consumed.add(target)
            text = normalize_ws(str(caption.get("text") or ""))
            if text:
                texts.append(text)
        return texts

    def picture(self, item: Json) -> None:
        captions = self.captions(item)
        key = self.image(item)
        position = self.position(item)
        figure = self.ids.next("figure")
        if key is not None:
            span = InlineSpan(
                n=1, tag="img", attrs={"src": key, "alt": " ".join(captions)}, void=True
            )
            self.entries.append(
                Entry("figure", placeholder("void", 1), [span], group=figure, **position)
            )
        for text in captions:
            entry = plain_entry("caption", text, group=figure, caption_of="figure", **position)
            if entry is not None:
                self.entries.append(entry)
        self.walk(item)  # text inside the picture (e.g. chart labels)

    def image(self, item: Json) -> str | None:
        uri = str(_obj(item.get("image")).get("uri") or "")
        match = re.match(r"data:([\w/+.-]+);base64,(.*)$", uri, re.DOTALL)
        if match is None:
            return None
        extension = _IMAGE_EXTENSIONS.get(match.group(1).lower())
        if extension is None:
            return None
        try:
            data = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
        except (binascii.Error, ValueError):
            return None
        if not data:
            return None
        key = f"images/image-{self.ids.next('image'):04d}{extension}"
        self.images[key] = data
        return key

    def table(self, item: Json) -> None:
        table = self.ids.next("table")
        position = self.position(item)
        for text in self.captions(item):
            entry = plain_entry("caption", text, group=table, caption_of="table", **position)
            if entry is not None:
                self.entries.append(entry)
        rows: dict[tuple[int, int], Entry] = {}
        for value in _list(_obj(item.get("data")).get("table_cells")):
            cell = _obj(value)
            row = int(cell.get("start_row_offset_idx", 0))
            col = int(cell.get("start_col_offset_idx", 0))
            entry = plain_entry(
                "table_cell",
                str(cell.get("text") or ""),
                group=table,
                row=row + 1,
                col=col + 1,
                header=bool(cell.get("column_header")),
                **position,
            )
            if entry is not None and (row, col) not in rows:
                rows[(row, col)] = entry
        self.entries.extend(rows[key] for key in sorted(rows))
        self.walk(item)


def _formatting_tags(item: Json) -> list[tuple[str, dict[str, str]]]:
    tags: list[tuple[str, dict[str, str]]] = []
    link = item.get("hyperlink")
    if isinstance(link, str) and link:
        tags.append(("a", {"href": link}))
    formatting = _obj(item.get("formatting"))
    script = formatting.get("script")
    if script == "super":
        tags.append(("sup", {}))
    elif script == "sub":
        tags.append(("sub", {}))
    for key, tag in (
        ("bold", "strong"),
        ("italic", "em"),
        ("underline", "u"),
        ("strikethrough", "s"),
    ):
        if formatting.get(key):
            tags.append((tag, {}))
    return tags


def map_docling(
    documents: Sequence[Json],
    *,
    name: str,
    title: str | None = None,
    authors: Sequence[str] = (),
    language: str | None = None,
) -> PdfContent:
    """Map docling documents (``DoclingDocument.export_to_dict()``, one per batch of pages,
    in page order) to a :class:`Book` (see the module docstring)."""
    ids = Ids()
    images: dict[str, bytes] = {}
    entries: list[Entry] = []
    for data in documents:
        reader = _DoclingReader(data, ids, images)
        reader.walk(_obj(data.get("body")))
        entries.extend(reader.entries)
    return build_content(
        entries, images, name=name, title=title, authors=authors, language=language
    )


# ---------------------------------------------------------------- docling


def _import(module: str) -> Any:
    return importlib.import_module(module)


def _metadata(path: Path) -> tuple[int, str | None, list[str]]:
    """Page count, title and authors from the PDF itself (pypdfium2)."""
    document: Any = open_document(_import("pypdfium2"), path)
    try:
        return document_metadata(document)
    finally:
        document.close()


def _docling_converter() -> Any:
    # Keep the Hugging Face client quiet: no telemetry, ever (CLAUDE.md, local only).
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    base: Any = _import("docling.datamodel.base_models")
    pipeline: Any = _import("docling.datamodel.pipeline_options")
    converter: Any = _import("docling.document_converter")
    options = pipeline.PdfPipelineOptions()
    options.generate_picture_images = True
    options.images_scale = 2.0
    return converter.DocumentConverter(
        format_options={base.InputFormat.PDF: converter.PdfFormatOption(pipeline_options=options)}
    )


def load_pdf(
    path: Path, options: FormatOptions | None = None, progress: Progress | None = None
) -> PdfContent:
    """Read ``path`` with the reader :func:`pdf_reader` picks."""
    if pdf_reader() == "basic":
        return load_basic(path, progress)
    require_pdf_support()
    return _load_docling(path, progress)


def _load_docling(path: Path, progress: Progress | None) -> PdfContent:
    """Convert ``path`` with docling and map it (see :func:`map_docling`)."""
    pages, title, authors = _metadata(path)
    if pages == 0:
        raise InvalidBookError(f"{path.name} has no pages")
    converter = _docling_converter()
    exported: list[Json] = []
    for start in range(1, pages + 1, PAGE_BATCH):
        end = min(start + PAGE_BATCH - 1, pages)
        try:
            result: Any = converter.convert(str(path), page_range=(start, end))
        except Exception as exc:  # docling wraps backend and model errors in several types
            raise InvalidBookError(f"docling could not convert {path.name}: {exc}") from exc
        exported.append(result.document.export_to_dict())
        logger.info("converted pages %d-%d of %d of %s", start, end, pages, path.name)
        if progress is not None:
            progress(end, pages)
    return map_docling(exported, name=path.stem, title=title, authors=authors)


def read_pdf(path: Path, options: FormatOptions | None = None) -> Book:
    """Read a PDF into a :class:`Book`."""
    return load_pdf(path, options).book


def convert_pdf(
    path: Path,
    out_path: Path,
    options: FormatOptions | None = None,
    progress: Progress | None = None,
) -> None:
    """Convert a PDF into a clean, untranslated EPUB 3 (what a PDF project stores), with the
    first page as its cover."""
    content = load_pdf(path, options, progress)
    build_epub(
        content.book,
        {},
        out_path,
        content.book.language,
        resources=content.images,
        cover=render_cover(path),
    )


def write_pdf(
    source_path: Path,
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str,
    options: FormatOptions | None = None,
) -> WriteReport:
    """PDF output is out of scope: projects store PDF books as EPUB (see :func:`convert_pdf`)."""
    raise UnsupportedBookError(
        "format", "PDF books are converted to EPUB at import; export the EPUB instead"
    )
