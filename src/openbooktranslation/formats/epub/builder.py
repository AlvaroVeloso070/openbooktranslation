"""Build a clean EPUB 3 from a :class:`~openbooktranslation.model.Book` (E08).

Formats that have no EPUB to rewrite in place (PDF, DOCX) use this builder: PDF books are
converted to an EPUB at import, and DOCX books can be exported as EPUB.

The package is minimal: ``mimetype``, ``META-INF/container.xml``, ``EPUB/package.opf``, a
navigation document, one stylesheet, one XHTML file per document and the referenced images.

**Structure.** A block's locator decides where it goes:

- An element path (``/html[1]/body[1]/ul[1]/li[2]``, the EPUB locator shape; the PDF and DOCX
  readers produce the same shape for the XHTML they describe) is rebuilt element by element.
  Blocks that share a path prefix share the elements (``ul[1]`` above). A ``#k`` suffix marks a
  text run directly inside its container (``figure[1]#0`` holds the image of a figure).
- Any other locator (TXT/MD line ranges) is laid out by block kind: headings, paragraphs, list
  items (grouped into one list), captions and table cells as paragraphs.

Unknown tags become ``div`` (containers) or ``p`` (blocks); elements in an invalid place (a
``li`` outside a list, ...) are demoted the same way, so the output stays valid XHTML.

**Inline content.** Placeholder spans are decoded to XHTML elements: emphasis and similar
inline tags keep their name, links keep absolute ``http(s)``/``mailto`` targets only,
``br`` and ``img`` are void elements, and DOCX run formatting (an ``rpr`` attribute) becomes
``strong``/``em``/``u``/``s``/``sup``/``sub``. Opaque XHTML content is restored; other opaque
content is written as text (or dropped when it is markup of another vocabulary).

**Images** are void ``img`` spans whose ``src`` attribute names an entry of ``resources``.
Only the EPUB core image types (PNG, JPEG, GIF, WebP, SVG) are embedded; others are dropped.
A ``cover`` image (JPEG or PNG) is stored next to them and declared as the book's cover
(``properties="cover-image"`` and ``<meta name="cover">``); it gets no page of its own, the
e-reader pass adds one at export.

**Translations** are applied like the other writers: a missing one keeps the source text
(``WriteReport.untranslated``), one that fails placeholder validation also keeps the source
(``WriteReport.invalid``). ``toc_label`` blocks are not written; the builder makes its own
table of contents from the (translated) first heading of each document.
"""

from __future__ import annotations

import logging
import posixpath
import re
import uuid
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from lxml import etree

from openbooktranslation.formats.base import FormatOptions, WriteReport
from openbooktranslation.model import Block, Book, Document, InlineSpan
from openbooktranslation.placeholders import (
    COMMENT_TAG,
    PI_TAG,
    PlaceholderError,
    parse,
    strip_placeholders,
)
from openbooktranslation.xmlutil import (
    EPUB_NS,
    XHTML_NS,
    XML_NS,
    Element,
    close_empty_xhtml_elements,
    local_name,
)

logger = logging.getLogger(__name__)

OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
UNDETERMINED_LANGUAGE = "und"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

STYLESHEET = """\
body { font-family: serif; line-height: 1.5; margin: 0 5%; }
h1, h2, h3, h4, h5, h6 { font-family: sans-serif; line-height: 1.2; }
h1 { margin-top: 2em; }
p { margin: 0 0 0.8em; }
blockquote { margin: 1em 2em; font-style: italic; }
figure { margin: 1.5em 0; text-align: center; }
figure img, img.figure { max-width: 100%; height: auto; }
figcaption { font-size: 0.9em; font-style: italic; }
table { border-collapse: collapse; margin: 1em 0; }
td, th { border: 1px solid #999; padding: 0.25em 0.5em; vertical-align: top; }
pre { white-space: pre-wrap; font-family: monospace; font-size: 0.9em; }
aside { border-top: 1px solid #999; margin-top: 2em; font-size: 0.9em; }
"""

IMAGE_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}

# Tags rebuilt as they are; everything else becomes ``div`` (containers) or ``p`` (blocks).
_STRUCTURE_TAGS = frozenset(
    {
        "section",
        "article",
        "aside",
        "header",
        "footer",
        "main",
        "div",
        "blockquote",
        "ul",
        "ol",
        "li",
        "dl",
        "dt",
        "dd",
        "table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "td",
        "th",
        "caption",
        "figure",
        "figcaption",
        "p",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "pre",
    }
)
# Elements whose content model is phrasing content only: they cannot hold block children.
_PHRASING_ONLY = frozenset({"p", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "dt"})
# Where an element may appear (immediate parent tags).
_ALLOWED_PARENTS: dict[str, frozenset[str]] = {
    "li": frozenset({"ul", "ol"}),
    "dt": frozenset({"dl"}),
    "dd": frozenset({"dl"}),
    "tr": frozenset({"table", "thead", "tbody", "tfoot"}),
    "td": frozenset({"tr"}),
    "th": frozenset({"tr"}),
    "thead": frozenset({"table"}),
    "tbody": frozenset({"table"}),
    "tfoot": frozenset({"table"}),
    "caption": frozenset({"table"}),
    "figcaption": frozenset({"figure"}),
}
# Parents that only accept specific children.
_RESTRICTED_PARENTS = frozenset({"ul", "ol", "dl", "table", "thead", "tbody", "tfoot", "tr"})

_INLINE_TAGS = frozenset(
    {
        "em",
        "i",
        "strong",
        "b",
        "u",
        "s",
        "del",
        "ins",
        "sup",
        "sub",
        "small",
        "cite",
        "q",
        "abbr",
        "dfn",
        "mark",
        "code",
        "kbd",
        "samp",
        "var",
        "span",
        "time",
        "bdi",
    }
)
_INLINE_ALIASES = {"strike": "s", "tt": "code", "big": "span", "font": "span", "bdo": "span"}
_SAFE_LINK_SCHEMES = frozenset({"http", "https", "mailto"})

_SEGMENT = re.compile(r"([A-Za-z][\w.-]*)\[(\d+)\]")
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")
_COVER_KEY = "\0cover"
"""Resource key of the cover image (no ``img`` span can name it)."""
_COVER_ID = "cover-image"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_JPEG_SIGNATURE = b"\xff\xd8\xff"


def _x(tag: str) -> str:
    return f"{{{XHTML_NS}}}{tag}"


# ---------------------------------------------------------------- locators


@dataclass(frozen=True)
class _Placement:
    path: tuple[tuple[str, int], ...]
    """Element path below ``body``: ``(("ul", 1), ("li", 2))``."""
    run: bool = False
    """The block is a text run directly inside the element at ``path``."""


def parse_locator(locator: str) -> _Placement | None:
    """The element path of an EPUB-style locator below ``body``, or ``None``."""
    if not locator.startswith("/"):
        return None
    path, _, run = locator.partition("#")
    segments: list[tuple[str, int]] = []
    for part in path.strip("/").split("/"):
        match = _SEGMENT.fullmatch(part)
        if match is None:
            return None
        segments.append((match.group(1).lower(), int(match.group(2))))
    if segments and segments[0][0] == "html":
        segments = segments[1:]
    if segments and segments[0][0] == "body":
        segments = segments[1:]
    if not segments and not run:
        return None
    return _Placement(tuple(segments), run=bool(run))


class _KindLayout:
    """Synthetic element paths for blocks whose locator is not an element path."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.list_open = False
        self.headings = 0

    def _next(self, tag: str) -> int:
        self.counts[tag] = self.counts.get(tag, 0) + 1
        return self.counts[tag]

    def place(self, block: Block) -> _Placement:
        if block.kind == "list_item":
            if not self.list_open:
                self._next("ul")
                self.counts["li"] = 0
                self.list_open = True
            return _Placement((("ul", self.counts["ul"]), ("li", self._next("li"))))
        self.list_open = False
        if block.kind == "heading":
            self.headings += 1
            tag = "h1" if self.headings == 1 else "h2"
            return _Placement(((tag, self._next(tag)),))
        return _Placement((("p", self._next("p")),))


# ---------------------------------------------------------------- inline content


def _local(tag: str) -> str:
    if tag.startswith("{"):
        return tag.split("}", 1)[1].lower()
    return tag.rsplit(":", 1)[-1].lower()


def _namespace(tag: str) -> str | None:
    return tag[1:].split("}", 1)[0] if tag.startswith("{") else None


def docx_formatting(rpr_xml: str) -> list[str]:
    """XHTML tags (outermost first) for a serialized DOCX ``w:rPr`` element."""
    try:
        rpr = etree.fromstring(rpr_xml, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        return []

    def on(name: str) -> bool:
        node = rpr.find(f"{{{W_NS}}}{name}")
        if node is None:
            return False
        value = node.get(f"{{{W_NS}}}val", "true").lower()
        return value not in ("0", "false", "off", "none")

    tags: list[str] = []
    align = rpr.find(f"{{{W_NS}}}vertAlign")
    position = align.get(f"{{{W_NS}}}val") if align is not None else None
    if position == "superscript":
        tags.append("sup")
    elif position == "subscript":
        tags.append("sub")
    if on("b"):
        tags.append("strong")
    if on("i"):
        tags.append("em")
    if on("u"):
        tags.append("u")
    if on("strike") or on("dstrike"):
        tags.append("s")
    return tags


def _safe_href(href: str) -> str | None:
    scheme = urlsplit(href.strip()).scheme.lower()
    return href.strip() if scheme in _SAFE_LINK_SCHEMES else None


def _span_tags(span: InlineSpan) -> list[tuple[str, dict[str, str]]]:
    """The XHTML elements (outermost first, with attributes) a paired span decodes to."""
    if "rpr" in span.attrs:
        tags: list[tuple[str, dict[str, str]]] = [
            (t, {}) for t in docx_formatting(span.attrs["rpr"])
        ]
        href = _safe_href(span.attrs.get("href", "")) if _local(span.tag) == "a" else None
        if href is not None:
            tags.insert(0, ("a", {"href": href}))
        return tags
    name = _local(span.tag)
    name = _INLINE_ALIASES.get(name, name)
    attrs: dict[str, str] = {}
    title = span.attrs.get("title")
    if title:
        attrs["title"] = title
    if name == "a":
        href = _safe_href(span.attrs.get("href", ""))
        if href is None:
            return [("span", attrs)] if attrs else []
        return [("a", {"href": href, **attrs})]
    if name not in _INLINE_TAGS:
        name = "span"
    return [(name, attrs)]


class _Images:
    """Images referenced by the book, stored under ``EPUB/images/``."""

    def __init__(self, resources: Mapping[str, bytes]) -> None:
        self.resources = dict(resources)
        self.names: dict[str, str] = {}
        """Resource key → file name inside ``images/``."""
        self.missing: set[str] = set()

    def href(self, key: str) -> str | None:
        if key in self.names:
            return f"../images/{self.names[key]}"
        suffix = posixpath.splitext(key)[1].lower()
        if key not in self.resources or suffix not in IMAGE_MEDIA_TYPES:
            if key not in self.missing:
                logger.warning("image %r is missing or not an EPUB image type; dropped", key)
                self.missing.add(key)
            return None
        stem = _UNSAFE_NAME.sub("-", posixpath.splitext(posixpath.basename(key))[0]).strip("-.")
        self.names[key] = self._free_name(stem or "image", suffix)
        return f"../images/{self.names[key]}"

    def add_cover(self, data: bytes) -> bool:
        """Store the cover image (JPEG or PNG); ``False`` when ``data`` is neither."""
        if data.startswith(_PNG_SIGNATURE):
            suffix = ".png"
        elif data.startswith(_JPEG_SIGNATURE):
            suffix = ".jpg"
        else:
            logger.warning("the cover is not a JPEG or PNG image; dropped")
            return False
        self.resources[_COVER_KEY] = data
        self.names[_COVER_KEY] = self._free_name("cover", suffix)
        return True

    def _free_name(self, stem: str, suffix: str) -> str:
        name = f"{stem}{suffix}"
        taken = set(self.names.values())
        counter = 1
        while name in taken:
            counter += 1
            name = f"{stem}-{counter}{suffix}"
        return name


class _Inline:
    """Decodes a block's (translated) text into XHTML inline content."""

    def __init__(self, images: _Images) -> None:
        self.images = images

    def _void(self, parent: Element, span: InlineSpan) -> None:
        name = _local(span.tag)
        if span.tag in (COMMENT_TAG, PI_TAG):
            return
        if name == "br":
            etree.SubElement(parent, _x("br"))
            return
        if name == "img" and span.raw is None:
            href = self.images.href(span.attrs.get("src", ""))
            if href is not None:
                image = etree.SubElement(parent, _x("img"))
                image.set("src", href)
                image.set("alt", span.attrs.get("alt", ""))
                if span.attrs.get("class"):
                    image.set("class", span.attrs["class"])
            return
        if span.raw is not None:
            if _namespace(span.tag) == XHTML_NS:
                self._append_raw(parent, span.raw)
            elif not span.raw.lstrip().startswith("<"):
                if name == "code":
                    etree.SubElement(parent, _x("code")).text = span.raw.strip("`").strip()
                else:
                    _append_text(parent, span.raw)
            return
        text = span.attrs.get("text")
        if text:
            _append_text(parent, text)

    def _append_raw(self, parent: Element, raw: str) -> None:
        try:
            node = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True))
        except etree.XMLSyntaxError:
            _append_text(parent, raw)
            return
        if _namespace(str(node.tag)) == XHTML_NS and _local(str(node.tag)) in _INLINE_TAGS:
            node.tail = None
            parent.append(node)
        else:
            _append_text(parent, "".join(node.itertext()))

    def fill(self, element: Element, text: str, spans: Sequence[InlineSpan]) -> None:
        """Append the decoded ``text`` to ``element``. Raises :class:`PlaceholderError`."""
        tokens = parse(text, spans)
        by_n = {span.n: span for span in spans}
        stack: list[tuple[Element, int]] = [(element, 0)]
        for token in tokens:
            parent = stack[-1][0]
            if token.kind == "text":
                _append_text(parent, token.text)
            elif token.kind == "void":
                self._void(parent, by_n[token.n])
            elif token.kind == "open":
                inner = parent
                for tag, attrs in _span_tags(by_n[token.n]):
                    inner = etree.SubElement(inner, _x(tag), attrib=attrs)
                stack.append((inner, token.n))
            else:
                stack.pop()


def _append_text(parent: Element, text: str) -> None:
    if not text:
        return
    if len(parent):
        last = parent[-1]
        last.tail = (last.tail or "") + text
    else:
        parent.text = (parent.text or "") + text


# ---------------------------------------------------------------- documents


class _Tree:
    """The ``body`` of one XHTML document, rebuilt from block placements."""

    def __init__(self, body: Element) -> None:
        self.body = body
        self.nodes: dict[tuple[tuple[str, int], ...], Element] = {(): body}

    def _tag(self, name: str, parent: Element, *, container: bool) -> str:
        fallback = "div" if container else "p"
        tag = name if name in _STRUCTURE_TAGS else fallback
        allowed = _ALLOWED_PARENTS.get(tag)
        if allowed is not None and local_name(parent) not in allowed:
            tag = fallback
        if container and tag in _PHRASING_ONLY:
            tag = "div"
        return tag

    def _parent_for(self, parent: Element, tag: str) -> Element:
        """A valid parent for ``tag`` under ``parent`` (wraps misplaced blocks)."""
        parent_tag = local_name(parent)
        if parent_tag not in _RESTRICTED_PARENTS or tag in _children_of(parent_tag):
            return parent
        wrapper = {"ul": "li", "ol": "li", "dl": "dd", "tr": "td"}.get(parent_tag)
        if wrapper is not None:
            return etree.SubElement(parent, _x(wrapper))
        # table, thead, tbody, tfoot: put the content in a cell of a new row
        row = etree.SubElement(parent, _x("tr"))
        return etree.SubElement(row, _x("td"))

    def container(self, path: tuple[tuple[str, int], ...]) -> Element:
        node = self.nodes.get(path)
        if node is not None:
            return node
        parent = self.container(path[:-1])
        if local_name(parent) in _PHRASING_ONLY:
            parent.tag = _x("div")
        tag = self._tag(path[-1][0], parent, container=True)
        node = etree.SubElement(self._parent_for(parent, tag), _x(tag))
        self.nodes[path] = node
        return node

    def leaf(self, path: tuple[tuple[str, int], ...]) -> Element:
        parent = self.container(path[:-1])
        if local_name(parent) in _PHRASING_ONLY:
            parent.tag = _x("div")
        tag = self._tag(path[-1][0], parent, container=False)
        node = etree.SubElement(self._parent_for(parent, tag), _x(tag))
        self.nodes.setdefault(path, node)
        return node


def _children_of(parent_tag: str) -> frozenset[str]:
    return {
        "ul": frozenset({"li"}),
        "ol": frozenset({"li"}),
        "dl": frozenset({"dt", "dd", "div"}),
        "table": frozenset({"caption", "thead", "tbody", "tfoot", "tr"}),
        "thead": frozenset({"tr"}),
        "tbody": frozenset({"tr"}),
        "tfoot": frozenset({"tr"}),
        "tr": frozenset({"td", "th"}),
    }.get(parent_tag, frozenset())


@dataclass
class _Chapter:
    document: Document
    file_name: str
    title: str
    data: bytes = b""


def _xhtml_document(title: str, language: str) -> tuple[Element, Element]:
    html = etree.Element(_x("html"), nsmap={None: XHTML_NS, "epub": EPUB_NS})
    html.set(f"{{{XML_NS}}}lang", language)
    html.set("lang", language)
    head = etree.SubElement(html, _x("head"))
    etree.SubElement(head, _x("meta"), attrib={"charset": "utf-8"})
    etree.SubElement(head, _x("title")).text = title
    link = etree.SubElement(head, _x("link"))
    link.set("rel", "stylesheet")
    link.set("type", "text/css")
    link.set("href", "../style.css")
    body = etree.SubElement(html, _x("body"))
    return html, body


def _serialize(html: Element) -> bytes:
    close_empty_xhtml_elements(html)
    body = etree.tostring(html, encoding="utf-8", xml_declaration=False)
    return b'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n' + body + b"\n"


def _block_text(
    block: Block, translations: Mapping[str, str], report: WriteReport
) -> tuple[str, bool]:
    """The text to write for ``block`` and whether it is a (valid) translation."""
    text = translations.get(block.id)
    if text is None:
        report.untranslated.append(block.id)
        return block.source, False
    return text, True


def _render_document(
    document: Document,
    translations: Mapping[str, str],
    language: str,
    inline: _Inline,
    report: WriteReport,
) -> tuple[Element, str | None]:
    html, body = _xhtml_document("", language)
    tree = _Tree(body)
    layout = _KindLayout()
    heading: str | None = None
    for block in document.blocks:
        if block.kind == "toc_label":
            continue
        placement = parse_locator(block.locator) or layout.place(block)
        target = tree.container(placement.path) if placement.run else tree.leaf(placement.path)
        text, translated = _block_text(block, translations, report)
        # Fill a scratch copy first, so an invalid translation leaves nothing half-written.
        scratch = etree.Element(_x("div"))
        try:
            inline.fill(scratch, text, block.spans)
        except PlaceholderError as exc:
            if not translated:
                raise
            logger.warning("invalid translation for block %s: %s", block.id, exc)
            report.invalid.append(block.id)
            text = block.source
            scratch = etree.Element(_x("div"))
            inline.fill(scratch, text, block.spans)
        _append_text(target, scratch.text or "")
        for child in list(scratch):
            target.append(child)
        if heading is None and block.kind == "heading":
            heading = " ".join(strip_placeholders(text).split()) or None
    return html, heading


def _nav_document(chapters: Sequence[_Chapter], language: str, title: str) -> bytes:
    html, body = _xhtml_document(title, language)
    head = html.find(_x("head"))
    if head is not None:
        link = head.find(_x("link"))
        if link is not None:
            link.set("href", "style.css")
    nav = etree.SubElement(body, _x("nav"))
    nav.set(f"{{{EPUB_NS}}}type", "toc")
    nav.set("id", "toc")
    listing = etree.SubElement(nav, _x("ol"))
    for chapter in chapters:
        item = etree.SubElement(listing, _x("li"))
        anchor = etree.SubElement(item, _x("a"))
        anchor.set("href", f"text/{quote(chapter.file_name)}")
        anchor.text = chapter.title
    return _serialize(html)


def _package_document(
    book: Book,
    chapters: Sequence[_Chapter],
    images: _Images,
    language: str,
    modified: datetime,
) -> bytes:
    nsmap: dict[str | None, str] = {None: OPF_NS}
    package = etree.Element(f"{{{OPF_NS}}}package", nsmap=nsmap)
    package.set("version", "3.0")
    package.set("unique-identifier", "pub-id")
    package.set(f"{{{XML_NS}}}lang", language)
    metadata = etree.SubElement(package, f"{{{OPF_NS}}}metadata", nsmap={"dc": DC_NS})
    seed = "\n".join([book.title, *book.authors, language])
    identifier = etree.SubElement(metadata, f"{{{DC_NS}}}identifier")
    identifier.set("id", "pub-id")
    identifier.text = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'obt:' + seed)}"
    etree.SubElement(metadata, f"{{{DC_NS}}}title").text = book.title or "Untitled"
    for author in book.authors:
        etree.SubElement(metadata, f"{{{DC_NS}}}creator").text = author
    etree.SubElement(metadata, f"{{{DC_NS}}}language").text = language
    meta = etree.SubElement(metadata, f"{{{OPF_NS}}}meta")
    meta.set("property", "dcterms:modified")
    meta.text = modified.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    manifest = etree.SubElement(package, f"{{{OPF_NS}}}manifest")

    def item(item_id: str, href: str, media_type: str, properties: str | None = None) -> None:
        node = etree.SubElement(manifest, f"{{{OPF_NS}}}item")
        node.set("id", item_id)
        node.set("href", href)
        node.set("media-type", media_type)
        if properties:
            node.set("properties", properties)

    item("nav", "nav.xhtml", "application/xhtml+xml", "nav")
    item("css", "style.css", "text/css")
    for number, chapter in enumerate(chapters, start=1):
        item(f"c{number:04d}", f"text/{quote(chapter.file_name)}", "application/xhtml+xml")
    number = 0
    for key, name in images.names.items():
        media_type = IMAGE_MEDIA_TYPES[posixpath.splitext(name)[1].lower()]
        if key == _COVER_KEY:
            item(_COVER_ID, f"images/{quote(name)}", media_type, "cover-image")
            # EPUB 2 reading systems (older Kindles among them) look for this instead
            cover_meta = etree.SubElement(metadata, f"{{{OPF_NS}}}meta")
            cover_meta.set("name", "cover")
            cover_meta.set("content", _COVER_ID)
            continue
        number += 1
        item(f"img{number:04d}", f"images/{quote(name)}", media_type)
    spine = etree.SubElement(package, f"{{{OPF_NS}}}spine")
    for number in range(1, len(chapters) + 1):
        etree.SubElement(spine, f"{{{OPF_NS}}}itemref").set("idref", f"c{number:04d}")
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + etree.tostring(
        package, encoding="utf-8", xml_declaration=False, pretty_print=True
    )


CONTAINER_XML = (
    b'<?xml version="1.0" encoding="utf-8"?>\n'
    b'<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
    b"  <rootfiles>\n"
    b'    <rootfile full-path="EPUB/package.opf" media-type="application/oebps-package+xml"/>\n'
    b"  </rootfiles>\n"
    b"</container>\n"
)


def build_epub(
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str | None,
    *,
    resources: Mapping[str, bytes] | None = None,
    cover: bytes | None = None,
    modified: datetime | None = None,
) -> WriteReport:
    """Write ``book`` as a new EPUB 3 file with the given translations.

    ``target_language`` is the language of the written text (``dc:language`` and ``xml:lang``);
    ``None`` writes ``und`` (undetermined). ``resources`` holds the images referenced by
    ``img`` spans (key: the span's ``src``). ``cover`` is the book's cover image (JPEG or
    PNG), declared in the package but not shown on a page. ``modified`` defaults to now.
    """
    language = target_language or UNDETERMINED_LANGUAGE
    report = WriteReport()
    images = _Images(resources or {})
    inline = _Inline(images)
    chapters: list[_Chapter] = []
    for document in book.documents:
        if not any(block.kind != "toc_label" for block in document.blocks):
            continue
        html, heading = _render_document(document, translations, language, inline, report)
        number = len(chapters) + 1
        title = heading or document.title or f"{number}"
        head_title = html.find(f"{_x('head')}/{_x('title')}")
        if head_title is not None:
            head_title.text = title
        chapter = _Chapter(document, f"chapter-{number:04d}.xhtml", title, _serialize(html))
        chapters.append(chapter)
    if not chapters:
        # EPUB needs at least one spine item.
        html, body = _xhtml_document(book.title, language)
        etree.SubElement(body, _x("h1")).text = book.title
        chapters.append(
            _Chapter(
                Document(index=0, href="empty"), "chapter-0001.xhtml", book.title, _serialize(html)
            )
        )
    if cover is not None:
        images.add_cover(cover)

    entries: list[tuple[str, bytes]] = [
        ("META-INF/container.xml", CONTAINER_XML),
        (
            "EPUB/package.opf",
            _package_document(book, chapters, images, language, modified or datetime.now(UTC)),
        ),
        ("EPUB/nav.xhtml", _nav_document(chapters, language, book.title)),
        ("EPUB/style.css", STYLESHEET.encode("utf-8")),
    ]
    entries += [(f"EPUB/text/{chapter.file_name}", chapter.data) for chapter in chapters]
    entries += [
        (f"EPUB/images/{name}", images.resources[key]) for key, name in images.names.items()
    ]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w") as archive:
        mimetype = zipfile.ZipInfo("mimetype", date_time=(1980, 1, 1, 0, 0, 0))
        mimetype.compress_type = zipfile.ZIP_STORED
        archive.writestr(mimetype, b"application/epub+zip")
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    report.rewritten.extend(f"EPUB/text/{chapter.file_name}" for chapter in chapters)
    return report


def write_built_epub(
    source_path: Path,
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str,
    options: FormatOptions | None = None,
) -> WriteReport:
    """:class:`~openbooktranslation.formats.base.BookWriter` adapter: build an EPUB from
    ``book`` (the source file is not needed)."""
    return build_epub(book, translations, out_path, target_language)
