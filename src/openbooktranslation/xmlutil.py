"""Small lxml helpers shared by the placeholder codec and the EPUB reader and writer.

- Strict, safe XML parsing (no network, no entity expansion) with an ``lxml.html`` fallback.
- Serialization that keeps a document's original prolog (BOM, XML declaration, doctype,
  comments) and epilog byte-for-byte.
- Whitespace helpers that follow XML's definition of whitespace (NBSP is *not* whitespace).
"""

from __future__ import annotations

import html.entities
import logging
import re
from dataclasses import dataclass

from lxml import etree
from lxml import html as lxml_html

logger = logging.getLogger(__name__)

XHTML_NS = "http://www.w3.org/1999/xhtml"
XML_NS = "http://www.w3.org/XML/1998/namespace"
EPUB_NS = "http://www.idpf.org/2007/ops"

# XML whitespace: space, tab, CR, LF. Deliberately excludes NBSP and other Unicode spaces,
# which are meaningful in typography.
XML_WS = " \t\r\n"
_WS_RUN = re.compile(r"[ \t\r\n]+")

# HTML elements that have no end tag. Every other XHTML element is serialized with an explicit
# end tag (``<a id="x"></a>``, not ``<a id="x"/>``) so HTML parsers read it correctly.
HTML_VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

Element = etree._Element  # pyright: ignore[reportPrivateUsage]
"""The lxml element type (alias, to keep the private name in one place)."""


def make_parser() -> etree.XMLParser:
    """A strict XML parser that never touches the network nor expands entities."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        remove_blank_text=False,
        remove_comments=False,
        remove_pis=False,
        huge_tree=False,
    )


def parse_xml(data: bytes) -> Element:
    """Parse ``data`` strictly as XML. Raises :class:`lxml.etree.XMLSyntaxError`."""
    return etree.fromstring(data, make_parser())


def normalize_ws(text: str) -> str:
    """Collapse runs of XML whitespace to one space and strip both ends."""
    return _WS_RUN.sub(" ", text).strip(XML_WS)


def leading_ws(text: str | None) -> str:
    if not text:
        return ""
    return text[: len(text) - len(text.lstrip(XML_WS))]


def trailing_ws(text: str | None) -> str:
    if not text:
        return ""
    return text[len(text.rstrip(XML_WS)) :]


def local_name(node: Element) -> str:
    """Local name of an element (``""`` for comments, processing instructions, entities)."""
    tag = node.tag
    if not isinstance(tag, str):
        return ""
    return etree.QName(tag).localname if tag.startswith("{") else tag.lower()


def is_element(node: Element) -> bool:
    return isinstance(node.tag, str)


@dataclass
class ParsedDocument:
    """A parsed (X)HTML document plus what is needed to write it back faithfully."""

    root: Element
    is_html: bool
    """``True`` when the strict XML parse failed and ``lxml.html`` was used instead."""
    prolog: bytes
    epilog: bytes
    encoding: str


def _resolve_html_entities(root: Element) -> bool:
    """Replace unexpanded entity references (``&nbsp;``) with their characters.

    They survive a strict parse when the document has an external DTD (XHTML 1.x doctypes).
    Returns ``False`` if an entity is unknown, so the caller can fall back to the HTML parser.
    """
    entities = [node for node in root.iter() if node.tag is etree.Entity]
    for entity in entities:
        name = (entity.text or "")[1:-1]  # "&nbsp;" -> "nbsp"
        char = html.entities.html5.get(name + ";")
        if char is None:
            return False
        parent = entity.getparent()
        if parent is None:  # pragma: no cover - entities always live inside an element
            return False
        replacement = char + (entity.tail or "")
        previous = entity.getprevious()
        if previous is None:
            parent.text = (parent.text or "") + replacement
        else:
            previous.tail = (previous.tail or "") + replacement
        parent.remove(entity)
    return True


def parse_document(data: bytes, *, name: str = "<document>") -> ParsedDocument:
    """Parse an XHTML document, tolerating real-world quirks.

    The strict XML parse is tried first. When it fails (HTML doctype, undefined entities, tag
    soup), the document is parsed with ``lxml.html`` and a warning is logged.
    """
    prolog, epilog = split_prolog(data)
    try:
        root = parse_xml(data)
        if _resolve_html_entities(root):
            encoding = root.getroottree().docinfo.encoding or "UTF-8"
            return ParsedDocument(root, False, prolog, epilog, encoding)
        reason = "unknown entity reference"
    except etree.XMLSyntaxError as exc:
        reason = str(exc)
    logger.warning("%s is not well-formed XML (%s); using the HTML parser", name, reason)
    parser = lxml_html.HTMLParser(remove_comments=False, remove_pis=False, no_network=True)
    root = lxml_html.document_fromstring(data, parser=parser)
    encoding = root.getroottree().docinfo.encoding or "UTF-8"
    return ParsedDocument(root, True, prolog, epilog, encoding)


def _skip_markup(data: bytes, pos: int) -> int | None:
    """If a prolog construct starts at ``pos``, return the index just after it."""
    if data.startswith(b"<?", pos):
        end = data.find(b"?>", pos)
        return None if end < 0 else end + 2
    if data.startswith(b"<!--", pos):
        end = data.find(b"-->", pos)
        return None if end < 0 else end + 3
    if data[pos : pos + 9].upper() == b"<!DOCTYPE":
        close = data.find(b">", pos)
        bracket = data.find(b"[", pos)
        if 0 <= bracket < close:  # internal subset
            end = data.find(b"]", bracket)
            close = data.find(b">", end) if end >= 0 else -1
        return None if close < 0 else close + 1
    return None


def split_prolog(data: bytes) -> tuple[bytes, bytes]:
    """Return the bytes before the root element's start tag and after its end tag."""
    pos = 3 if data.startswith(b"\xef\xbb\xbf") else 0
    while pos < len(data):
        if data[pos : pos + 1] in (b" ", b"\t", b"\r", b"\n"):
            pos += 1
            continue
        after = _skip_markup(data, pos)
        if after is None:
            break
        pos = after
    prolog = data[:pos]
    match = re.match(rb"<([^\s/>]+)", data[pos:])
    if match is None:
        return prolog, b""
    end_tag = re.compile(rb"</" + re.escape(match.group(1)) + rb"\s*>", re.IGNORECASE)
    matches = list(end_tag.finditer(data, pos))
    last = matches[-1] if matches else None
    epilog = data[last.end() :] if last is not None else data[len(data.rstrip()) :]
    return prolog, epilog


def close_empty_xhtml_elements(root: Element) -> None:
    """Give empty non-void XHTML elements an explicit end tag when serialized."""
    for node in root.iter():
        if not isinstance(node.tag, str) or len(node) or node.text is not None:
            continue
        if node.tag.startswith("{" + XHTML_NS + "}") and local_name(node) not in (
            HTML_VOID_ELEMENTS
        ):
            node.text = ""


def serialize_document(document: ParsedDocument) -> bytes:
    """Serialize a (possibly modified) document, keeping its original prolog and epilog."""
    encoding = document.encoding
    if document.is_html:
        body = etree.tostring(document.root, method="html", encoding=encoding, with_tail=False)
    else:
        body = etree.tostring(
            document.root, encoding=encoding, xml_declaration=False, with_tail=False
        )
    return document.prolog + body + document.epilog
