"""PDF books, read with ``docling`` (MIT) behind the optional ``pdf`` extra (E08).

Rewriting a PDF's layout in place is out of scope, so a PDF is **converted to an EPUB at
import** (:func:`convert_pdf`): docling analyses the pages, :func:`map_docling` turns its
document into a :class:`Book` plus the extracted images, and the EPUB builder writes a clean
EPUB 3. The project then stores and translates that EPUB like any other (see ADR 0007).

Mapping rules (:func:`map_docling`, a pure function of docling's JSON export):

- **Furniture is removed:** docling's page headers and footers (its ``furniture`` layer), plus
  body lines that look like running headers (the same short line on three or more pages,
  digits ignored) or bare page numbers in the page margins.
- **Chapters** come from the heading hierarchy: a ``title`` or a section header of the
  highest level present starts a new document.
- **Footnotes** (docling's ``footnote`` label, or a short text in the bottom fifth of a page that
  starts with a note marker) are moved to the end of their chapter, in an ``aside``.
- **Images** of pictures become ``img`` spans inside a ``figure``; captions (docling's, or a
  ``Figure 1.`` line right after the picture) become its ``figcaption``.
- Paragraphs, list items (grouped into ``ul``/``ol``), table cells (with table captions),
  code and formulas (as ``pre``, which is not translated) keep their order.

Locators are element paths of the XHTML the EPUB builder writes for them, e.g.
``/html[1]/body[1]/ol[1]/li[2]`` or ``/html[1]/body[1]/figure[1]#0`` (an image-only block:
it is not translatable and disappears once the converted EPUB is read).

Without the extra, reading a PDF raises ``UnsupportedBookError("install
openbooktranslation[pdf]")``. Conversions are slow (seconds per page on a CPU, plus a model
download on first use); callers run them in a worker thread, and progress is reported per batch
of pages.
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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from openbooktranslation.formats.base import FormatOptions, WriteReport
from openbooktranslation.formats.epub.builder import build_epub
from openbooktranslation.formats.errors import (
    InvalidBookError,
    MissingExtraError,
    UnsupportedBookError,
)
from openbooktranslation.model import (
    Block,
    BlockKind,
    Book,
    Document,
    InlineSpan,
    estimate_tokens,
    make_block_id,
)
from openbooktranslation.placeholders import escape, placeholder, strip_placeholders
from openbooktranslation.xmlutil import normalize_ws

logger = logging.getLogger(__name__)

PDF_EXTRA = "pdf"
PAGE_BATCH = 8
"""Pages converted per docling call; progress is reported after each batch."""

Progress = Callable[[int, int], None]
"""``progress(done_pages, total_pages)``."""

Json = Mapping[str, Any]

_IMAGE_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}
_PAGE_NUMBER = re.compile(r"^(?:page\s+)?(?:\d{1,4}|[ivxlcdm]{1,7})$", re.IGNORECASE)
_NOTE_MARKER = re.compile(r"^(?:\d{1,3}|[*†‡§])[.)]?\s+\S")
_CAPTION_START = re.compile(
    r"^(?:fig(?:ure)?|image|illustration|plate|photo|table|chart)\.?\s*[\dIVXivx]*[.:]?\s",
    re.IGNORECASE,
)
_SKIPPED_LABELS = frozenset({"page_header", "page_footer", "marker", "empty_value"})
_FOOTNOTE_ZONE = 0.2
"""Footnote heuristic: the text starts in the bottom fifth of its page."""
_MARGIN_ZONE = 0.1
"""Page-number heuristic: the text is in the top or bottom tenth of its page."""
_RUNNING_HEADER_PAGES = 3
_RUNNING_HEADER_CHARS = 100


def pdf_support_available() -> bool:
    """Whether the ``pdf`` extra (docling) is installed."""
    return importlib.util.find_spec("docling") is not None


def require_pdf_support() -> None:
    """Raise :class:`MissingExtraError` when the ``pdf`` extra is not installed."""
    if not pdf_support_available():
        raise MissingExtraError(PDF_EXTRA, "reading PDF books needs docling")


# ---------------------------------------------------------------- docling JSON → entries


EntryKind = Literal[
    "heading", "paragraph", "list_item", "footnote", "caption", "table_cell", "pre", "figure"
]


@dataclass
class _Entry:
    kind: EntryKind
    source: str
    spans: list[InlineSpan] = field(default_factory=list[InlineSpan])
    page: int | None = None
    top: float | None = None
    """Top edge of the text as a fraction of the page height, from the page bottom."""
    bottom: float | None = None
    plain: str = ""
    level: int = 1
    title: bool = False
    group: int | None = None
    """List (``list_item``), table (``table_cell``, table captions) or figure id."""
    ordered: bool = False
    row: int = 0
    col: int = 0
    header: bool = False
    caption_of: Literal["figure", "table"] | None = None


def _plain_entry(kind: EntryKind, text: str, **kwargs: Any) -> _Entry | None:
    clean = normalize_ws(text)
    if not clean:
        return None
    return _Entry(kind, escape(clean), plain=clean, **kwargs)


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

    def __init__(self, data: Json, ids: _Ids, images: dict[str, bytes]) -> None:
        self.data = data
        self.ids = ids
        self.images = images
        self.entries: list[_Entry] = []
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

    def inline(self, group: Json) -> _Entry | None:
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
        return _Entry("paragraph", source, spans, plain=" ".join(plain), **position)

    def text(self, ref: tuple[str, int], item: Json, list_id: int | None, ordered: bool) -> None:
        label = str(item.get("label") or "text")
        if label in _SKIPPED_LABELS:
            return
        text = str(item.get("text") or "")
        position = self.position(item)
        entry: _Entry | None
        if label in ("title", "section_header"):
            level = item.get("level")
            entry = _plain_entry(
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
            entry = _plain_entry("list_item", text, group=list_id, ordered=enumerated, **position)
        elif label == "footnote":
            entry = _plain_entry("footnote", text, **position)
        elif label in ("code", "formula"):
            entry = _plain_entry("pre", str(item.get("orig") or text), **position)
        elif label == "caption":
            entry = _plain_entry("caption", text, **position)
        else:
            entry = _plain_entry("paragraph", text, **position)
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
                _Entry("figure", placeholder("void", 1), [span], group=figure, **position)
            )
        for text in captions:
            entry = _plain_entry("caption", text, group=figure, caption_of="figure", **position)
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
            entry = _plain_entry("caption", text, group=table, caption_of="table", **position)
            if entry is not None:
                self.entries.append(entry)
        rows: dict[tuple[int, int], _Entry] = {}
        for value in _list(_obj(item.get("data")).get("table_cells")):
            cell = _obj(value)
            row = int(cell.get("start_row_offset_idx", 0))
            col = int(cell.get("start_col_offset_idx", 0))
            entry = _plain_entry(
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


@dataclass
class _Ids:
    counts: dict[str, int] = field(default_factory=dict[str, int])

    def next(self, kind: str) -> int:
        self.counts[kind] = self.counts.get(kind, 0) + 1
        return self.counts[kind]


# ---------------------------------------------------------------- clean-up heuristics


def _header_key(text: str) -> str:
    return re.sub(r"\d+", "#", text.lower()).strip()


def _remove_furniture(entries: list[_Entry]) -> list[_Entry]:
    """Drop running headers and page numbers that docling left in the body."""
    pages_by_key: dict[str, set[int]] = {}
    for entry in entries:
        if (
            entry.kind == "paragraph"
            and entry.page is not None
            and len(entry.plain) <= _RUNNING_HEADER_CHARS
        ):
            pages_by_key.setdefault(_header_key(entry.plain), set()).add(entry.page)
    repeated = {key for key, pages in pages_by_key.items() if len(pages) >= _RUNNING_HEADER_PAGES}
    kept: list[_Entry] = []
    for entry in entries:
        if entry.kind == "paragraph":
            if _header_key(entry.plain) in repeated and len(entry.plain) <= _RUNNING_HEADER_CHARS:
                continue
            in_margin = (
                entry.top is None
                or entry.top > 1 - _MARGIN_ZONE
                or (entry.bottom is not None and entry.bottom < _MARGIN_ZONE)
            )
            if in_margin and _PAGE_NUMBER.match(entry.plain):
                continue
        kept.append(entry)
    return kept


def _detect_footnotes_and_captions(entries: list[_Entry]) -> None:
    last_figure: int | None = None
    for index, entry in enumerate(entries):
        if entry.kind == "figure":
            last_figure = entry.group
            continue
        if (
            entry.kind == "paragraph"
            and entry.top is not None
            and entry.top < _FOOTNOTE_ZONE
            and _NOTE_MARKER.match(entry.plain)
            and not any(
                other.page == entry.page and other.top is not None and other.top < entry.top
                for other in entries[index + 1 :]
                if other.kind not in ("footnote",)
            )
        ):
            entry.kind = "footnote"
        elif (
            entry.kind in ("paragraph", "caption")
            and entry.caption_of is None
            and last_figure is not None
            and index > 0
            and entries[index - 1].kind == "figure"
            and (entry.kind == "caption" or _CAPTION_START.match(entry.plain))
        ):
            entry.kind = "caption"
            entry.group = last_figure
            entry.caption_of = "figure"
        elif entry.kind == "caption" and entry.caption_of is None:
            entry.kind = "paragraph"


# ---------------------------------------------------------------- entries → Book


def _chapters(entries: Sequence[_Entry]) -> list[list[_Entry]]:
    levels = [e.level for e in entries if e.kind == "heading" and not e.title]
    top = min(levels) if levels else None
    chapters: list[list[_Entry]] = []
    for entry in entries:
        starts = entry.kind == "heading" and (entry.title or entry.level == top)
        if not chapters or (starts and any(e.kind != "figure" for e in chapters[-1])):
            chapters.append([])
        chapters[-1].append(entry)
    return chapters


def _heading_tag(entry: _Entry, has_title: bool) -> str:
    level = 1 if entry.title else entry.level + (1 if has_title else 0)
    return f"h{min(max(level, 1), 6)}"


_KIND: dict[EntryKind, BlockKind] = {
    "heading": "heading",
    "paragraph": "paragraph",
    "list_item": "list_item",
    "footnote": "paragraph",
    "caption": "caption",
    "table_cell": "table_cell",
    "pre": "other",
    "figure": "other",
}


def _layout(chapter: Sequence[_Entry], has_title: bool) -> list[tuple[_Entry, str]]:
    """Element paths for a chapter's entries; footnotes go last, in an ``aside``."""
    counts: dict[str, int] = {}
    local: dict[tuple[str, int], int] = {}
    rows: dict[tuple[int, int], int] = {}

    def next_count(tag: str) -> int:
        counts[tag] = counts.get(tag, 0) + 1
        return counts[tag]

    def numbered(kind: str, group: int | None, tag: str) -> int:
        key = (kind, group or 0)
        if key not in local:
            local[key] = next_count(tag)
        return local[key]

    placed: list[tuple[_Entry, str]] = []
    notes: list[_Entry] = []
    last_list: tuple[int | None, bool] | None = None
    for entry in chapter:
        if entry.kind != "list_item":
            last_list = None
        if entry.kind == "footnote":
            notes.append(entry)
            continue
        if entry.kind == "heading":
            tag = _heading_tag(entry, has_title)
            path = f"/{tag}[{next_count(tag)}]"
        elif entry.kind == "list_item":
            tag = "ol" if entry.ordered else "ul"
            if last_list != (entry.group, entry.ordered):
                next_count(tag)
                counts["li"] = 0
                last_list = (entry.group, entry.ordered)
            path = f"/{tag}[{counts[tag]}]/li[{next_count('li')}]"
        elif entry.kind == "figure":
            path = f"/figure[{numbered('figure', entry.group, 'figure')}]#0"
        elif entry.kind == "caption" and entry.caption_of == "figure":
            path = f"/figure[{numbered('figure', entry.group, 'figure')}]/figcaption[1]"
        elif entry.kind == "caption" and entry.caption_of == "table":
            path = f"/table[{numbered('table', entry.group, 'table')}]/caption[1]"
        elif entry.kind == "table_cell":
            table = numbered("table", entry.group, "table")
            row = rows.setdefault((table, entry.row), entry.row)
            cell = "th" if entry.header else "td"
            path = f"/table[{table}]/tr[{row}]/{cell}[{entry.col}]"
        elif entry.kind == "pre":
            path = f"/pre[{next_count('pre')}]"
        else:
            path = f"/p[{next_count('p')}]"
        placed.append((entry, "/html[1]/body[1]" + path))
    placed.extend(
        (note, f"/html[1]/body[1]/aside[1]/p[{number}]") for number, note in enumerate(notes, 1)
    )
    return placed


@dataclass
class PdfContent:
    """What a PDF maps to: the book and the images its ``img`` spans reference."""

    book: Book
    images: dict[str, bytes]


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
    ids = _Ids()
    images: dict[str, bytes] = {}
    entries: list[_Entry] = []
    for data in documents:
        reader = _DoclingReader(data, ids, images)
        reader.walk(_obj(data.get("body")))
        entries.extend(reader.entries)
    entries = _remove_furniture(entries)
    _detect_footnotes_and_captions(entries)
    has_title = any(e.kind == "heading" and e.title for e in entries)

    book_documents: list[Document] = []
    chapters = _chapters(entries)
    for index, chapter in enumerate(chapters):
        href = "main" if len(chapters) == 1 else f"main-{index:04d}"
        blocks = [
            Block(
                id=make_block_id(index, seq),
                document_href=href,
                seq=seq,
                locator=locator,
                kind=_KIND[entry.kind],
                source=entry.source,
                spans=entry.spans,
                tokens=estimate_tokens(entry.source) if entry.kind != "figure" else 0,
            )
            for seq, (entry, locator) in enumerate(_layout(chapter, has_title))
        ]
        heading = next((b for b in blocks if b.kind == "heading"), None)
        doc_title = strip_placeholders(heading.source) if heading else None
        book_documents.append(Document(index=index, href=href, title=doc_title, blocks=blocks))
    first_title = next((e.plain for e in entries if e.kind == "heading" and e.title), None)
    book = Book(
        format="pdf",
        title=(title or "").strip() or first_title or name,
        authors=[a for a in authors if a.strip()],
        language=language,
        documents=book_documents,
    )
    return PdfContent(book, images)


# ---------------------------------------------------------------- docling


def _import(module: str) -> Any:
    return importlib.import_module(module)


def _metadata(path: Path) -> tuple[int, str | None, list[str]]:
    """Page count, title and authors from the PDF itself (pypdfium2 comes with docling)."""
    pdfium: Any = _import("pypdfium2")
    try:
        document: Any = pdfium.PdfDocument(str(path))
    except Exception as exc:  # pdfium raises its own error types
        message = str(exc).lower()
        if "password" in message or "security" in message:
            raise UnsupportedBookError("encrypted", f"{path.name} is password-protected") from exc
        raise InvalidBookError(f"{path.name} is not a readable PDF: {exc}") from exc
    try:
        pages = len(document)
        meta: Any = document.get_metadata_dict()
    finally:
        document.close()
    title = str(meta.get("Title") or "").strip() or None
    author = str(meta.get("Author") or "")
    authors = [a.strip() for a in re.split(r"[;,&]| and ", author) if a.strip()]
    return pages, title, authors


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
    """Convert ``path`` with docling and map it (see :func:`map_docling`)."""
    require_pdf_support()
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
    """Read a PDF into a :class:`Book` (needs the ``pdf`` extra)."""
    return load_pdf(path, options).book


def convert_pdf(
    path: Path,
    out_path: Path,
    options: FormatOptions | None = None,
    progress: Progress | None = None,
) -> None:
    """Convert a PDF into a clean, untranslated EPUB 3 (what a PDF project stores)."""
    content = load_pdf(path, options, progress)
    build_epub(content.book, {}, out_path, content.book.language, resources=content.images)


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
