"""What every PDF reader produces, and how it becomes a :class:`Book` (shared by the readers).

A PDF reader (docling's, :mod:`~openbooktranslation.formats.pdf`, or the built-in one,
:mod:`~openbooktranslation.formats.pdf_basic`) turns the pages into a flat list of
:class:`Entry` objects in reading order, plus the images their ``img`` spans reference.
:func:`build_content` then cleans the list up and lays it out as a :class:`Book`:

- **Furniture is removed:** body lines that look like running headers (the same short line on
  three or more pages, digits ignored) or bare page numbers in the page margins.
- **Footnotes** (``footnote`` entries, or a short text in the bottom fifth of a page that starts
  with a note marker) are moved to the end of their chapter, in an ``aside``.
- **Captions** right after a figure (a ``caption`` entry, or a ``Figure 1.`` line) become its
  ``figcaption``.
- **Chapters** come from the heading hierarchy: a title, or a heading of the highest level
  present, starts a new document.

Locators are element paths of the XHTML the EPUB builder writes for them, e.g.
``/html[1]/body[1]/ol[1]/li[2]`` or ``/html[1]/body[1]/figure[1]#0`` (an image-only block:
it is not translatable and disappears once the converted EPUB is read).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from openbooktranslation.model import (
    Block,
    BlockKind,
    Book,
    Document,
    InlineSpan,
    estimate_tokens,
    make_block_id,
)
from openbooktranslation.placeholders import escape, strip_placeholders
from openbooktranslation.xmlutil import normalize_ws

_PAGE_NUMBER = re.compile(r"^(?:page\s+)?(?:\d{1,4}|[ivxlcdm]{1,7})$", re.IGNORECASE)
_NOTE_MARKER = re.compile(r"^(?:\d{1,3}|[*†‡§])[.)]?\s+\S")
CAPTION_START = re.compile(
    r"^(?:fig(?:ure)?|image|illustration|plate|photo|table|chart)\.?\s*[\dIVXivx]*[.:]?\s",
    re.IGNORECASE,
)
_FOOTNOTE_ZONE = 0.2
"""Footnote heuristic: the text starts in the bottom fifth of its page."""
_MARGIN_ZONE = 0.1
"""Page-number heuristic: the text is in the top or bottom tenth of its page."""
_RUNNING_HEADER_PAGES = 3
_RUNNING_HEADER_CHARS = 100


EntryKind = Literal[
    "heading", "paragraph", "list_item", "footnote", "caption", "table_cell", "pre", "figure"
]


@dataclass
class Entry:
    """One block of a PDF page, in reading order."""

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


def plain_entry(kind: EntryKind, text: str, **kwargs: Any) -> Entry | None:
    """An entry for ``text`` without inline markup; ``None`` when it is blank."""
    clean = normalize_ws(text)
    if not clean:
        return None
    return Entry(kind, escape(clean), plain=clean, **kwargs)


@dataclass
class Ids:
    """Running counters (lists, tables, figures, images) shared by the pages of one book."""

    counts: dict[str, int] = field(default_factory=dict[str, int])

    def next(self, kind: str) -> int:
        self.counts[kind] = self.counts.get(kind, 0) + 1
        return self.counts[kind]


# ---------------------------------------------------------------- clean-up heuristics


def header_key(text: str) -> str:
    """A running-header key: lower case, every number replaced by ``#``."""
    return re.sub(r"\d+", "#", text.lower()).strip()


def is_page_number(text: str) -> bool:
    """Whether ``text`` is a bare page number (``12``, ``xiv``, ``Page 3``)."""
    return bool(_PAGE_NUMBER.match(text.strip()))


def remove_furniture(entries: list[Entry]) -> list[Entry]:
    """Drop running headers and page numbers left in the body."""
    pages_by_key: dict[str, set[int]] = {}
    for entry in entries:
        if (
            entry.kind == "paragraph"
            and entry.page is not None
            and len(entry.plain) <= _RUNNING_HEADER_CHARS
        ):
            pages_by_key.setdefault(header_key(entry.plain), set()).add(entry.page)
    repeated = {key for key, pages in pages_by_key.items() if len(pages) >= _RUNNING_HEADER_PAGES}
    kept: list[Entry] = []
    for entry in entries:
        if entry.kind == "paragraph":
            if header_key(entry.plain) in repeated and len(entry.plain) <= _RUNNING_HEADER_CHARS:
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


def detect_footnotes_and_captions(entries: list[Entry]) -> None:
    """Turn bottom-of-page notes into footnotes and attach captions to the figure before them."""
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
            and (entry.kind == "caption" or CAPTION_START.match(entry.plain))
        ):
            entry.kind = "caption"
            entry.group = last_figure
            entry.caption_of = "figure"
        elif entry.kind == "caption" and entry.caption_of is None:
            entry.kind = "paragraph"


# ---------------------------------------------------------------- entries → Book


def _chapters(entries: Sequence[Entry]) -> list[list[Entry]]:
    levels = [e.level for e in entries if e.kind == "heading" and not e.title]
    top = min(levels) if levels else None
    chapters: list[list[Entry]] = []
    for entry in entries:
        starts = entry.kind == "heading" and (entry.title or entry.level == top)
        if not chapters or (starts and any(e.kind != "figure" for e in chapters[-1])):
            chapters.append([])
        chapters[-1].append(entry)
    return chapters


def _heading_tag(entry: Entry, has_title: bool) -> str:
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


def _layout(chapter: Sequence[Entry], has_title: bool) -> list[tuple[Entry, str]]:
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

    placed: list[tuple[Entry, str]] = []
    notes: list[Entry] = []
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


def build_content(
    entries: list[Entry],
    images: dict[str, bytes],
    *,
    name: str,
    title: str | None = None,
    authors: Sequence[str] = (),
    language: str | None = None,
) -> PdfContent:
    """Clean ``entries`` up and lay them out as a :class:`Book` (see the module docstring)."""
    entries = remove_furniture(entries)
    detect_footnotes_and_captions(entries)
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
