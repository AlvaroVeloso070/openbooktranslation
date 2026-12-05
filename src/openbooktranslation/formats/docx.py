"""DOCX (Word) books: a ``python-docx`` reader, an in-place writer and an EPUB export (E08).

**Reading.** The main document body is walked in order: paragraphs, tables (each paragraph of
a cell is a block) and block-level content controls. Headers, footers, footnotes, comments
and text boxes are not translated (yet).

- A ``Heading N`` / ``Title`` style (or an outline level) makes a ``heading`` block; level-1
  headings and titles start a new document (chapter), so a book is split into chapters the
  way the TXT and Markdown readers do it (``main``, or ``main-0000``, ``main-0001``, ...).
- Numbered or bulleted paragraphs are ``list_item`` blocks; other paragraphs are
  ``paragraph`` blocks (``caption`` for the ``Caption`` style, ``table_cell`` inside tables).
- Locators are element paths of the XHTML the paragraph maps to (``/html[1]/body[1]/h2[1]``,
  ``.../ol[1]/li[3]``, ``.../table[1]/tr[2]/td[1]/p[1]``), so the EPUB builder can lay the
  book out; the writer finds paragraphs again by re-reading the file in the same order.

**Inline content.** The most common run formatting of a paragraph is its *base* and needs no
placeholder. Runs formatted differently (bold, italic, superscript, another font, ...) become
``⟦n⟧…⟦/n⟧`` spans carrying the run properties (``rpr``); hyperlinks become ``a`` spans
(``href``). Tabs, line breaks, images, footnote references, fields, content controls,
equations and tracked deletions become void ``⟦n/⟧`` placeholders and are written back
unchanged. Bookmarks and comment ranges before the first or after the last text stay where
they are; inside the text they are void placeholders. Spell-check marks are dropped.

**Writing** (in place, like the EPUB writer): each translated paragraph keeps its paragraph
properties; its runs are rebuilt from the translation, every text run getting the run
properties of the span it is in (or the base). Paragraphs without a translation that differs
from the source are left untouched. The document's default language (``w:lang``) and the
core ``language`` property are set to the target language.
"""

from __future__ import annotations

import copy
import logging
import re
import zipfile
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast

import docx
from docx.document import Document as DocxDocument
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.exceptions import PackageNotFoundError
from lxml import etree

from openbooktranslation.formats.base import FormatOptions, WriteReport
from openbooktranslation.formats.epub.builder import build_epub, docx_formatting
from openbooktranslation.formats.epub.reader import check_archive
from openbooktranslation.formats.errors import BookMismatchError, InvalidBookError
from openbooktranslation.model import (
    Block,
    BlockKind,
    Book,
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
from openbooktranslation.xmlutil import XML_NS, Element, normalize_ws

logger = logging.getLogger(__name__)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"

_HEADING_STYLE = re.compile(r"^heading\s*([1-9])$", re.IGNORECASE)
_MAX_LEVEL = 6
_MAX_CORE_PROPERTY = 255
NON_BREAKING_HYPHEN = "\u2011"


def w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _wval(node: Element | None, default: str | None = None) -> str | None:
    if node is None:
        return default
    return node.get(w("val"), default)


# Paragraph children that only mark a position (no content).
_MARKERS = frozenset(
    {
        w("bookmarkStart"),
        w("bookmarkEnd"),
        w("commentRangeStart"),
        w("commentRangeEnd"),
        w("permStart"),
        w("permEnd"),
        w("moveFromRangeStart"),
        w("moveFromRangeEnd"),
        w("moveToRangeStart"),
        w("moveToRangeEnd"),
    }
)
# Paragraph children whose runs are read as if they were direct children.
_TRANSPARENT = frozenset({w("ins"), w("smartTag"), w("customXml"), w("moveTo")})
# Paragraph children that are dropped when a paragraph is rewritten.
_DROPPED = frozenset({w("proofErr")})
# Run children that are dropped when a run is rewritten.
_RUN_DROPPED = frozenset({w("rPr"), w("lastRenderedPageBreak")})


# ---------------------------------------------------------------- styles and numbering


@dataclass(frozen=True)
class _Style:
    name: str
    based_on: str | None
    outline: int | None
    numbered: bool


class _Styles:
    """Paragraph styles (heading levels, list styles) and numbering formats."""

    def __init__(self, document: DocxDocument) -> None:
        self.styles: dict[str, _Style] = {}
        styles_part = document.part.styles.element if _has_styles(document) else None
        if styles_part is not None:
            for node in styles_part.iter(w("style")):
                style_id = node.get(w("styleId"))
                if not style_id or node.get(w("type")) not in (None, "paragraph"):
                    continue
                ppr = node.find(w("pPr"))
                outline = _wval(ppr.find(w("outlineLvl"))) if ppr is not None else None
                self.styles[style_id] = _Style(
                    name=_wval(node.find(w("name")), style_id) or style_id,
                    based_on=_wval(node.find(w("basedOn"))),
                    outline=int(outline) if outline and outline.isdigit() else None,
                    numbered=ppr is not None and ppr.find(w("numPr")) is not None,
                )
        self.formats: dict[tuple[str, str], str] = {}
        numbering = _numbering_element(document)
        if numbering is not None:
            abstract: dict[str, dict[str, str]] = {}
            for node in numbering.iter(w("abstractNum")):
                levels = {
                    lvl.get(w("ilvl"), "0"): _wval(lvl.find(w("numFmt")), "decimal") or "decimal"
                    for lvl in node.iter(w("lvl"))
                }
                abstract[node.get(w("abstractNumId"), "")] = levels
            for node in numbering.iter(w("num")):
                levels = abstract.get(_wval(node.find(w("abstractNumId")), "") or "", {})
                for ilvl, fmt in levels.items():
                    self.formats[(node.get(w("numId"), ""), ilvl)] = fmt

    def _chain(self, style_id: str | None) -> Iterator[_Style]:
        seen: set[str] = set()
        while style_id and style_id in self.styles and style_id not in seen:
            seen.add(style_id)
            style = self.styles[style_id]
            yield style
            style_id = style.based_on

    def heading_level(self, style_id: str | None, ppr: Element | None) -> int | None:
        """1 for titles and level-1 headings, ..., ``None`` for body text."""
        if ppr is not None:
            outline = _wval(ppr.find(w("outlineLvl")))
            if outline and outline.isdigit() and int(outline) < 9:
                return int(outline) + 1
        for style in self._chain(style_id):
            name = style.name.strip().lower()
            if name == "title":
                return 1
            match = _HEADING_STYLE.match(name)
            if match:
                return int(match.group(1))
            if style.outline is not None and style.outline < 9:
                return style.outline + 1
        return None

    def style_name(self, style_id: str | None) -> str:
        style = self.styles.get(style_id or "")
        return style.name.strip().lower() if style else ""

    def is_title(self, style_id: str | None) -> bool:
        return any(style.name.strip().lower() == "title" for style in self._chain(style_id))

    def list_tag(self, style_id: str | None, ppr: Element | None) -> tuple[str, str] | None:
        """``("ul" | "ol", num_id)`` for list paragraphs, else ``None``."""
        numpr = ppr.find(w("numPr")) if ppr is not None else None
        if numpr is not None:
            num_id = _wval(numpr.find(w("numId")), "0") or "0"
            if num_id == "0":
                return None
            ilvl = _wval(numpr.find(w("ilvl")), "0") or "0"
            fmt = self.formats.get((num_id, ilvl), "bullet")
            return ("ul" if fmt in ("bullet", "none") else "ol", num_id)
        for style in self._chain(style_id):
            if style.numbered:
                return ("ol" if "number" in style.name.lower() else "ul", f"style:{style.name}")
            if "list bullet" in style.name.lower():
                return ("ul", f"style:{style.name}")
            if "list number" in style.name.lower():
                return ("ol", f"style:{style.name}")
        return None


def _has_styles(document: DocxDocument) -> bool:
    return any(rel.reltype == RT.STYLES for rel in document.part.rels.values())


def _numbering_element(document: DocxDocument) -> Element | None:
    for rel in document.part.rels.values():
        if rel.reltype == RT.NUMBERING and not rel.is_external:
            part = rel.target_part
            element: object = getattr(part, "element", None)
            if isinstance(element, Element):
                return element
            try:
                return etree.fromstring(
                    part.blob, etree.XMLParser(resolve_entities=False, no_network=True)
                )
            except etree.XMLSyntaxError:
                return None
    return None


# ---------------------------------------------------------------- paragraph atoms


AtomKind = Literal["text", "run_void", "element", "field", "marker"]


@dataclass
class _Atom:
    kind: AtomKind
    rpr: str = ""
    """Serialized run properties (``""`` when the run has none)."""
    text: str = ""
    run: Element | None = None
    node: Element | None = None
    """The run child (``run_void``) or the paragraph-level element (``element``, ``marker``)."""
    runs: list[Element] = field(default_factory=list[Element])
    """The runs of a complex field."""
    hyperlink: Element | None = None
    tag: str = ""
    attrs: dict[str, str] = field(default_factory=dict[str, str])


def _rpr_key(run: Element) -> str:
    rpr = run.find(w("rPr"))
    return etree.tostring(rpr, encoding="unicode") if rpr is not None else ""


def _field_type(run: Element) -> str | None:
    node = run.find(w("fldChar"))
    return node.get(w("fldCharType")) if node is not None else None


class _AtomReader:
    def __init__(self, document: DocxDocument) -> None:
        self.document = document

    def image(self, drawing: Element) -> dict[str, str] | None:
        blip = next(drawing.iter(f"{{{A_NS}}}blip"), None)
        rid = blip.get(f"{{{R_NS}}}embed") if blip is not None else None
        if not rid:
            return None
        part = self.document.part.related_parts.get(rid)
        if part is None:
            return None
        doc_pr = next(drawing.iter(f"{{{WP_NS}}}docPr"), None)
        alt = (doc_pr.get("descr") or doc_pr.get("title") or "") if doc_pr is not None else ""
        return {"src": str(part.partname).lstrip("/"), "alt": alt}

    def href(self, hyperlink: Element) -> str:
        rid = hyperlink.get(f"{{{R_NS}}}id")
        if rid:
            rel = self.document.part.rels.get(rid)
            if rel is not None and rel.is_external:
                return rel.target_ref
        anchor = hyperlink.get(w("anchor"))
        return f"#{anchor}" if anchor else ""

    def run_atoms(self, run: Element, hyperlink: Element | None) -> Iterator[_Atom]:
        rpr = _rpr_key(run)
        for child in run:
            tag = child.tag
            if tag in _RUN_DROPPED or not isinstance(tag, str):
                continue
            if tag == w("t"):
                if child.text:
                    yield _Atom("text", rpr, child.text, run=run, hyperlink=hyperlink)
                continue
            if tag == w("noBreakHyphen"):
                yield _Atom("text", rpr, NON_BREAKING_HYPHEN, run=run, hyperlink=hyperlink)
                continue
            if tag == w("softHyphen"):
                continue
            attrs: dict[str, str] = {}
            name = etree.QName(tag).localname
            if tag == w("tab"):
                name, attrs = "tab", {"text": "\t"}
            elif tag in (w("br"), w("cr")) and child.get(w("type"), "textWrapping") in (
                "textWrapping",
            ):
                name = "br"
            elif tag == w("drawing"):
                image = self.image(child)
                if image is not None:
                    name, attrs = "img", image
            yield _Atom(
                "run_void", rpr, run=run, node=child, hyperlink=hyperlink, tag=name, attrs=attrs
            )

    def atoms(self, parent: Element, hyperlink: Element | None = None) -> list[_Atom]:
        atoms: list[_Atom] = []
        field_runs: list[Element] = []
        depth = 0
        for child in parent:
            tag = child.tag
            if not isinstance(tag, str):
                continue
            if tag == w("pPr") or tag in _DROPPED:
                continue
            if tag == w("r"):
                kind = _field_type(child)
                if depth or kind == "begin":
                    field_runs.append(child)
                    if kind == "begin":
                        depth += 1
                    elif kind == "end":
                        depth -= 1
                    if depth == 0:
                        atoms.append(_field_atom(field_runs, hyperlink))
                        field_runs = []
                    continue
                atoms.extend(self.run_atoms(child, hyperlink))
            elif tag == w("hyperlink") and hyperlink is None:
                atoms.extend(self.atoms(child, child))
            elif tag in _TRANSPARENT:
                atoms.extend(self.atoms(child, hyperlink))
            elif tag in _MARKERS:
                atoms.append(_Atom("marker", node=child, hyperlink=hyperlink, tag="marker"))
            else:
                # python-docx elements repeat text in itertext(); read the w:t nodes instead
                text = "".join(t.text or "" for t in child.iter(w("t")))
                text = text if tag == w("fldSimple") else ""
                atoms.append(
                    _Atom(
                        "element",
                        node=child,
                        hyperlink=hyperlink,
                        tag=etree.QName(tag).localname,
                        attrs={"text": text} if text else {},
                    )
                )
        if field_runs:  # an unterminated field
            atoms.append(_field_atom(field_runs, hyperlink))
        return atoms


def _field_atom(runs: list[Element], hyperlink: Element | None) -> _Atom:
    """A complex field (``fldChar`` begin … end) as one opaque atom; its result is its text."""
    result: list[str] = []
    state = "code"
    depth = 0
    for run in runs:
        kind = _field_type(run)
        if kind == "begin":
            depth += 1
        elif kind == "end":
            depth -= 1
        elif kind == "separate" and depth == 1:
            state = "result"
        elif state == "result" and depth == 1:
            result.extend(t.text or "" for t in run.iter(w("t")))
    attrs = {"text": "".join(result)} if "".join(result) else {}
    return _Atom("field", runs=list(runs), hyperlink=hyperlink, tag="field", attrs=attrs)


# ---------------------------------------------------------------- encoding


@dataclass
class _SpanInfo:
    kind: Literal["format", "hyperlink", "void"]
    rpr: str = ""
    hyperlink: Element | None = None
    atom: _Atom | None = None


@dataclass
class _Encoded:
    source: str
    spans: list[InlineSpan]
    info: dict[int, _SpanInfo]
    base: str
    lead: list[Element]
    trail: list[Element]


def _semantic_tag(rpr: str) -> str:
    tags = docx_formatting(rpr) if rpr else []
    return tags[0] if tags else "span"


def _most_common(atoms: Sequence[_Atom]) -> str:
    weights: Counter[str] = Counter()
    for atom in atoms:
        weights[atom.rpr] += len(atom.text)
    return weights.most_common(1)[0][0] if weights else ""


def _encode(atoms: list[_Atom], reader: _AtomReader) -> _Encoded | None:
    texts = [i for i, atom in enumerate(atoms) if atom.kind == "text" and atom.text.strip()]
    if not texts:
        return None
    first, last = texts[0], texts[-1]
    lead = [a.node for a in atoms[:first] if a.kind == "marker" and a.node is not None]
    trail = [a.node for a in atoms[last + 1 :] if a.kind == "marker" and a.node is not None]
    body = [
        atom for i, atom in enumerate(atoms) if not (atom.kind == "marker" and not first < i < last)
    ]
    base = _most_common([a for a in body if a.kind == "text" and a.hyperlink is None])
    link_base: dict[int, str] = {}
    for atom in body:
        if atom.hyperlink is not None and id(atom.hyperlink) not in link_base:
            link_base[id(atom.hyperlink)] = _most_common(
                [a for a in body if a.kind == "text" and a.hyperlink is atom.hyperlink]
            )

    parts: list[str] = []
    spans: list[InlineSpan] = []
    info: dict[int, _SpanInfo] = {}
    open_link: tuple[Element, int] | None = None
    open_format: tuple[str, int] | None = None

    def new(kind: Literal["format", "hyperlink", "void"], tag: str, attrs: dict[str, str]) -> int:
        n = len(spans) + 1
        spans.append(InlineSpan(n=n, tag=tag, attrs=attrs, void=kind == "void"))
        return n

    def close_format() -> None:
        nonlocal open_format
        if open_format is not None:
            parts.append(placeholder("close", open_format[1]))
            open_format = None

    for atom in body:
        link = atom.hyperlink
        if (open_link[0] if open_link else None) is not link:
            close_format()
            if open_link is not None:
                parts.append(placeholder("close", open_link[1]))
                open_link = None
            if link is not None:
                inner = link_base.get(id(link), "")
                attrs = {"href": reader.href(link)}
                if inner:
                    attrs["rpr"] = inner
                n = new("hyperlink", "a", attrs)
                info[n] = _SpanInfo("hyperlink", rpr=inner, hyperlink=link)
                parts.append(placeholder("open", n))
                open_link = (link, n)
        if atom.kind in ("text", "run_void"):
            context_base = link_base.get(id(link), "") if link is not None else base
            wanted = atom.rpr if atom.rpr != context_base else None
            if (open_format[0] if open_format else None) != wanted:
                close_format()
                if wanted is not None:
                    n = new("format", _semantic_tag(wanted), {"rpr": wanted})
                    info[n] = _SpanInfo("format", rpr=wanted)
                    parts.append(placeholder("open", n))
                    open_format = (wanted, n)
        if atom.kind == "text":
            parts.append(escape(atom.text))
        else:
            n = new("void", atom.tag, dict(atom.attrs))
            info[n] = _SpanInfo("void", rpr=atom.rpr, atom=atom)
            parts.append(placeholder("void", n))
    close_format()
    if open_link is not None:
        parts.append(placeholder("close", open_link[1]))
    source = normalize_ws("".join(parts))
    if not strip_placeholders(source).strip():
        return None
    return _Encoded(source, spans, info, base, lead, trail)


# ---------------------------------------------------------------- body walk


@dataclass
class _Item:
    kind: BlockKind
    path: list[tuple[str, int]]
    paragraph: Element
    encoded: _Encoded | None
    starts_document: bool = False
    figure: bool = False
    """An image-only paragraph (only with ``include_figures``; not a block)."""

    @property
    def source(self) -> str:
        return self.encoded.source if self.encoded else ""


@dataclass
class _Counters:
    counts: dict[str, int] = field(default_factory=dict[str, int])
    list_key: str | None = None

    def next(self, tag: str) -> int:
        self.counts[tag] = self.counts.get(tag, 0) + 1
        return self.counts[tag]


class _Walker:
    def __init__(self, document: DocxDocument, include_figures: bool) -> None:
        self.document = document
        self.styles = _Styles(document)
        self.reader = _AtomReader(document)
        self.include_figures = include_figures
        self.items: list[_Item] = []
        self.counters = _Counters()

    def walk(self, container: Element, prefix: list[tuple[str, int]], in_table: bool) -> None:
        counters = self.counters if not prefix else _Counters()
        for child in container:
            tag = child.tag
            if tag == w("p"):
                self.paragraph(child, prefix, counters, in_table)
            elif tag == w("tbl"):
                counters.list_key = None
                self.table(child, [*prefix, ("table", counters.next("table"))])
            elif tag in (w("sdt"), w("customXml")):
                content = child.find(w("sdtContent")) if tag == w("sdt") else child
                if content is not None:
                    self.walk_inline_container(content, prefix, counters, in_table)

    def walk_inline_container(
        self,
        container: Element,
        prefix: list[tuple[str, int]],
        counters: _Counters,
        in_table: bool,
    ) -> None:
        for child in container:
            if child.tag == w("p"):
                self.paragraph(child, prefix, counters, in_table)
            elif child.tag == w("tbl"):
                counters.list_key = None
                self.table(child, [*prefix, ("table", counters.next("table"))])

    def table(self, table: Element, prefix: list[tuple[str, int]]) -> None:
        rows = [row for row in table if row.tag == w("tr")]
        for r, row in enumerate(rows, start=1):
            cells = [cell for cell in row if cell.tag == w("tc")]
            for c, cell in enumerate(cells, start=1):
                self.walk(cell, [*prefix, ("tr", r), ("td", c)], in_table=True)

    def paragraph(
        self,
        p: Element,
        prefix: list[tuple[str, int]],
        counters: _Counters,
        in_table: bool,
    ) -> None:
        ppr = p.find(w("pPr"))
        style_id = _wval(ppr.find(w("pStyle"))) if ppr is not None else None
        encoded = _encode(self.reader.atoms(p), self.reader)
        if encoded is None:
            if self.include_figures and any(True for _ in p.iter(w("drawing"))):
                atoms = [a for a in self.reader.atoms(p) if a.tag == "img"]
                if atoms:
                    spans = [
                        InlineSpan(n=i, tag="img", attrs=dict(a.attrs), void=True)
                        for i, a in enumerate(atoms, start=1)
                    ]
                    source = "".join(placeholder("void", s.n) for s in spans)
                    counters.list_key = None
                    path = [*prefix, ("figure", counters.next("figure"))]
                    figure = _Encoded(source, spans, {}, "", [], [])
                    self.items.append(_Item("other", path, p, figure, figure=True))
            return
        level = None if in_table else self.styles.heading_level(style_id, ppr)
        listing = None if level is not None else self.styles.list_tag(style_id, ppr)
        style = self.styles.style_name(style_id)
        kind: BlockKind
        if level is not None:
            counters.list_key = None
            tag = f"h{min(level, _MAX_LEVEL)}"
            path = [*prefix, (tag, counters.next(tag))]
            kind = "heading"
        elif listing is not None:
            list_tag, key = listing
            if counters.list_key != f"{list_tag}:{key}":
                counters.list_key = f"{list_tag}:{key}"
                counters.next(list_tag)
                counters.counts["li"] = 0
            path = [*prefix, (list_tag, counters.counts[list_tag]), ("li", counters.next("li"))]
            kind = "list_item"
        else:
            counters.list_key = None
            if "quote" in style and not in_table:
                path = [*prefix, ("blockquote", counters.next("blockquote")), ("p", 1)]
            else:
                path = [*prefix, ("p", counters.next("p"))]
            kind = "table_cell" if in_table else ("caption" if style == "caption" else "paragraph")
        starts = not prefix and level == 1
        self.items.append(_Item(kind, path, p, encoded, starts_document=starts))


def _load(path: Path, options: FormatOptions) -> DocxDocument:
    try:
        with zipfile.ZipFile(path) as archive:
            check_archive(archive, options.limits)
    except zipfile.BadZipFile as exc:
        raise InvalidBookError(f"{path.name} is not a valid DOCX (zip) file") from exc
    try:
        return docx.Document(str(path))
    except (PackageNotFoundError, KeyError, ValueError, etree.XMLSyntaxError) as exc:
        raise InvalidBookError(f"{path.name} is not a valid DOCX file: {exc}") from exc


def _items(document: DocxDocument, *, include_figures: bool = False) -> list[_Item]:
    walker = _Walker(document, include_figures)
    root: Element = document.element
    body = root.find(w("body"))
    if body is not None:
        walker.walk(body, [], in_table=False)
    return walker.items


def _groups(items: Sequence[_Item]) -> list[list[_Item]]:
    groups: list[list[_Item]] = []
    for item in items:
        if not groups or (item.starts_document and any(not i.figure for i in groups[-1])):
            groups.append([])
        groups[-1].append(item)
    return groups


def _locator(path: Sequence[tuple[str, int]], figure: bool) -> str:
    rendered = "/html[1]/body[1]" + "".join(f"/{tag}[{n}]" for tag, n in path)
    return rendered + "#0" if figure else rendered


def _book(path: Path, document: DocxDocument, items: Sequence[_Item]) -> Book:
    groups = _groups([item for item in items if not item.figure])
    documents: list[Document] = []
    for index, group in enumerate(groups):
        href = "main" if len(groups) == 1 else f"main-{index:04d}"
        blocks: list[Block] = []
        for seq, item in enumerate(group):
            assert item.encoded is not None  # noqa: S101 (figures were filtered out)
            blocks.append(
                Block(
                    id=make_block_id(index, seq),
                    document_href=href,
                    seq=seq,
                    locator=_locator(item.path, False),
                    kind=item.kind,
                    source=item.encoded.source,
                    spans=item.encoded.spans,
                    tokens=estimate_tokens(item.encoded.source),
                )
            )
        heading = next((b for b in blocks if b.kind == "heading"), None)
        title = strip_placeholders(heading.source) if heading else None
        documents.append(Document(index=index, href=href, title=title, blocks=blocks))
    core = document.core_properties
    first_heading = next((d.title for d in documents if d.title), None)
    title = (core.title or "").strip() or first_heading or path.stem
    authors = [a.strip() for a in re.split(r"[;,]", core.author or "") if a.strip()]
    return Book(
        format="docx",
        title=title,
        authors=authors,
        language=(core.language or "").strip() or _default_language(document),
        documents=documents,
    )


def _default_language(document: DocxDocument) -> str | None:
    if not _has_styles(document):
        return None
    root = document.part.styles.element
    lang = root.find(f"{w('docDefaults')}/{w('rPrDefault')}/{w('rPr')}/{w('lang')}")
    return _wval(lang)


def read_docx(path: Path, options: FormatOptions | None = None) -> Book:
    """Read a DOCX file into a :class:`Book` (see the module docstring)."""
    options = options or FormatOptions()
    document = _load(path, options)
    return _book(path, document, _items(document))


# ---------------------------------------------------------------- writing


def _matched(book: Book, items: Sequence[_Item]) -> list[tuple[Block, _Item]]:
    blocks = book.iter_blocks()
    texts = [item for item in items if not item.figure]
    if len(blocks) != len(texts):
        raise BookMismatchError("the book does not match the source file")
    pairs: list[tuple[Block, _Item]] = []
    for block, item in zip(blocks, texts, strict=True):
        if block.source != item.source or block.locator != _locator(item.path, False):
            raise BookMismatchError(f"block {block.id} does not match the source file")
        pairs.append((block, item))
    return pairs


def _rpr_element(rpr: str) -> Element | None:
    if not rpr:
        return None
    return etree.fromstring(rpr, etree.XMLParser(resolve_entities=False, no_network=True))


def _set_language(rpr: Element | None, language: str) -> None:
    if rpr is None:
        return
    lang = rpr.find(w("lang"))
    if lang is not None and lang.get(w("val")) is not None:
        lang.set(w("val"), language)


def _rewrite(item: _Item, text: str, language: str) -> None:
    """Replace the content of ``item``'s paragraph with the decoded ``text``."""
    encoded = item.encoded
    assert encoded is not None  # noqa: S101
    tokens = parse(text, encoded.spans)
    p = item.paragraph
    ppr = p.find(w("pPr"))
    for child in list(p):
        if child is not ppr:
            p.remove(child)
    for marker in encoded.lead:
        p.append(marker)

    containers: list[Element] = [p]
    formats: list[str] = [encoded.base]
    opened: list[Literal["format", "hyperlink"]] = []

    def add_run(rpr: str, content: Sequence[Element]) -> None:
        run = etree.SubElement(containers[-1], w("r"))
        props = _rpr_element(rpr)
        if props is not None:
            _set_language(props, language)
            run.append(props)
        for node in content:
            run.append(node)

    for token in tokens:
        if token.kind == "text":
            if not token.text:
                continue
            node = etree.Element(w("t"))
            node.text = token.text
            if token.text != token.text.strip() or "  " in token.text:
                node.set(f"{{{XML_NS}}}space", "preserve")
            add_run(formats[-1], [node])
            continue
        info = encoded.info[token.n]
        if token.kind == "open":
            if info.kind == "hyperlink" and info.hyperlink is not None:
                link = etree.SubElement(containers[-1], info.hyperlink.tag)
                for key, value in info.hyperlink.attrib.items():
                    link.set(key, value)
                containers.append(link)
                formats.append(info.rpr)
                opened.append("hyperlink")
            else:
                formats.append(info.rpr)
                opened.append("format")
        elif token.kind == "close":
            kind = opened.pop()
            formats.pop()
            if kind == "hyperlink":
                containers.pop()
        else:
            atom = info.atom
            assert atom is not None  # noqa: S101
            if atom.kind == "run_void" and atom.node is not None:
                add_run(atom.rpr, [copy.deepcopy(atom.node)])
            elif atom.kind == "field":
                for run in atom.runs:
                    containers[-1].append(copy.deepcopy(run))
            elif atom.node is not None:
                containers[-1].append(copy.deepcopy(atom.node))
    for marker in encoded.trail:
        p.append(marker)


def _set_document_language(document: DocxDocument, language: str) -> None:
    document.core_properties.language = language
    if not _has_styles(document):
        return
    root = cast(Element, document.part.styles.element)
    defaults = root.find(w("docDefaults"))
    if defaults is None:
        defaults = etree.Element(w("docDefaults"))
        root.insert(0, defaults)
    rpr_default = defaults.find(w("rPrDefault"))
    if rpr_default is None:
        rpr_default = etree.Element(w("rPrDefault"))
        defaults.insert(0, rpr_default)
    rpr = rpr_default.find(w("rPr"))
    if rpr is None:
        rpr = etree.SubElement(rpr_default, w("rPr"))
    lang = rpr.find(w("lang"))
    if lang is None:
        lang = etree.SubElement(rpr, w("lang"))
    lang.set(w("val"), language)


def write_docx(
    source_path: Path,
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str,
    options: FormatOptions | None = None,
) -> WriteReport:
    """Write a copy of the DOCX file with the translated paragraphs rewritten in place."""
    options = options or FormatOptions()
    document = _load(source_path, options)
    report = WriteReport()
    for block, item in _matched(book, _items(document)):
        text = translations.get(block.id)
        if text is None:
            report.untranslated.append(block.id)
            continue
        if text == block.source:
            continue
        try:
            _rewrite(item, text, target_language)
        except PlaceholderError as exc:
            logger.warning("invalid translation for block %s: %s", block.id, exc)
            report.invalid.append(block.id)
    _set_document_language(document, target_language)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(out_path))
    report.rewritten.append("word/document.xml")
    return report


def set_docx_metadata(path: Path, *, title: str, authors: Sequence[str]) -> None:
    """Set the title and the author (names joined with ``"; "``) in the core properties of
    the DOCX file at ``path`` (E16), in place."""
    try:
        document = docx.Document(str(path))
    except (PackageNotFoundError, KeyError, ValueError, etree.XMLSyntaxError) as exc:
        raise InvalidBookError(f"{path.name} is not a valid DOCX file: {exc}") from exc
    core = document.core_properties
    # python-docx refuses core properties longer than 255 characters.
    core.title = title[:_MAX_CORE_PROPERTY]
    core.author = "; ".join(authors)[:_MAX_CORE_PROPERTY]
    document.save(str(path))


# ---------------------------------------------------------------- EPUB export


def docx_images(document: DocxDocument) -> dict[str, bytes]:
    """The images of the main document, keyed like ``img`` spans (``word/media/...``)."""
    images: dict[str, bytes] = {}
    for rel in document.part.rels.values():
        if rel.reltype == RT.IMAGE and not rel.is_external:
            part = rel.target_part
            images[str(part.partname).lstrip("/")] = part.blob
    return images


def write_docx_as_epub(
    source_path: Path,
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str,
    options: FormatOptions | None = None,
) -> WriteReport:
    """Export a DOCX book as an EPUB built from the model (with its images)."""
    options = options or FormatOptions()
    document = _load(source_path, options)
    items = _items(document, include_figures=True)
    _matched(book, items)  # the stored book must still match the file
    blocks = iter(book.iter_blocks())
    documents: list[Document] = []
    for index, group in enumerate(_groups(items)):
        rendered: list[Block] = []
        for seq, item in enumerate(group):
            if item.figure and item.encoded is not None:
                rendered.append(
                    Block(
                        id=f"figure-{index:04d}-{seq:05d}",
                        document_href=f"main-{index:04d}",
                        seq=seq,
                        locator=_locator(item.path, True),
                        kind="other",
                        source=item.encoded.source,
                        spans=item.encoded.spans,
                        tokens=0,
                    )
                )
            else:
                rendered.append(next(blocks))
        title = next((strip_placeholders(b.source) for b in rendered if b.kind == "heading"), None)
        documents.append(
            Document(index=index, href=f"main-{index:04d}", title=title, blocks=rendered)
        )
    figures = {b.id: b.source for d in documents for b in d.blocks if b.id.startswith("figure-")}
    combined = {**figures, **translations}
    shaped = book.model_copy(update={"documents": documents})
    report = build_epub(
        shaped, combined, out_path, target_language, resources=docx_images(document)
    )
    report.untranslated = [i for i in report.untranslated if not i.startswith("figure-")]
    return report
