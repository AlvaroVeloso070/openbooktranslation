"""E-reader optimization pass for exported EPUBs (E11, ADR 0008).

:func:`optimize_epub` takes an EPUB written by any of the EPUB writers (in-place rewrite,
builder, bilingual) and writes a copy that Kindle (Send to Kindle) and Kobo handle well:

- **Hygiene.** Every XHTML document gets an XML declaration with its encoding (Send to
  Kindle garbles accented letters without one) and the book's language on its root element.
  ``dcterms:modified`` is set to now, and the book gets its own stable identifier (the
  original one moves to ``dc:source``), so a translation never replaces the original in a
  device library. ``img`` elements without ``src`` are removed, and links to a ``body`` id
  point to the file instead.
- **EPUB 2 → EPUB 3** (``upgrade_epub2``). OPF 2 attributes become ``meta refines``,
  documents get the HTML5 doctype, and a navigation document is built from the NCX, which is
  kept for older readers.
- **Navigation.** An EPUB 3 book without NCX gets one. Landmarks and the OPF ``guide`` get
  the cover and the start of the text, so "Go to beginning" opens the text.
- **Cover.** The cover image is found (or the user's image is used), normalized for
  e-readers (:mod:`.cover`), marked with ``properties="cover-image"`` and
  ``<meta name="cover">``, and shown by a full-screen SVG-wrapped cover page.
- **Page numbers.** Page breaks are generated from the text (``chars_per_page``
  characters per page, each spine document starting a new page) and listed in a
  ``page-list`` navigation and the NCX ``pageList``. Kindle then shows "Page x of y"
  instead of locations. Page markers that came with the source are neutralized: their
  numbers belong to another edition.

Everything this pass adds uses ids and file names that start with ``obt-``, and running it on
its own output gives the same output again.
"""

from __future__ import annotations

import logging
import posixpath
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote, unquote, urldefrag, urlparse

from lxml import etree
from pydantic import BaseModel, ConfigDict, Field

from openbooktranslation.formats.epub.cover import (
    EXTENSIONS,
    CoverError,
    PreparedCover,
    cover_page,
    prepare_cover,
)
from openbooktranslation.formats.epub.ncx import NCX_MEDIA_TYPE, NCX_NS
from openbooktranslation.formats.epub.reader import (
    DC_NS,
    XHTML_MEDIA_TYPES,
    open_archive,
    open_package,
    resolve_href,
)
from openbooktranslation.formats.epub.writer import write_archive
from openbooktranslation.formats.errors import UnsafeBookError
from openbooktranslation.xmlutil import (
    EPUB_NS,
    XHTML_NS,
    XML_NS,
    Element,
    ParsedDocument,
    close_empty_xhtml_elements,
    local_name,
    normalize_ws,
    parse_document,
    parse_xml,
    serialize_document,
    split_prolog,
)

logger = logging.getLogger(__name__)

OPF_NS = "http://www.idpf.org/2007/opf"
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
MATHML_NS = "http://www.w3.org/1998/Math/MathML"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"

DEFAULT_CHARS_PER_PAGE = 1850
"""Characters per generated page (the size Kindle uses for its approximate page numbers)."""

PAGE_ID_PREFIX = "obt-page-"
NAV_NAME = "obt-nav.xhtml"
NCX_NAME = "obt-toc.ncx"
COVER_PAGE_NAME = "obt-cover.xhtml"
COVER_IMAGE_STEM = "obt-cover"
SOURCE_ID = "obt-source"

BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "caption",
        "dd",
        "div",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "li",
        "p",
        "pre",
        "section",
        "td",
        "th",
    }
)
"""Elements that hold a block of text. Page breaks go at the start of the innermost ones."""

NO_PHRASING_CHILDREN = frozenset(
    {
        "colgroup",
        "datalist",
        "details",
        "dl",
        "hgroup",
        "menu",
        "ol",
        "optgroup",
        "select",
        "table",
        "tbody",
        "tfoot",
        "thead",
        "tr",
        "ul",
    }
)
"""Elements whose children cannot include a ``span``: page markers go inside the block."""

XHTML11_FLOW_CONTAINERS = frozenset({"dd", "del", "div", "ins", "li", "td", "th"})
"""XHTML 1.1 (EPUB 2) elements that take a ``span`` next to blocks (``body`` does not)."""

FRONT_MATTER_TYPES = frozenset(
    {"cover", "titlepage", "toc", "frontmatter", "copyright-page", "halftitlepage"}
)

_DOCTYPE = re.compile(rb"<!DOCTYPE[^>\[]*(\[[^\]]*\])?\s*>", re.IGNORECASE)
_XML_DECLARATION = b'<?xml version="1.0" encoding="utf-8"?>\n'
_BOM = b"\xef\xbb\xbf"

PageNumbers = Literal["synthetic", "off"]
CoverStatus = Literal["found", "custom", "none"]


class EreaderOptions(BaseModel):
    """How :func:`optimize_epub` changes the book."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_numbers: PageNumbers = "synthetic"
    """``synthetic``: generate page breaks from the text; ``off``: leave pagination alone."""
    chars_per_page: int = Field(default=DEFAULT_CHARS_PER_PAGE, ge=500, le=10_000)
    normalize_cover: bool = True
    """Re-encode a cover that e-readers may not show (CMYK, progressive, EXIF, too large)."""
    upgrade_epub2: bool = True
    """Turn EPUB 2 books into EPUB 3, so readers find the page list."""


class EreaderReport(BaseModel):
    """What :func:`optimize_epub` did."""

    pages: int | None = None
    """Number of generated pages (``None`` when page numbers are off)."""
    cover: CoverStatus = "none"
    upgraded_from_epub2: bool = False
    warnings: list[str] = Field(default_factory=list[str])


@dataclass
class _Doc:
    path: str
    parsed: ParsedDocument
    original: bytes
    new: bool = False


@dataclass
class _CoverFound:
    path: str
    page: str | None = None
    """A page that shows only this image (the book's cover page)."""


@dataclass
class _Page:
    path: str
    id: str
    label: int


@dataclass
class _TocEntry:
    label: str
    target: str
    """Archive path, with ``#fragment`` when there is one."""
    children: list[_TocEntry] = field(default_factory=list["_TocEntry"])


def optimize_epub(
    source: Path,
    out: Path,
    options: EreaderOptions | None = None,
    *,
    language: str,
    cover: bytes | None = None,
    bilingual: bool = False,
    now: datetime | None = None,
) -> EreaderReport:
    """Write an e-reader friendly copy of the EPUB ``source`` to ``out``.

    ``language`` is the language of the text (the translation's). ``cover`` is a cover image
    chosen by the user; it replaces the book's own cover. ``bilingual`` keeps each document's
    language (the original text stays in it) and gives the book an identifier of its own.
    ``now`` (default: the current time) goes into ``dcterms:modified``.
    """
    options = options or EreaderOptions()
    with open_archive(source) as archive:
        pass_ = _Optimizer(archive, options, language, bilingual, now or datetime.now(UTC))
        report = pass_.run(cover)
        pass_.write(out)
    return report


@dataclass(frozen=True)
class EpubInspection:
    """What the library shows of an EPUB (E12): its cover and its reading-order documents."""

    cover: PreparedCover | None
    """The book's own cover, normalized like an export's (``None``: no cover found, or an
    image e-readers cannot use, such as SVG)."""
    linear: list[str]
    """Archive paths of the linear spine documents, in reading order."""
    cover_page: str | None = None
    """Archive path of the book's own cover page: a page that shows only the cover image
    (``None`` when there is none). Found even when the image cannot be used as ``cover``."""
    cover_image: str | None = None
    """Archive path of the book's own cover image (``None``: no cover found). Found even when
    the image cannot be used as ``cover``, such as an SVG cover (the PDF export shows it)."""


def inspect_epub(source: Path) -> EpubInspection:
    """Find the cover (with the same detection as :func:`optimize_epub`) and the linear spine
    of the EPUB ``source``, without writing anything."""
    with open_archive(source) as archive:
        pass_ = _Optimizer(archive, EreaderOptions(), "und", False, datetime.now(UTC))
        return pass_.inspect()


_MEDIA_TYPE = re.compile(r"^[\w!#$&+^-]+/[\w!#$&+^-]+")
_BLOCK_ALIGN = frozenset(
    {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th", "tr", "caption", "col"}
    | {"colgroup", "tbody", "thead", "tfoot", "hr", "legend"}
)
_NOT_SIZED = frozenset({"img", "canvas", "video", "iframe", "object", "embed", "input"})
_RENAMED = {
    "center": ("div", "text-align: center;"),
    "big": ("span", "font-size: larger;"),
    "tt": ("span", "font-family: monospace;"),
    "strike": ("s", ""),
    "font": ("span", ""),
    "acronym": ("abbr", ""),
}


def _add_style(node: Element, rule: str) -> None:
    style = (node.get("style") or "").strip()
    node.set("style", f"{style.rstrip(';')}; {rule}" if style else rule)


def _css_length(value: str) -> str:
    value = value.strip()
    return f"{value}px" if value.isdigit() else value


def _convert_presentational(root: Element) -> None:
    """HTML 4 presentational attributes and elements that HTML5 dropped, turned into the CSS
    that keeps their look (Project Gutenberg books carry many of them)."""
    for node in root.iter():
        if not isinstance(node.tag, str) or not _is_html_element(node):
            continue
        name = local_name(node)
        attrib = node.attrib
        align = attrib.pop("align", None)
        if align is not None:
            value = align.lower()
            if name in ("img", "object"):
                if value in ("left", "right"):
                    _add_style(node, f"float: {value};")
                elif value in ("top", "middle", "bottom"):
                    _add_style(node, f"vertical-align: {value};")
            elif name == "table":
                if value == "center":
                    _add_style(node, "margin-left: auto; margin-right: auto;")
                elif value in ("left", "right"):
                    _add_style(node, f"float: {value};")
            elif name in _BLOCK_ALIGN and value in ("left", "right", "center", "justify"):
                _add_style(node, f"text-align: {value};")
        valign = attrib.pop("valign", None)
        if valign and valign.lower() in ("top", "middle", "bottom", "baseline"):
            _add_style(node, f"vertical-align: {valign.lower()};")
        bgcolor = attrib.pop("bgcolor", None)
        if bgcolor:
            _add_style(node, f"background-color: {bgcolor};")
        if name not in _NOT_SIZED:
            for attr in ("width", "height"):
                value = attrib.pop(attr, None)
                if value:
                    _add_style(node, f"{attr}: {_css_length(value)};")
        if attrib.pop("nowrap", None) is not None:
            _add_style(node, "white-space: nowrap;")
        if name == "table":
            border = attrib.get("border")
            if border not in (None, "", "1"):
                if border.isdigit() and int(border) > 0:
                    attrib["border"] = "1"
                else:
                    del attrib["border"]
            spacing = attrib.pop("cellspacing", None)
            if spacing:
                _add_style(node, f"border-spacing: {_css_length(spacing)};")
            for attr in ("cellpadding", "frame", "rules"):
                attrib.pop(attr, None)
        elif name == "img":
            for attr in ("border", "hspace", "vspace"):
                attrib.pop(attr, None)
        elif name == "br":
            clear = attrib.pop("clear", None)
            if clear:
                _add_style(node, f"clear: {'both' if clear.lower() == 'all' else clear.lower()};")
        elif name in ("ul", "ol", "li", "dl"):
            attrib.pop("compact", None)
            parent = node.getparent()
            if name == "ul" or (name == "li" and parent is not None and local_name(parent) == "ul"):
                kind = attrib.pop("type", None)
                if kind:
                    _add_style(node, f"list-style-type: {kind.lower()};")
        elif name == "hr":
            for attr in ("noshade", "size"):
                attrib.pop(attr, None)
    for node in list(root.iter()):
        if not isinstance(node.tag, str) or not _is_html_element(node):
            continue
        renamed = _RENAMED.get(local_name(node))
        if renamed is None:
            continue
        is_font = local_name(node) == "font"
        namespace = etree.QName(node).namespace
        node.tag = f"{{{namespace}}}{renamed[0]}" if namespace else renamed[0]
        if is_font:
            color = node.attrib.pop("color", None)
            for attr in ("size", "face"):
                node.attrib.pop(attr, None)
            if color:
                _add_style(node, f"color: {color};")
        if renamed[1]:
            _add_style(node, renamed[1])


def _xhtml(tag: str) -> str:
    return f"{{{XHTML_NS}}}{tag}"


def _is_html_element(node: Element) -> bool:
    tag = node.tag
    return isinstance(tag, str) and (tag.startswith(f"{{{XHTML_NS}}}") or not tag.startswith("{"))


def _epub_types(node: Element) -> list[str]:
    value = node.get(f"{{{EPUB_NS}}}type") or node.get("epub:type") or ""
    return value.split()


def _remove(node: Element, *, keep_space: bool = True) -> None:
    """Remove ``node`` and keep its tail text (a whitespace-only tail only with
    ``keep_space``: between inline elements it separates words)."""
    parent = node.getparent()
    if parent is None:  # pragma: no cover - never called on a root
        return
    tail = node.tail or ""
    previous = node.getprevious()
    if not keep_space and not tail.strip():
        if previous is not None and node.getnext() is None:
            previous.tail = tail  # the indentation of the parent's end tag
        parent.remove(node)
        return
    if previous is not None:
        previous.tail = (previous.tail or "") + tail or None
    else:
        parent.text = (parent.text or "") + tail or None
    parent.remove(node)


def _relative(from_path: str, to_path: str) -> str:
    """URL-encoded href from the document ``from_path`` to the archive path ``to_path``."""
    target, _, fragment = to_path.partition("#")
    start = posixpath.dirname(from_path) or "."
    href = quote(posixpath.relpath(target, start), safe="/")
    return f"{href}#{fragment}" if fragment else href


def _free_id(base: str, taken: set[str]) -> str:
    candidate, counter = base, 2
    while candidate in taken:
        candidate, counter = f"{base}-{counter}", counter + 1
    taken.add(candidate)
    return candidate


def _child(parent: Element, name: str) -> Element | None:
    return next((node for node in parent if local_name(node) == name), None)


def _indent(parent: Element, node: Element, last: Element | None) -> None:
    """Indent ``node``, just appended to ``parent`` after ``last``, like its siblings."""
    if last is not None:
        node.tail = last.tail
        last.tail = parent.text or "\n"
    else:
        depth = sum(1 for _ in parent.iterancestors())
        parent.text = "\n" + "  " * (depth + 1)
        node.tail = "\n" + "  " * depth


def _children(node: Element | None) -> list[Element]:
    return [] if node is None else list(node)


def _text_length(node: Element) -> int:
    return len(normalize_ws("".join(node.itertext())))


class _Optimizer:
    def __init__(
        self,
        archive: zipfile.ZipFile,
        options: EreaderOptions,
        language: str,
        bilingual: bool,
        now: datetime,
    ) -> None:
        self.archive = archive
        self.options = options
        self.language = language
        self.bilingual = bilingual
        self.now = now
        self.package = open_package(archive)
        self.opf_path = self.package.opf_path
        data = archive.read(self.opf_path)
        self.opf_prolog, self.opf_epilog = split_prolog(data)
        self.opf_original = data
        self.opf = parse_xml(data)
        self.opf_encoding = self.opf.getroottree().docinfo.encoding or "UTF-8"
        self.ns = etree.QName(self.opf).namespace or OPF_NS
        self.files: dict[str, bytes] = {}
        self.docs: dict[str, _Doc] = {}
        self.ncx_path: str | None = None
        self.ncx: Element | None = None
        self.ncx_prolog = b""
        self.ncx_epilog = b""
        self.ncx_original: bytes | None = None
        self.nav_path: str | None = None
        self.report = EreaderReport()
        self.epub3 = not (self.opf.get("version") or "3.0").startswith("2")
        self.ids = {node.get("id") or "" for node in self.opf.iter() if isinstance(node.tag, str)}

    # ------------------------------------------------------------ OPF helpers

    def _opf_child(self, name: str) -> Element | None:
        return _child(self.opf, name)

    def _new(self, parent: Element, name: str, attrib: dict[str, str] | None = None) -> Element:
        """A new OPF element appended to ``parent``, indented like its siblings.

        It is created in place (not moved there): lxml would otherwise give it the nearest
        prefix of the OPF namespace (``opf:meta``) instead of the default namespace.
        """
        last = parent[-1] if len(parent) else None
        node = etree.SubElement(parent, f"{{{self.ns}}}{name}", attrib or {}, nsmap={None: self.ns})
        _indent(parent, node, last)
        return node

    def _section(self, name: str) -> Element:
        node = self._opf_child(name)
        if node is None:
            node = self._new(self.opf, name)
        return node

    def _items(self) -> list[Element]:
        manifest = self._opf_child("manifest")
        return [] if manifest is None else [n for n in manifest if local_name(n) == "item"]

    def _item_path(self, item: Element) -> str | None:
        href = item.get("href")
        if not href:
            return None
        try:
            return resolve_href(self.opf_path, href)
        except UnsafeBookError:
            return None

    def _item_by_path(self, path: str) -> Element | None:
        return next((item for item in self._items() if self._item_path(item) == path), None)

    def _item_by_id(self, item_id: str) -> Element | None:
        return next((item for item in self._items() if item.get("id") == item_id), None)

    def _add_item(self, base_id: str, path: str, media_type: str) -> Element:
        item = self._item_by_path(path)
        if item is None:
            item = self._new(
                self._section("manifest"),
                "item",
                {
                    "id": _free_id(base_id, self.ids),
                    "href": _relative(self.opf_path, path),
                    "media-type": media_type,
                },
            )
        else:
            item.set("media-type", media_type)
        return item

    def _set_property(self, item: Element, name: str, on: bool) -> None:
        properties = (item.get("properties") or "").split()
        if on and name not in properties:
            properties.append(name)
        elif not on and name in properties:
            properties.remove(name)
        if properties:
            item.set("properties", " ".join(properties))
        elif "properties" in item.attrib:
            del item.attrib["properties"]

    def _spine_refs(self) -> list[tuple[Element, str]]:
        """``(itemref, path)`` of the XHTML spine documents, in reading order."""
        spine = self._opf_child("spine")
        refs: list[tuple[Element, str]] = []
        if spine is None:
            return refs
        for itemref in spine:
            if local_name(itemref) != "itemref":
                continue
            item = self._item_by_id(itemref.get("idref") or "")
            if item is None or (item.get("media-type") or "") not in XHTML_MEDIA_TYPES:
                continue
            path = self._item_path(item)
            if path is not None and path in self.docs:
                refs.append((itemref, path))
        return refs

    def _linear(self) -> list[str]:
        paths: list[str] = []
        for itemref, path in self._spine_refs():
            if (itemref.get("linear") or "yes").strip() != "no" and path not in paths:
                paths.append(path)
        return paths

    def _metadata(self) -> Element:
        return self._section("metadata")

    def _dc(self, name: str) -> list[Element]:
        return list(self._metadata().iter(f"{{{DC_NS}}}{name}"))

    # ------------------------------------------------------------ run

    def run(self, cover: bytes | None) -> EreaderReport:
        self._load_documents()
        self._load_ncx()
        if not self.epub3 and self.options.upgrade_epub2:
            self._upgrade()
        self._hygiene()
        self._identifier()
        if self.epub3:
            self._modified()
        cover_page_path = self._cover(cover)
        if self.epub3:
            self._ensure_nav()
        self._ensure_ncx()
        bodymatter = self._bodymatter(cover_page_path)
        if self.epub3:
            self._landmarks(cover_page_path, bodymatter)
        self._guide(cover_page_path, bodymatter)
        if self.options.page_numbers == "synthetic":
            self._paginate()
        if self.ncx is not None:
            self._renumber_ncx()
        if self.epub3:
            self._content_properties()
        return self.report

    def inspect(self) -> EpubInspection:
        self._load_documents()
        found = self._find_cover()
        data = self._read(found.path) if found is not None else None
        cover: PreparedCover | None = None
        if data is not None:
            try:
                cover = prepare_cover(data, normalize=self.options.normalize_cover)
            except CoverError as exc:
                logger.info("the book's cover cannot be shown: %s", exc)
        return EpubInspection(
            cover=cover,
            linear=self._linear(),
            cover_page=found.page if found is not None else None,
            cover_image=found.path if found is not None else None,
        )

    def _load_documents(self) -> None:
        for item in self._items():
            path = self._item_path(item)
            media_type = (item.get("media-type") or "").strip().lower()
            if path is None or media_type not in XHTML_MEDIA_TYPES:
                continue
            if path not in self.package.names or path in self.docs:
                continue
            data = self.archive.read(path)
            doc = _Doc(path, parse_document(data, name=path), data)
            self.docs[path] = doc
            if media_type == "text/html" and not doc.parsed.is_html:
                # Well-formed XHTML declared as HTML: EPUB wants a fallback for ``text/html``.
                item.set("media-type", "application/xhtml+xml")
        self.nav_path = self.package.nav_path if self.epub3 else None

    def _load_ncx(self) -> None:
        path = self.package.ncx_path
        if path is None or path not in self.package.names:
            return
        data = self.archive.read(path)
        try:
            root = parse_xml(data)
        except etree.XMLSyntaxError:
            self.report.warnings.append(f"{path} is not well-formed XML; it was left as it is")
            return
        self.ncx_path, self.ncx, self.ncx_original = path, root, data
        self.ncx_prolog, self.ncx_epilog = split_prolog(data)

    # ------------------------------------------------------------ EPUB 2 -> 3

    def _upgrade(self) -> None:
        self.epub3 = True
        self.report.upgraded_from_epub2 = True
        self.opf.set("version", "3.0")
        metadata = self._metadata()
        # EPUB 3 allows one dc:date: the publication date.
        dates = self._dc("date")
        kept = next((d for d in dates if d.get(f"{{{OPF_NS}}}event") == "publication"), None)
        for date in dates:
            if date is not (kept if kept is not None else dates[0]):
                _remove(date, keep_space=False)
        refines: list[tuple[str, str, str]] = []
        for node in list(metadata):
            if not isinstance(node.tag, str):
                continue
            for name in list(node.attrib):
                if name.startswith(f"{{{XSI_NS}}}"):
                    del node.attrib[name]
            role = node.attrib.pop(f"{{{OPF_NS}}}role", None)
            file_as = node.attrib.pop(f"{{{OPF_NS}}}file-as", None)
            for name in list(node.attrib):
                if name.startswith(f"{{{OPF_NS}}}"):
                    del node.attrib[name]
            if not role and not file_as:
                continue
            node_id = node.get("id") or _free_id("obt-meta", self.ids)
            node.set("id", node_id)
            if role:
                refines.append((node_id, "role", role))
            if file_as:
                refines.append((node_id, "file-as", file_as))
        for node_id, prop, value in refines:
            attrib = {"refines": f"#{node_id}", "property": prop}
            if prop == "role":
                attrib["scheme"] = "marc:relators"
            self._new(metadata, "meta", attrib).text = value
        for doc in self.docs.values():
            if doc.parsed.is_html:
                continue
            doc.parsed.prolog = _DOCTYPE.sub(b"<!DOCTYPE html>", doc.parsed.prolog, count=1)
            self._fix_named_anchors(doc)
            self._fix_obsolete_markup(doc)

    def _fix_obsolete_markup(self, doc: _Doc) -> None:
        """XHTML 1.1 markup that HTML5 (EPUB 3) rejects, as real EPUB 2 books carry it."""
        root = doc.parsed.root
        for meta in root.iter(_xhtml("meta")):
            if (meta.get("http-equiv") or "").lower() == "content-type":
                meta.set("content", "text/html; charset=utf-8")
            value = meta.attrib.pop("value", None)
            if value is not None and meta.get("content") is None:
                meta.set("content", value)
            if (meta.get("name") is not None or meta.get("http-equiv") is not None) and meta.get(
                "content"
            ) is None:
                meta.set("content", "")
        for title in root.iter(_xhtml("title")):
            if normalize_ws("".join(title.itertext())):
                continue
            heading = next(
                (
                    text
                    for name in ("h1", "h2", "h3")
                    for node in root.iter(_xhtml(name))
                    if (text := normalize_ws("".join(node.itertext())))
                ),
                None,
            )
            for child in list(title):
                title.remove(child)
            title.text = heading or self._book_title() or posixpath.basename(doc.path)
        for anchor in root.iter(_xhtml("a")):
            kind = anchor.get("type")
            if kind is not None and not _MEDIA_TYPE.match(kind):
                del anchor.attrib["type"]
        for table in root.iter(_xhtml("table")):
            table.attrib.pop("summary", None)
        _convert_presentational(root)

    @staticmethod
    def _fix_named_anchors(doc: _Doc) -> None:
        """``<a name="x">`` (obsolete in HTML5) becomes ``<a id="x">``."""
        root = doc.parsed.root
        ids = {node.get("id") for node in root.iter() if isinstance(node.tag, str)}
        for anchor in root.iter(_xhtml("a")):
            name = anchor.get("name")
            if name is None:
                continue
            if anchor.get("id") in (None, name) and (name not in ids or anchor.get("id") == name):
                anchor.set("id", name)
                ids.add(name)
                del anchor.attrib["name"]

    # ------------------------------------------------------------ hygiene

    def _document_language(self) -> str:
        if not self.bilingual:
            return self.language
        languages = [(node.text or "").strip() for node in self._dc("language")]
        return next((value for value in languages if value), self.language)

    def _hygiene(self) -> None:
        language = self._document_language()
        if self.epub3:
            self.opf.set(f"{{{XML_NS}}}lang", language)
        body_ids: dict[str, str] = {}
        for doc in self.docs.values():
            root = doc.parsed.root
            if doc.parsed.is_html:
                root.set("lang", language if not self.bilingual else root.get("lang", language))
            else:
                xml_lang = f"{{{XML_NS}}}lang"
                current = root.get(xml_lang) or root.get("lang")
                value = current if self.bilingual and current else language
                root.set(xml_lang, value)
                if self.epub3 or root.get("lang") is not None:
                    root.set("lang", value)
            for image in list(root.iter(_xhtml("img"), "img")):
                if not (image.get("src") or "").strip():
                    _remove(image)
            body = _child(root, "body")
            if body is not None and body.get("id"):
                body_ids[doc.path] = body.get("id") or ""
        if body_ids:
            for doc in self.docs.values():
                for node in doc.parsed.root.iter(_xhtml("a"), "a", _xhtml("area"), "area"):
                    self._unlink_body_id(node, "href", doc.path, body_ids)

    def _resolve(self, base: str, href: str) -> tuple[str, str] | None:
        """``(archive path, fragment)`` of a relative href, or ``None`` for external links."""
        if not href or urlparse(href).scheme:
            return None
        target, fragment = urldefrag(href)
        if not target:
            return base, unquote(fragment)
        try:
            return resolve_href(base, target), unquote(fragment)
        except UnsafeBookError:
            return None

    def _unlink_body_id(
        self, node: Element, attribute: str, base: str, body_ids: dict[str, str]
    ) -> None:
        href = node.get(attribute) or ""
        resolved = self._resolve(base, href)
        if resolved is None or not resolved[1]:
            return
        path, fragment = resolved
        if body_ids.get(path) == fragment:
            node.set(attribute, _relative(base, path))

    # ------------------------------------------------------------ metadata

    def _identifier(self) -> None:
        metadata = self._metadata()
        unique = self.opf.get("unique-identifier") or ""
        identifiers = self._dc("identifier")
        node = next((n for n in identifiers if n.get("id") == unique), None)
        if node is None and identifiers:
            node = identifiers[0]
        if node is None:
            last = metadata[-1] if len(metadata) else None
            node = etree.SubElement(metadata, f"{{{DC_NS}}}identifier", nsmap={"dc": DC_NS})
            _indent(metadata, node, last)
        if not node.get("id"):
            node.set("id", _free_id("obt-id", self.ids))
        self.opf.set("unique-identifier", node.get("id") or "")
        source = next((n for n in self._dc("source") if n.get("id") == SOURCE_ID), None)
        base = (source.text if source is not None else node.text) or ""
        if source is None and base.strip():
            source = metadata.makeelement(f"{{{DC_NS}}}source", {"id": SOURCE_ID})
            source.text = base.strip()
            source.tail = node.tail
            node.addnext(source)
        variant = "bilingual" if self.bilingual else "translation"
        seed = f"obt:{base.strip()}:{self.language}:{variant}"
        node.text = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, seed)}"
        scheme = f"{{{OPF_NS}}}scheme"
        if node.get(scheme) is not None:
            node.set(scheme, "UUID")
        node_id = node.get("id")
        for meta in list(metadata):
            if (
                local_name(meta) == "meta"
                and meta.get("refines") == f"#{node_id}"
                and meta.get("property") == "identifier-type"
            ):
                _remove(meta, keep_space=False)

    def _modified(self) -> None:
        metadata = self._metadata()
        stamp = self.now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        for meta in metadata:
            if local_name(meta) == "meta" and meta.get("property") == "dcterms:modified":
                meta.text = stamp
                return
        self._new(metadata, "meta", {"property": "dcterms:modified"}).text = stamp

    # ------------------------------------------------------------ cover

    def _read(self, path: str) -> bytes | None:
        if path in self.files:
            return self.files[path]
        if path in self.package.names:
            return self.archive.read(path)
        return None

    def _image_refs(self, doc: _Doc) -> list[str]:
        """Archive paths of the images a document shows (``img`` and SVG ``image``)."""
        refs: list[str] = []
        root = doc.parsed.root
        for node in root.iter():
            name = local_name(node)
            if name == "img":
                href = node.get("src") or ""
            elif name == "image":
                href = node.get(f"{{{XLINK_NS}}}href") or node.get("href") or ""
            else:
                continue
            resolved = self._resolve(doc.path, href)
            if resolved is not None:
                refs.append(resolved[0])
        return refs

    def _image_only(self, doc: _Doc) -> str | None:
        """The image of a page that shows one image and no text, else ``None``."""
        body = _child(doc.parsed.root, "body")
        if body is None or normalize_ws("".join(body.itertext())):
            return None
        refs = self._image_refs(doc)
        return refs[0] if len(set(refs)) == 1 else None

    def _is_image(self, item: Element) -> bool:
        return (item.get("media-type") or "").startswith("image/")

    def _find_cover(self) -> _CoverFound | None:
        candidates: list[str] = []
        for item in self._items():
            if "cover-image" in (item.get("properties") or "").split() and self._is_image(item):
                path = self._item_path(item)
                if path is not None:
                    candidates.append(path)
        for meta in self._metadata():
            if local_name(meta) == "meta" and meta.get("name") == "cover":
                content = meta.get("content") or ""
                item = self._item_by_id(content)
                path = self._item_path(item) if item is not None else None
                if path is None:
                    resolved = self._resolve(self.opf_path, content)
                    path = resolved[0] if resolved is not None else None
                if path is not None:
                    candidates.append(path)
        pages = self._cover_pages()
        for page in pages:
            doc = self.docs.get(page)
            refs = self._image_refs(doc) if doc is not None else []
            if refs:
                candidates.append(refs[0])
        linear = self._linear()
        first = self.docs.get(linear[0]) if linear else None
        first_image = self._image_only(first) if first is not None else None
        if first_image is not None:
            candidates.append(first_image)
        for item in self._items():
            path = self._item_path(item)
            if (
                path is not None
                and self._is_image(item)
                and "cover" in f"{item.get('id') or ''} {path}".lower()
            ):
                candidates.append(path)
        path = next((c for c in candidates if self._read(c) is not None), None)
        if path is None:
            return None
        return _CoverFound(path, self._cover_page_for(path, pages))

    def _cover_pages(self) -> list[str]:
        """Pages the book calls its cover (OPF guide, landmarks)."""
        pages: list[str] = []
        guide = self._opf_child("guide")
        for reference in _children(guide):
            if local_name(reference) == "reference" and reference.get("type") == "cover":
                resolved = self._resolve(self.opf_path, reference.get("href") or "")
                if resolved is not None:
                    pages.append(resolved[0])
        nav = self.docs.get(self.nav_path or "")
        if nav is not None:
            for anchor in nav.parsed.root.iter(_xhtml("a"), "a"):
                if "cover" in _epub_types(anchor):
                    resolved = self._resolve(nav.path, anchor.get("href") or "")
                    if resolved is not None:
                        pages.append(resolved[0])
        return [page for page in pages if page in self.docs]

    def _cover_page_for(self, image: str, pages: list[str]) -> str | None:
        """The page that shows only ``image``: a cover page of the book, or the first page."""
        linear = self._linear()
        for page in [*pages, *linear[:1]]:
            doc = self.docs.get(page)
            if doc is not None and self._image_only(doc) == image:
                return page
        return None

    def _cover(self, custom: bytes | None) -> str | None:
        found = self._find_cover()
        opf_dir = posixpath.dirname(self.opf_path)
        if custom is not None:
            try:
                prepared = prepare_cover(custom)
            except CoverError as exc:
                self.report.warnings.append(f"the chosen cover cannot be used: {exc}")
                custom = None
            else:
                path = posixpath.join(opf_dir, COVER_IMAGE_STEM + EXTENSIONS[prepared.media_type])
                self.files[path] = prepared.data
                self.report.cover = "custom"
                return self._apply_cover(path, prepared, found)
        if found is None:
            return None
        self.report.cover = "found"
        item = self._item_by_path(found.path)
        media_type = item.get("media-type") if item is not None else None
        data = self._read(found.path) or b""
        if media_type == "image/svg+xml" or found.path.lower().endswith(".svg"):
            self.report.warnings.append(
                "the cover is an SVG image, which Kindle does not show as a cover;"
                " choose a JPEG or PNG cover"
            )
            self._mark_cover_image(found.path, media_type or "image/svg+xml")
            return None
        try:
            prepared = prepare_cover(data, normalize=self.options.normalize_cover)
        except CoverError as exc:
            self.report.warnings.append(f"the cover image {found.path} cannot be used: {exc}")
            return None
        path = found.path
        if prepared.reencoded:
            if media_type != "image/jpeg":
                path = posixpath.join(
                    posixpath.dirname(found.path), COVER_IMAGE_STEM + EXTENSIONS["image/jpeg"]
                )
            self.files[path] = prepared.data
        return self._apply_cover(path, prepared, found)

    def _mark_cover_image(self, path: str, media_type: str) -> Element:
        item = self._add_item("obt-cover-image", path, media_type)
        if self.epub3:
            for other in self._items():
                if other is not item:
                    self._set_property(other, "cover-image", False)
            self._set_property(item, "cover-image", True)
        metadata = self._metadata()
        for meta in list(metadata):
            if local_name(meta) == "meta" and meta.get("name") == "cover":
                _remove(meta, keep_space=False)
        self._new(metadata, "meta", {"name": "cover", "content": item.get("id") or ""})
        return item

    def _apply_cover(
        self, path: str, prepared: PreparedCover, found: _CoverFound | None
    ) -> str | None:
        """Mark ``path`` as the cover image and give it a full-screen cover page."""
        self._mark_cover_image(path, prepared.media_type)
        title = next((t.text for t in self._dc("title") if t.text), None) or "Cover"

        def page(page_path: str) -> bytes:
            return cover_page(
                image_href=_relative(page_path, path),
                width=prepared.width,
                height=prepared.height,
                language=self._document_language(),
                title=title,
                epub3=self.epub3,
            )

        if found is not None and found.page is not None:
            doc = self.docs[found.page]
            data = page(found.page)
            doc.parsed = parse_document(data, name=found.page)
            return found.page
        for linear in self._linear()[:2]:
            if path in self._image_refs(self.docs[linear]):
                return None  # a page of the book already shows the cover
        page_path = posixpath.join(posixpath.dirname(self.opf_path), COVER_PAGE_NAME)
        data = page(page_path)
        self.docs[page_path] = _Doc(page_path, parse_document(data, name=page_path), b"", True)
        item = self._add_item("obt-cover", page_path, "application/xhtml+xml")
        spine = self._section("spine")
        if not any(
            local_name(ref) == "itemref" and ref.get("idref") == item.get("id") for ref in spine
        ):
            itemref = etree.SubElement(
                spine,
                f"{{{self.ns}}}itemref",
                {"idref": item.get("id") or ""},
                nsmap={None: self.ns},
            )
            itemref.tail = spine.text or "\n"
            spine.insert(0, itemref)
        return page_path

    # ------------------------------------------------------------ navigation

    def _toc_from_ncx(self) -> list[_TocEntry]:
        if self.ncx is None or self.ncx_path is None:
            return []

        def entries(parent: Element) -> list[_TocEntry]:
            result: list[_TocEntry] = []
            for point in parent:
                if local_name(point) != "navPoint":
                    continue
                label = _child(point, "navLabel")
                text = _child(label, "text") if label is not None else None
                content = _child(point, "content")
                resolved = (
                    self._resolve(self.ncx_path or "", content.get("src") or "")
                    if content is not None
                    else None
                )
                children = entries(point)
                if resolved is None:
                    result.extend(children)
                    continue
                path, fragment = resolved
                result.append(
                    _TocEntry(
                        normalize_ws(text.text or "") if text is not None else "",
                        f"{path}#{fragment}" if fragment else path,
                        children,
                    )
                )
            return result

        nav_map = _child(self.ncx, "navMap")
        return entries(nav_map) if nav_map is not None else []

    def _toc_from_nav(self) -> list[_TocEntry]:
        nav_doc = self.docs.get(self.nav_path or "")
        if nav_doc is None:
            return []
        toc = next(
            (
                n
                for n in nav_doc.parsed.root.iter()
                if local_name(n) == "nav" and "toc" in _epub_types(n)
            ),
            None,
        )
        if toc is None:
            return []

        def entries(listing: Element) -> list[_TocEntry]:
            result: list[_TocEntry] = []
            for item in listing:
                if local_name(item) != "li":
                    continue
                anchor = _child(item, "a")
                sub = _child(item, "ol")
                children = entries(sub) if sub is not None else []
                resolved = (
                    self._resolve(nav_doc.path, anchor.get("href") or "")
                    if anchor is not None
                    else None
                )
                if anchor is None or resolved is None:
                    result.extend(children)
                    continue
                path, fragment = resolved
                label = normalize_ws("".join(anchor.itertext()))
                result.append(
                    _TocEntry(label, f"{path}#{fragment}" if fragment else path, children)
                )
            return result

        listing = _child(toc, "ol")
        return entries(listing) if listing is not None else []

    def _toc_from_spine(self) -> list[_TocEntry]:
        entries: list[_TocEntry] = []
        for number, path in enumerate(self._linear(), start=1):
            doc = self.docs[path]
            title = next(
                (
                    normalize_ws("".join(node.itertext()))
                    for node in doc.parsed.root.iter()
                    if local_name(node) in ("title", "h1", "h2", "h3")
                    and normalize_ws("".join(node.itertext()))
                ),
                f"{number}",
            )
            entries.append(_TocEntry(title, path))
        return entries

    def _new_document(self, path: str, title: str) -> _Doc:
        html = etree.Element(_xhtml("html"), nsmap={None: XHTML_NS, "epub": EPUB_NS})
        language = self._document_language()
        html.set(f"{{{XML_NS}}}lang", language)
        html.set("lang", language)
        head = etree.SubElement(html, _xhtml("head"))
        etree.SubElement(head, _xhtml("meta"), {"charset": "utf-8"})
        etree.SubElement(head, _xhtml("title")).text = title
        etree.SubElement(html, _xhtml("body"))
        data = (
            _XML_DECLARATION
            + b"<!DOCTYPE html>\n"
            + etree.tostring(html, encoding="utf-8", xml_declaration=False)
            + b"\n"
        )
        doc = _Doc(path, parse_document(data, name=path), b"", new=True)
        self.docs[path] = doc
        return doc

    def _ensure_nav(self) -> None:
        if self.nav_path is not None and self.nav_path in self.docs:
            return
        entries = self._toc_from_ncx() or self._toc_from_spine()
        path = posixpath.join(posixpath.dirname(self.opf_path), NAV_NAME)
        title = next((t.text for t in self._dc("title") if t.text), None) or "Contents"
        doc = self._new_document(path, title)
        body = _child(doc.parsed.root, "body")
        if body is None:  # pragma: no cover - _new_document always writes a body
            return
        nav = etree.SubElement(body, _xhtml("nav"), {f"{{{EPUB_NS}}}type": "toc", "id": "toc"})
        etree.SubElement(nav, _xhtml("h1")).text = title
        self._nav_list(nav, path, entries)
        item = self._add_item("obt-nav", path, "application/xhtml+xml")
        self._set_property(item, "nav", True)
        self.nav_path = path

    def _nav_list(self, parent: Element, base: str, entries: list[_TocEntry]) -> None:
        listing = etree.SubElement(parent, _xhtml("ol"))
        for entry in entries:
            item = etree.SubElement(listing, _xhtml("li"))
            anchor = etree.SubElement(item, _xhtml("a"), {"href": _relative(base, entry.target)})
            anchor.text = entry.label or "•"
            if entry.children:
                self._nav_list(item, base, entry.children)

    def _ensure_ncx(self) -> None:
        if self.ncx is not None:
            return
        entries = self._toc_from_nav() or self._toc_from_spine()
        path = posixpath.join(posixpath.dirname(self.opf_path), NCX_NAME)
        title = next((t.text for t in self._dc("title") if t.text), None) or ""
        ncx = etree.Element(f"{{{NCX_NS}}}ncx", nsmap={None: NCX_NS})
        ncx.set("version", "2005-1")
        ncx.set(f"{{{XML_NS}}}lang", self._document_language())
        head = etree.SubElement(ncx, f"{{{NCX_NS}}}head")
        for name in ("dtb:uid", "dtb:depth", "dtb:totalPageCount", "dtb:maxPageNumber"):
            etree.SubElement(head, f"{{{NCX_NS}}}meta", {"name": name, "content": "0"})
        doc_title = etree.SubElement(ncx, f"{{{NCX_NS}}}docTitle")
        etree.SubElement(doc_title, f"{{{NCX_NS}}}text").text = title
        nav_map = etree.SubElement(ncx, f"{{{NCX_NS}}}navMap")
        counter = [0]

        def add(parent: Element, items: list[_TocEntry]) -> int:
            depth = 0
            for entry in items:
                counter[0] += 1
                point = etree.SubElement(
                    parent,
                    f"{{{NCX_NS}}}navPoint",
                    {"id": f"obt-np-{counter[0]}", "playOrder": str(counter[0])},
                )
                label = etree.SubElement(point, f"{{{NCX_NS}}}navLabel")
                etree.SubElement(label, f"{{{NCX_NS}}}text").text = entry.label or "•"
                etree.SubElement(
                    point, f"{{{NCX_NS}}}content", {"src": _relative(path, entry.target)}
                )
                depth = max(depth, 1 + add(point, entry.children))
            return depth

        depth = add(nav_map, entries)
        for meta in head:
            if meta.get("name") == "dtb:depth":
                meta.set("content", str(max(depth, 1)))
        self.ncx, self.ncx_path = ncx, path
        self.ncx_prolog = _XML_DECLARATION
        self.ncx_epilog = b"\n"
        item = self._add_item("obt-ncx", path, NCX_MEDIA_TYPE)
        self._section("spine").set("toc", item.get("id") or "")

    def _bodymatter(self, cover_page_path: str | None) -> str | None:
        """The first document of the text proper (after cover, title page and contents)."""
        for path in self._linear():
            if path in (cover_page_path, self.nav_path):
                continue
            doc = self.docs[path]
            body = _child(doc.parsed.root, "body")
            if body is None or not normalize_ws("".join(body.itertext())):
                continue
            types = set(_epub_types(body))
            for node in body:
                if isinstance(node.tag, str):
                    types.update(_epub_types(node))
            if types & FRONT_MATTER_TYPES:
                continue
            return path
        return None

    def _book_title(self) -> str:
        return next((t.text.strip() for t in self._dc("title") if t.text and t.text.strip()), "")

    def _document_title(self, path: str) -> str:
        """The first heading (or the ``title``) of a document, else the book's title."""
        doc = self.docs.get(path)
        if doc is not None:
            for name in ("h1", "h2", "h3", "title"):
                for node in doc.parsed.root.iter(_xhtml(name), name):
                    text = normalize_ws("".join(node.itertext()))
                    if text:
                        return text
        return self._book_title() or posixpath.basename(path)

    def _wanted_landmarks(
        self, cover_page_path: str | None, bodymatter: str | None
    ) -> list[tuple[str, str, str]]:
        """``(type, archive path, label)`` of the cover and the start of the text. The labels
        come from the book, so they are in its language."""
        wanted: list[tuple[str, str, str]] = []
        if cover_page_path is not None:
            wanted.append(("cover", cover_page_path, self._book_title() or "Cover"))
        if bodymatter is not None:
            wanted.append(("bodymatter", bodymatter, self._document_title(bodymatter)))
        return wanted

    def _landmarks(self, cover_page_path: str | None, bodymatter: str | None) -> None:
        nav_doc = self.docs.get(self.nav_path or "")
        wanted = self._wanted_landmarks(cover_page_path, bodymatter)
        if nav_doc is None or not wanted or _child(nav_doc.parsed.root, "body") is None:
            return
        self._ensure_epub_prefix(nav_doc)
        root = nav_doc.parsed.root
        body = _child(root, "body")
        if body is None:  # pragma: no cover - checked above
            return
        landmarks = next(
            (n for n in root.iter() if local_name(n) == "nav" and "landmarks" in _epub_types(n)),
            None,
        )
        if landmarks is None:
            landmarks = etree.SubElement(
                body,
                _xhtml("nav"),
                {f"{{{EPUB_NS}}}type": "landmarks", "id": "obt-landmarks", "hidden": "hidden"},
            )
        listing = _child(landmarks, "ol")
        if listing is None:
            listing = etree.SubElement(landmarks, _xhtml("ol"))
        present = {
            kind for anchor in landmarks.iter(_xhtml("a"), "a") for kind in _epub_types(anchor)
        }
        for kind, target, label in wanted:
            if kind in present:
                continue
            item = etree.SubElement(listing, _xhtml("li"))
            anchor = etree.SubElement(
                item,
                _xhtml("a"),
                {f"{{{EPUB_NS}}}type": kind, "href": _relative(nav_doc.path, target)},
            )
            anchor.text = label

    def _guide(self, cover_page_path: str | None, bodymatter: str | None) -> None:
        wanted = [
            ("text" if kind == "bodymatter" else kind, target, label)
            for kind, target, label in self._wanted_landmarks(cover_page_path, bodymatter)
        ]
        guide = self._opf_child("guide")
        if guide is None:
            if not wanted:
                return
            guide = self._section("guide")
        present = {
            reference.get("type") for reference in guide if local_name(reference) == "reference"
        }
        for kind, target, title in wanted:
            if kind in present:
                continue
            self._new(
                guide,
                "reference",
                {"type": kind, "title": title, "href": _relative(self.opf_path, target)},
            )

    # ------------------------------------------------------------ pages

    def _ensure_epub_prefix(self, doc: _Doc) -> None:
        """Declare the ``epub`` prefix on the root element (lxml cannot add a namespace)."""
        old = doc.parsed.root
        if doc.parsed.is_html or old.nsmap.get("epub") == EPUB_NS or "epub" in old.nsmap:
            return
        nsmap = dict(old.nsmap)
        nsmap["epub"] = EPUB_NS
        new = etree.Element(old.tag, nsmap=nsmap)
        for name, value in old.attrib.items():
            new.set(name, value)
        new.text = old.text
        for child in list(old):
            new.append(child)
        doc.parsed.root = new

    def _neutralize_page_markers(self) -> None:
        for doc in self.docs.values():
            for node in list(doc.parsed.root.iter()):
                if not isinstance(node.tag, str):
                    continue
                if (node.get("id") or "").startswith(PAGE_ID_PREFIX):
                    _remove(node)
                    continue
                types = _epub_types(node)
                if "pagebreak" in types:
                    remaining = [t for t in types if t != "pagebreak"]
                    for name in (f"{{{EPUB_NS}}}type", "epub:type"):
                        if name in node.attrib:
                            if remaining:
                                node.set(name, " ".join(remaining))
                            else:
                                del node.attrib[name]
                if node.get("role") == "doc-pagebreak":
                    del node.attrib["role"]
            for nav in list(doc.parsed.root.iter(_xhtml("nav"), "nav")):
                if "page-list" in _epub_types(nav):
                    _remove(nav, keep_space=False)
        if self.ncx is not None:
            for page_list in list(self.ncx.iter(f"{{{NCX_NS}}}pageList")):
                _remove(page_list, keep_space=False)

    @staticmethod
    def _leaf_blocks(body: Element) -> list[Element]:
        blocks = [
            node
            for node in body.iter()
            if _is_html_element(node) and local_name(node) in BLOCK_TAGS
        ]
        containers: set[Element] = set()
        for block in blocks:
            for ancestor in block.iterancestors():
                if ancestor is body:
                    break
                containers.add(ancestor)
        return [block for block in blocks if block not in containers]

    def _marker(self, doc: _Doc, label: int) -> Element:
        marker = etree.Element("span" if doc.parsed.is_html else _xhtml("span"))
        marker.set("id", f"{PAGE_ID_PREFIX}{label}")
        if self.epub3 and not doc.parsed.is_html:
            marker.set(f"{{{EPUB_NS}}}type", "pagebreak")
        if self.epub3 or doc.parsed.is_html:
            marker.set("role", "doc-pagebreak")
            marker.set("aria-label", str(label))
        else:
            marker.set("title", str(label))
        return marker

    def _place(self, block: Element, marker: Element, *, is_body: bool) -> None:
        """Put ``marker`` just before ``block``, between blocks, so it never splits the text
        of a block (and the block reads back unchanged). Where the content model allows no
        ``span`` between blocks (lists, tables, definition lists; in XHTML 1.1 everything but
        flow containers), and when ``block`` is the body, the marker becomes the block's first
        child instead. In a ``nav`` (a contents page in the spine) it goes inside the label:
        a navigation holds only a heading and a list, whose items start with a link."""
        parent = block.getparent()
        if any(local_name(node) == "nav" for node in block.iterancestors()):
            inside = True
            if local_name(block) == "li":
                label = next((n for n in block if local_name(n) in ("a", "span")), None)
                block = block if label is None else label
        elif parent is None or is_body:
            inside = True
        elif self.epub3:
            inside = local_name(parent) in NO_PHRASING_CHILDREN
        else:
            inside = local_name(parent) not in XHTML11_FLOW_CONTAINERS
        if inside:
            marker.tail = block.text
            block.text = None
            block.insert(0, marker)
        else:
            block.addprevious(marker)

    def _paginate(self) -> None:
        self._neutralize_page_markers()
        size = self.options.chars_per_page
        pages: list[_Page] = []
        for path in self._linear():
            doc = self.docs[path]
            if self.epub3:
                self._ensure_epub_prefix(doc)
            body = _child(doc.parsed.root, "body")
            if body is None:
                continue
            blocks = self._leaf_blocks(body)
            pending = 0
            for index, block in enumerate(blocks or [body]):
                if index == 0 or pending >= size:
                    label = len(pages) + 1
                    self._place(block, self._marker(doc, label), is_body=block is body)
                    pages.append(_Page(path, f"{PAGE_ID_PREFIX}{label}", label))
                    pending = 0 if index == 0 else pending - size
                if blocks:
                    pending += _text_length(block)
        self.report.pages = len(pages)
        if not pages:
            return
        nav_doc = self.docs.get(self.nav_path or "") if self.epub3 else None
        if nav_doc is not None:
            self._nav_page_list(nav_doc, pages)
        self._ncx_page_list(pages)

    def _nav_page_list(self, nav_doc: _Doc, pages: list[_Page]) -> None:
        self._ensure_epub_prefix(nav_doc)
        body = _child(nav_doc.parsed.root, "body")
        if body is None:
            return
        nav = etree.SubElement(
            body,
            _xhtml("nav"),
            {f"{{{EPUB_NS}}}type": "page-list", "id": "obt-page-list", "hidden": "hidden"},
        )
        listing = etree.SubElement(nav, _xhtml("ol"))
        for page in pages:
            item = etree.SubElement(listing, _xhtml("li"))
            anchor = etree.SubElement(
                item, _xhtml("a"), {"href": _relative(nav_doc.path, f"{page.path}#{page.id}")}
            )
            anchor.text = str(page.label)

    def _ncx_page_list(self, pages: list[_Page]) -> None:
        if self.ncx is None or self.ncx_path is None:
            return
        ns = etree.QName(self.ncx).namespace or NCX_NS
        page_list = self.ncx.makeelement(
            f"{{{ns}}}pageList", {"id": "obt-page-list", "class": "pagelist"}
        )
        label = etree.SubElement(page_list, f"{{{ns}}}navLabel")
        etree.SubElement(label, f"{{{ns}}}text").text = "Pages"
        for page in pages:
            target = etree.SubElement(
                page_list,
                f"{{{ns}}}pageTarget",
                {
                    "id": f"obt-pt-{page.label}",
                    "type": "normal",
                    "value": str(page.label),
                    "playOrder": "0",
                },
            )
            text = etree.SubElement(target, f"{{{ns}}}navLabel")
            etree.SubElement(text, f"{{{ns}}}text").text = str(page.label)
            etree.SubElement(
                target,
                f"{{{ns}}}content",
                {"src": _relative(self.ncx_path, f"{page.path}#{page.id}")},
            )
        nav_map = _child(self.ncx, "navMap")
        if nav_map is not None:
            page_list.tail = nav_map.tail
            nav_map.addnext(page_list)
        else:
            self.ncx.append(page_list)

    # ------------------------------------------------------------ NCX bookkeeping

    def _renumber_ncx(self) -> None:
        """``dtb:uid`` and page counts in the head; ``playOrder`` in reading order."""
        ncx = self.ncx
        if ncx is None or self.ncx_path is None:  # pragma: no cover - checked by the caller
            return
        identifier = self.opf.get("unique-identifier")
        uid = next((n.text for n in self._dc("identifier") if n.get("id") == identifier), "")
        pages = str(self.report.pages or 0)
        head = _child(ncx, "head")
        for meta in _children(head):
            name = meta.get("name")
            if name == "dtb:uid":
                meta.set("content", uid or "")
            elif name in ("dtb:totalPageCount", "dtb:maxPageNumber"):
                meta.set("content", pages)
        spine_index = {path: index for index, path in enumerate(self._linear())}
        positions: dict[str, dict[str, int]] = {}

        def position(path: str, fragment: str) -> tuple[int, int]:
            doc_index = spine_index.get(path, len(spine_index))
            if not fragment:
                return doc_index, -1
            if path not in positions:
                doc = self.docs.get(path)
                positions[path] = (
                    {}
                    if doc is None
                    else {
                        node.get("id") or "": order
                        for order, node in enumerate(doc.parsed.root.iter())
                        if isinstance(node.tag, str) and node.get("id")
                    }
                )
            return doc_index, positions[path].get(fragment, -1)

        points: list[tuple[Element, tuple[int, int]]] = []
        for node in ncx.iter():
            if local_name(node) not in ("navPoint", "pageTarget", "navTarget"):
                continue
            content = _child(node, "content")
            resolved = (
                self._resolve(self.ncx_path, content.get("src") or "")
                if content is not None
                else None
            )
            key = position(*resolved) if resolved is not None else (len(spine_index), -1)
            points.append((node, key))
        orders = {key: number for number, key in enumerate(sorted({k for _, k in points}), 1)}
        for node, key in points:
            node.set("playOrder", str(orders[key]))

    # ------------------------------------------------------------ manifest properties

    def _content_properties(self) -> None:
        for path, doc in self.docs.items():
            item = self._item_by_path(path)
            if item is None:
                continue
            root = doc.parsed.root
            has_svg = any(local_name(n) == "svg" for n in root.iter() if isinstance(n.tag, str))
            has_math = any(
                isinstance(n.tag, str) and n.tag == f"{{{MATHML_NS}}}math" for n in root.iter()
            )
            self._set_property(item, "svg", has_svg)
            self._set_property(item, "mathml", has_math)

    # ------------------------------------------------------------ output

    @staticmethod
    def _serialize(doc: _Doc) -> bytes:
        parsed = doc.parsed
        if not parsed.is_html:
            close_empty_xhtml_elements(parsed.root)
            prolog = parsed.prolog
            if b"<?xml" not in prolog and parsed.encoding.lower().replace("-", "") == "utf8":
                bom = _BOM if prolog.startswith(_BOM) else b""
                prolog = bom + _XML_DECLARATION + prolog[len(bom) :].lstrip()
                parsed.prolog = prolog
        return serialize_document(parsed)

    def write(self, out: Path) -> None:
        replacements: dict[str, bytes | None] = {}
        additions: dict[str, bytes] = {}

        def put(path: str, data: bytes, original: bytes | None) -> None:
            if path in self.package.names:
                if data != original:
                    replacements[path] = data
            else:
                additions[path] = data

        for path, data in self.files.items():
            put(path, data, None)
        for doc in self.docs.values():
            put(doc.path, self._serialize(doc), None if doc.new else doc.original)
        opf = serialize_document(
            ParsedDocument(self.opf, False, self.opf_prolog, self.opf_epilog, self.opf_encoding)
        )
        put(self.opf_path, opf, self.opf_original)
        if self.ncx is not None and self.ncx_path is not None:
            encoding = self.ncx.getroottree().docinfo.encoding or "UTF-8"
            data = serialize_document(
                ParsedDocument(self.ncx, False, self.ncx_prolog, self.ncx_epilog, encoding)
            )
            put(self.ncx_path, data, self.ncx_original)
        write_archive(self.archive, out, replacements, additions)


__all__ = [
    "DEFAULT_CHARS_PER_PAGE",
    "CoverStatus",
    "EpubInspection",
    "EreaderOptions",
    "EreaderReport",
    "PageNumbers",
    "inspect_epub",
    "optimize_epub",
]
