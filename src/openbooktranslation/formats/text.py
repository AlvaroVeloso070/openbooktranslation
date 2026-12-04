"""Plain-text (TXT) and Markdown books.

**TXT:** the file is split into documents at chapter heading lines (``FormatOptions
.chapter_patterns``); without any heading the whole file is one document, ``main``. Heading lines
are ``heading`` blocks; paragraphs (runs of lines separated by blank lines) are ``paragraph``
blocks.

**Markdown** (parsed with ``markdown-it-py``, CommonMark + tables + strikethrough): headings,
paragraphs, list items and block quotes become blocks; documents are split at level-1
headings. Emphasis, links, inline code, images and inline HTML are placeholdered (code, images
and HTML are opaque). Fenced and indented code, HTML blocks and tables are left untouched.

Both writers replace only the lines of translated blocks; every other line is copied as is.
A block's locator is its 1-based, inclusive line range, e.g. ``"12-15"``.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from markdown_it import MarkdownIt
from markdown_it.token import Token as MdToken

from openbooktranslation.formats.base import FormatOptions, WriteReport
from openbooktranslation.formats.errors import BookMismatchError
from openbooktranslation.model import (
    Block,
    BlockKind,
    Book,
    BookFormat,
    Document,
    InlineSpan,
    estimate_tokens,
    make_block_id,
)
from openbooktranslation.placeholders import (
    PlaceholderError,
    escape,
    parse,
    placeholder,
    strip_placeholders,
)
from openbooktranslation.xmlutil import normalize_ws

logger = logging.getLogger(__name__)

BOM = "﻿"


@dataclass
class _Source:
    lines: list[str]
    newline: str
    bom: bool

    def render(self) -> bytes:
        text = self.newline.join(self.lines)
        return ((BOM if self.bom else "") + text).encode("utf-8")


@dataclass
class _Item:
    """A block before ids are assigned, with what the writer needs to rebuild its lines."""

    kind: BlockKind
    start: int
    end: int
    """Line range ``[start, end)``, 0-based."""
    source: str
    spans: list[InlineSpan] = field(default_factory=list[InlineSpan])
    starts_document: bool = False
    prefix: str = ""
    """Text kept before the translation on the first line (indent, list or quote markers)."""


def _load(path: Path) -> _Source:
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        logger.warning("%s is not valid UTF-8; reading it as Latin-1", path.name)
        text = data.decode("latin-1")
    bom = text.startswith(BOM)
    if bom:
        text = text[1:]
    newline = "\r\n" if "\r\n" in text else "\n"
    return _Source(text.replace("\r\n", "\n").split("\n"), newline, bom)


def _book(fmt: BookFormat, path: Path, items: Sequence[_Item], title: str | None) -> Book:
    groups: list[list[_Item]] = []
    for item in items:
        if item.starts_document or not groups:
            groups.append([])
        groups[-1].append(item)
    documents: list[Document] = []
    for index, group in enumerate(groups):
        href = "main" if len(groups) == 1 else f"main-{index:04d}"
        blocks = [
            Block(
                id=make_block_id(index, seq),
                document_href=href,
                seq=seq,
                locator=f"{item.start + 1}-{item.end}",
                kind=item.kind,
                source=item.source,
                spans=item.spans,
                tokens=estimate_tokens(item.source),
            )
            for seq, item in enumerate(group)
        ]
        heading = next((b for b in blocks if b.kind == "heading"), None)
        doc_title = strip_placeholders(heading.source) if heading else None
        documents.append(Document(index=index, href=href, title=doc_title, blocks=blocks))
    return Book(format=fmt, title=title or path.stem, documents=documents)


def _pending(
    book: Book, items: Sequence[_Item], translations: Mapping[str, str], report: WriteReport
) -> list[tuple[Block, _Item, str]]:
    blocks = book.iter_blocks()
    if len(blocks) != len(items):
        raise BookMismatchError("the book does not match the source file")
    pending: list[tuple[Block, _Item, str]] = []
    for block, item in zip(blocks, items, strict=True):
        if block.source != item.source or block.locator != f"{item.start + 1}-{item.end}":
            raise BookMismatchError(f"block {block.id} does not match the source file")
        text = translations.get(block.id)
        if text is None:
            report.untranslated.append(block.id)
        elif text != block.source:
            pending.append((block, item, text))
    return pending


def _write(
    source: _Source,
    pending: Sequence[tuple[Block, _Item, str]],
    render: Callable[[str, _Item], str],
    out_path: Path,
    report: WriteReport,
) -> None:
    lines = list(source.lines)
    for block, item, text in sorted(pending, key=lambda entry: entry[1].start, reverse=True):
        try:
            rendered = render(text, item)
        except PlaceholderError as exc:
            logger.warning("invalid translation for block %s: %s", block.id, exc)
            report.invalid.append(block.id)
            continue
        lines[item.start : item.end] = [item.prefix + rendered]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(_Source(lines, source.newline, source.bom).render())
    report.rewritten.append(out_path.name)


# ---------------------------------------------------------------- TXT


def _txt_items(source: _Source, patterns: Sequence[str]) -> list[_Item]:
    compiled = [re.compile(pattern, re.IGNORECASE) for pattern in patterns]

    def is_heading(line: str) -> bool:
        stripped = line.strip()
        return bool(stripped) and any(p.search(stripped) for p in compiled)

    lines = source.lines
    items: list[_Item] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        indent = line[: len(line) - len(line.lstrip())]
        if is_heading(line):
            text = escape(normalize_ws(line))
            items.append(_Item("heading", i, i + 1, text, starts_document=True, prefix=indent))
            i += 1
            continue
        j = i
        while j < len(lines) and lines[j].strip() and not is_heading(lines[j]):
            j += 1
        text = escape(normalize_ws(" ".join(lines[i:j])))
        items.append(_Item("paragraph", i, j, text, prefix=indent))
        i = j
    return items


def read_txt(path: Path, options: FormatOptions | None = None) -> Book:
    options = options or FormatOptions()
    items = _txt_items(_load(path), options.chapter_patterns)
    return _book("txt", path, items, None)


def _render_plain(text: str, item: _Item) -> str:
    return "".join(token.text for token in parse(text, item.spans))


def write_txt(
    source_path: Path,
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str,
    options: FormatOptions | None = None,
) -> WriteReport:
    """Write a copy of the TXT file with translated paragraphs (one line each)."""
    options = options or FormatOptions()
    source = _load(source_path)
    report = WriteReport()
    pending = _pending(book, _txt_items(source, options.chapter_patterns), translations, report)
    _write(source, pending, _render_plain, out_path, report)
    return report


# ---------------------------------------------------------------- Markdown

_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>&~|])")
_MD_LINE_START = re.compile(r"^(?:[#>+=-]|(\d+)([.)]))")
_NEEDS_ANGLE = re.compile(r"[\s()<>]")


def _parser() -> MarkdownIt:
    return MarkdownIt("commonmark").enable(["table", "strikethrough"])


def _code_span(markup: str, content: str) -> str:
    padded = (
        content.startswith("`")
        or content.endswith("`")
        or (content.startswith(" ") and content.endswith(" ") and content.strip() != "")
    )
    return f"{markup} {content} {markup}" if padded else f"{markup}{content}{markup}"


def _md_inline(children: Sequence[MdToken]) -> tuple[str, list[InlineSpan]]:
    parts: list[str] = []
    spans: list[InlineSpan] = []
    stack: list[int] = []

    def new_span(
        tag: str, *, void: bool, attrs: dict[str, str] | None = None, raw: str | None = None
    ) -> int:
        n = len(spans) + 1
        spans.append(InlineSpan(n=n, tag=tag, attrs=attrs or {}, void=void, raw=raw))
        parts.append(placeholder("void" if void else "open", n))
        return n

    i = 0
    while i < len(children):
        token = children[i]
        kind = token.type
        if kind == "softbreak":
            parts.append("\n")
        elif kind == "hardbreak":
            new_span("br", void=True)
        elif kind in ("em_open", "strong_open", "s_open"):
            stack.append(new_span(token.tag, void=False, attrs={"markup": token.markup}))
        elif kind == "link_open" and token.markup == "autolink":
            j = i + 1
            label: list[str] = []
            while j < len(children) and children[j].type != "link_close":
                label.append(children[j].content)
                j += 1
            new_span("a", void=True, raw=f"<{''.join(label)}>")
            i = j
        elif kind == "link_open":
            attrs = {"href": str(token.attrGet("href") or "")}
            title = token.attrGet("title")
            if title:
                attrs["title"] = str(title)
            stack.append(new_span("a", void=False, attrs=attrs))
        elif kind.endswith("_close") and stack:
            parts.append(placeholder("close", stack.pop()))
        elif kind == "code_inline":
            new_span("code", void=True, raw=_code_span(token.markup, token.content))
        elif kind == "image":
            src = str(token.attrGet("src") or "")
            title = token.attrGet("title")
            title_part = f' "{title}"' if title else ""
            new_span("img", void=True, raw=f"![{token.content}]({src}{title_part})")
        elif kind == "html_inline":
            new_span("html", void=True, raw=token.content)
        else:
            parts.append(escape(token.content))
        i += 1
    return normalize_ws("".join(parts)), spans


def _first_line_prefix(line: str, content: str) -> str:
    first = content.split("\n", 1)[0].rstrip()
    stripped = line.rstrip()
    if first and stripped.endswith(first):
        return stripped[: len(stripped) - len(first)]
    index = line.find(first) if first else -1
    if index >= 0:
        return line[:index]
    return line[: len(line) - len(line.lstrip())]


def _md_items(source: _Source) -> list[_Item]:
    tokens = _parser().parse("\n".join(source.lines))
    items: list[_Item] = []
    containers: list[str] = []
    for index, token in enumerate(tokens):
        if token.nesting == 1:
            containers.append(token.type)
        elif token.nesting == -1 and containers:
            containers.pop()
        if token.type != "inline" or not containers or token.map is None:
            continue
        parent = tokens[index - 1]
        if parent.type == "heading_open":
            kind: BlockKind = "heading"
        elif parent.type == "paragraph_open":
            kind = "list_item" if "list_item_open" in containers[-2:-1] else "paragraph"
        else:  # table cells
            continue
        source_text, spans = _md_inline(token.children or [])
        if not strip_placeholders(source_text).strip():
            continue
        start, end = token.map
        items.append(
            _Item(
                kind,
                start,
                end,
                source_text,
                spans,
                starts_document=parent.tag == "h1",
                prefix=_first_line_prefix(source.lines[start], token.content),
            )
        )
    return items


def read_md(path: Path, options: FormatOptions | None = None) -> Book:
    items = _md_items(_load(path))
    title = next(
        (strip_placeholders(i.source) for i in items if i.kind == "heading" and i.starts_document),
        None,
    )
    return _book("md", path, items, title)


def _md_open(span: InlineSpan) -> str:
    return "[" if span.tag == "a" else span.attrs.get("markup", "")


def _md_close(span: InlineSpan) -> str:
    if span.tag != "a":
        return span.attrs.get("markup", "")
    href = span.attrs.get("href", "")
    if _NEEDS_ANGLE.search(href):
        href = f"<{href}>"
    title = span.attrs.get("title")
    title_part = ' "' + title.replace('"', '\\"') + '"' if title else ""
    return f"]({href}{title_part})"


def _render_md(text: str, item: _Item) -> str:
    by_n = {span.n: span for span in item.spans}
    out: list[str] = []
    for token in parse(text, item.spans):
        if token.kind == "text":
            out.append(_MD_SPECIAL.sub(r"\\\1", token.text.replace("\n", " ")))
        elif token.kind == "open":
            out.append(_md_open(by_n[token.n]))
        elif token.kind == "close":
            out.append(_md_close(by_n[token.n]))
        else:
            span = by_n[token.n]
            out.append(span.raw if span.raw is not None else "\\\n")
    rendered = "".join(out)
    if item.kind != "heading":
        match = _MD_LINE_START.match(rendered)
        if match is not None:
            cut = match.start(2) if match.group(2) else 0
            rendered = rendered[:cut] + "\\" + rendered[cut:]
    return rendered


def write_md(
    source_path: Path,
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str,
    options: FormatOptions | None = None,
) -> WriteReport:
    """Write a copy of the Markdown file with translated blocks (one line each)."""
    source = _load(source_path)
    report = WriteReport()
    pending = _pending(book, _md_items(source), translations, report)
    _write(source, pending, _render_md, out_path, report)
    return report
