"""(X)HTML → Typst markup, for the PDF export (E16-7).

Pure functions and a :class:`Converter` that turns the ``body`` of an EPUB content document into
Typst markup.

**Book text is never markup.** Every piece of text is emitted as a Typst string literal
(``#"…"``, see :func:`typst_string`), so characters that mean something to Typst (``#``,
``*``, ``_``, ``$``, ``=``, ``[``…) are printed as they are and the text cannot call
functions or read files. Everything else in the output is generated here: function calls
(``#emph[…]``, ``#heading(level: 2)[…]``) whose arguments are literals or content blocks.
A literal is only ever followed by another ``#``, whitespace, ``]``, ``)`` or ``,``, never by
``(``, ``[`` or ``.`` (which Typst would read as a call or a field access).
"""

from __future__ import annotations

import copy
import re
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from lxml import etree

from openbooktranslation.xmlutil import EPUB_NS, XML_NS, Element, is_element, local_name

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"

PX_TO_PT = 0.75
"""CSS pixels to points (96 px per inch, 72 pt per inch)."""

INLINE_IMAGE_MAX_PX = 64
"""Images in a line of text up to this height (CSS px) stay in the line; taller ones are
shown as figures between paragraphs."""

MAX_COLUMNS = 64
"""Largest number of table columns (and ``colspan``) taken from the book."""

_WS_RUN = re.compile(r"[ \t\r\n\f]+")
_LANG_TAG = re.compile(r"^[A-Za-z]{2,3}$")
_REGION_TAG = re.compile(r"^[A-Za-z]{2}$")
_ITALIC = re.compile(r"font-style\s*:\s*(italic|oblique)", re.IGNORECASE)
_BOLD = re.compile(r"font-weight\s*:\s*(bold|bolder|[6-9]00)\b", re.IGNORECASE)
_SAFE_LINK = re.compile(r"^(https?://|mailto:)\S+$", re.IGNORECASE)

# Characters that end a line or separate text: a space in a one-line literal.
_SPACES = frozenset("\n\t\r\x0b\x0c\x85\u2028\u2029")

HEADINGS = {f"h{level}": level for level in range(1, 7)}
CONTAINERS = frozenset(
    {
        "address",
        "article",
        "aside",
        "body",
        "center",
        "details",
        "div",
        "figcaption",
        "footer",
        "header",
        "hgroup",
        "main",
        "nav",
        "p",
        "section",
        "summary",
    }
)
"""Elements whose content becomes paragraphs (and nested blocks)."""
BLOCKS = (
    CONTAINERS
    | frozenset(HEADINGS)
    | {
        "blockquote",
        "dl",
        "figure",
        "hr",
        "ol",
        "pre",
        "table",
        "ul",
    }
)
"""Elements that start a block: they end the paragraph before them."""
_BLOCKISH = BLOCKS | {"caption", "dd", "dt", "li", "td", "th", "tr"}
"""Elements at whose edges whitespace is dropped (see :func:`collapse_whitespace`)."""
DROPPED = frozenset(
    {
        "area",
        "base",
        "button",
        "canvas",
        "embed",
        "head",
        "iframe",
        "input",
        "link",
        "map",
        "meta",
        "noscript",
        "param",
        "rp",
        "rt",
        "script",
        "select",
        "source",
        "style",
        "template",
        "textarea",
        "title",
        "track",
        "wbr",
    }
)
"""Elements left out with their content, silently."""
EMPHASIS = frozenset({"em", "i", "cite", "dfn", "var"})
STRONG = frozenset({"strong", "b"})
STRIKE = frozenset({"s", "del", "strike"})
UNDERLINE = frozenset({"u", "ins"})
CODE = frozenset({"code", "kbd", "samp", "tt"})
INLINE = (
    EMPHASIS
    | STRONG
    | STRIKE
    | UNDERLINE
    | CODE
    | {"a", "abbr", "br", "img", "math", "small", "span", "sub", "sup", "svg"}
)
"""Inline elements with a mapping of their own (others are transparent)."""
NOTE_TYPES = frozenset({"footnote", "endnote", "rearnote", "note"})
ORNAMENT = '#align(center)[#"*\u2003*\u2003*"]'


def typst_string(text: str, *, multiline: bool = False) -> str:
    """A Typst string literal (``"…"``, quotes included) that evaluates to ``text``.

    ``\\`` and ``"`` are escaped. Line breaks, tabs and other separators become spaces
    (with ``multiline``, line breaks and tabs are kept as ``\\n`` and ``\\t``); other control
    characters and lone surrogates are dropped.
    """
    if multiline:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    out = ['"']
    for char in text:
        if char == "\\":
            out.append("\\\\")
        elif char == '"':
            out.append('\\"')
        elif multiline and char == "\n":
            out.append("\\n")
        elif multiline and char == "\t":
            out.append("\\t")
        elif char in _SPACES:
            out.append(" ")
        elif unicodedata.category(char) not in ("Cc", "Cs"):
            out.append(char)
    out.append('"')
    return "".join(out)


def typst_lang(tag: str | None) -> tuple[str, str | None]:
    """Typst's ``lang`` and ``region`` for a BCP 47 language tag.

    ``pt-BR`` → ``("pt", "BR")``, ``zh-Hant-TW`` → ``("zh", "TW")``, ``sr-Latn`` →
    ``("sr", None)``, ``es-419`` → ``("es", None)`` (Typst takes two-letter regions only).
    An invalid tag gives ``("en", None)``.
    """
    parts = (tag or "").strip().replace("_", "-").split("-")
    if not _LANG_TAG.match(parts[0]):
        return "en", None
    region = next((part.upper() for part in parts[1:] if _REGION_TAG.match(part)), None)
    return parts[0].lower(), region


def _other_language(span: tuple[str, str | None], document: tuple[str, str | None]) -> bool:
    """Another language, or another region when both name one (``en-GB`` text in an ``en``
    document is not wrapped)."""
    if span[0] != document[0]:
        return True
    return span[1] is not None and document[1] is not None and span[1] != document[1]


def text_args(tag: str | None) -> str:
    """``lang: "pt", region: "BR"`` (arguments of Typst's ``text``) for a language tag."""
    lang, region = typst_lang(tag)
    args = f"lang: {typst_string(lang)}"
    if region is not None:
        args += f", region: {typst_string(region)}"
    return args


@dataclass(frozen=True)
class ImageRef:
    """An image ready for Typst."""

    path: str
    """Path relative to the compilation root (e.g. ``assets/img-0001.png``)."""
    width: int | None = None
    """Natural size in CSS pixels (``None``: unknown, e.g. an SVG without a size)."""
    height: int | None = None

    @property
    def tall(self) -> bool:
        """Too tall to sit in a line of text."""
        return self.height is None or self.height > INLINE_IMAGE_MAX_PX


ImageResolver = Callable[[str], ImageRef | None]
"""Turns an ``img`` ``src`` (as written in the document) into an image, or ``None``."""


@dataclass(frozen=True)
class TextArea:
    """The size of a page's text area, in points."""

    width: float
    height: float


def _number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def image_call(image: ImageRef, area: TextArea, *, alt: str | None = None) -> str:
    """``image(...)`` at the image's natural size, shrunk to fit ``area`` if needed."""
    args = [typst_string(image.path)]
    if image.width and image.height:
        width, height = image.width * PX_TO_PT, image.height * PX_TO_PT
        # leave room for a caption under a full-page image
        scale = min(1.0, area.width / width, area.height * 0.85 / height)
        args.append(f"width: {_number(width * scale)}pt")
    else:
        args.append("width: 100%")
    if alt:
        args.append(f"alt: {typst_string(alt)}")
    return f"image({', '.join(args)})"


def inline_image_call(image: ImageRef, *, alt: str | None = None) -> str:
    """An image in a line of text, as tall as the text."""
    alt_arg = f", alt: {typst_string(alt)}" if alt else ""
    return f"#box(image({typst_string(image.path)}, height: 1.2em{alt_arg}))"


def _attr(node: Element, name: str, namespace: str) -> str | None:
    """A namespaced attribute, or the same attribute with its prefix written out (documents
    read with the HTML parser)."""
    value = node.get(f"{{{namespace}}}{name}")
    if value is not None:
        return value
    prefix = {EPUB_NS: "epub", XML_NS: "xml", XLINK_NS: "xlink"}[namespace]
    return node.get(f"{prefix}:{name}")


def _epub_types(node: Element) -> set[str]:
    return set((_attr(node, "type", EPUB_NS) or "").split())


def _is_page_break(node: Element) -> bool:
    return "pagebreak" in _epub_types(node) or node.get("role") == "doc-pagebreak"


def _is_note(node: Element) -> bool:
    return local_name(node) == "aside" and bool(_epub_types(node) & NOTE_TYPES)


def _integer(value: str | None) -> int | None:
    try:
        return int((value or "").strip())
    except ValueError:
        return None


def collapse_whitespace(root: Element) -> None:
    """Collapse whitespace in place like an HTML renderer.

    Runs of spaces, tabs and line breaks become one space; whitespace at the start of a
    block, after a line break or after another space is dropped. ``pre`` keeps its
    whitespace. NBSP and other Unicode spaces are not whitespace here.
    """
    space = True
    in_pre = 0

    def collapse(text: str | None) -> str | None:
        nonlocal space
        if not text:
            return text
        text = _WS_RUN.sub(" ", text)
        if space and text.startswith(" "):
            text = text[1:]
        if text:
            space = text.endswith(" ")
        return text

    for event, node in etree.iterwalk(root, events=("start", "end")):
        name = local_name(node)
        if event == "start":
            if name == "pre":
                in_pre += 1
            if name in _BLOCKISH:
                space = True
            if is_element(node) and not in_pre:
                node.text = collapse(node.text)
            continue
        if name == "pre":
            in_pre -= 1
        if name in _BLOCKISH or name == "br":
            space = True
        elif name in ("img", "svg", "math"):
            space = False
        if not in_pre and node is not root:
            node.tail = collapse(node.tail)


@dataclass
class _Part:
    """A piece of inline content: text, generated markup, or an image."""

    text: str = ""
    markup: str = ""
    visible: bool = True
    """``False`` for markup that shows nothing by itself (a line break)."""
    image: ImageRef | None = None
    alt: str | None = None

    @property
    def shows(self) -> bool:
        return bool(self.text) or self.image is not None or (self.visible and bool(self.markup))


@dataclass
class Converter:
    """Converts the ``body`` of one (X)HTML document to Typst markup.

    ``language`` is the language of the text: text marked with another ``lang`` gets its own
    hyphenation. ``images`` resolves ``img`` sources; images it cannot resolve are left out
    (it says why). ``area`` is the page's text area, which images are shrunk to fit.
    ``name`` names the document in :attr:`warnings`.
    """

    language: str
    images: ImageResolver
    area: TextArea
    name: str = "the document"
    warnings: list[str] = field(default_factory=list[str])
    headings: int = 0
    """Number of headings written."""
    _shift: int = 0
    _warned: set[str] = field(default_factory=set[str])

    def convert(self, body: Element) -> str:
        """Typst markup for the content of ``body`` (which is not changed)."""
        body = copy.deepcopy(body)
        collapse_whitespace(body)
        levels = [HEADINGS[name] for node in body.iter() if (name := local_name(node)) in HEADINGS]
        self._shift = min(levels, default=1) - 1
        return "\n\n".join(self._flow(body))

    # ------------------------------------------------------------ helpers

    def _warn_once(self, key: str, message: str) -> None:
        if key not in self._warned:
            self._warned.add(key)
            self.warnings.append(f"{self.name}: {message}")

    def _dropped(self, node: Element) -> bool:
        return local_name(node) in DROPPED or _is_page_break(node)

    def _children(self, node: Element) -> Iterator[Element]:
        for child in node:
            if is_element(child) and not self._dropped(child):
                yield child

    def _is_block(self, node: Element) -> bool:
        name = local_name(node)
        if name in BLOCKS:
            return True
        if name in INLINE:
            return False
        # an unknown element is transparent: it is a block when it holds blocks
        return any(self._is_block(child) for child in self._children(node))

    def _render(self, parts: list[_Part]) -> str:
        out: list[str] = []
        for part in parts:
            if part.image is not None:
                out.append(inline_image_call(part.image, alt=part.alt))
            elif part.markup:
                out.append(part.markup)
            elif part.text:
                out.append("#" + typst_string(part.text))
        return "".join(out)

    def _wrap(self, prefix: str, parts: list[_Part], suffix: str = "]") -> list[_Part]:
        if not any(part.shows for part in parts):
            return parts
        return [_Part(markup=prefix + self._render(parts) + suffix)]

    def _figure(self, image: ImageRef, alt: str | None, caption: str = "") -> str:
        call = image_call(image, self.area, alt=alt)
        if caption:
            return f"#figure({call}, caption: [{caption}])"
        return f"#figure({call})"

    def _join(self, blocks: list[str]) -> str:
        return "\n\n".join(blocks)

    # ------------------------------------------------------------ blocks

    def _flow(self, node: Element) -> list[str]:
        """Blocks for the content of ``node``; inline runs become paragraphs."""
        blocks: list[str] = []
        run: list[_Part] = []
        if node.text:
            run.append(_Part(text=node.text))
        for child in node:
            if is_element(child) and not self._dropped(child):
                if self._is_block(child):
                    blocks.extend(self._paragraphs(run))
                    run = []
                    blocks.extend(self._block(child))
                else:
                    run.extend(self._inline(child))
            if child.tail:
                run.append(_Part(text=child.tail))
        blocks.extend(self._paragraphs(run))
        return blocks

    def _paragraphs(self, run: list[_Part]) -> list[str]:
        """Paragraphs for an inline run. An image alone in it, or a tall one, becomes a
        figure between paragraphs."""
        images = [part for part in run if part.image is not None]
        alone = len(images) == 1 and not any(part.text.strip() for part in run)
        blocks: list[str] = []
        current: list[_Part] = []

        def flush() -> None:
            parts = [part for part in current if part.text or part.markup or part.image]
            # a paragraph does not start or end with a space
            if parts and parts[0].text:
                parts[0] = _Part(text=parts[0].text.lstrip(" "))
            if parts and parts[-1].text:
                parts[-1] = _Part(text=parts[-1].text.rstrip(" "))
            if any(part.shows for part in parts):
                blocks.append(self._render(parts))
            current.clear()

        for part in run:
            if part.image is not None and (alone or part.image.tall):
                flush()
                blocks.append(self._figure(part.image, part.alt))
            else:
                current.append(part)
        flush()
        return blocks

    def _block(self, node: Element) -> list[str]:
        name = local_name(node)
        if name in HEADINGS:
            return self._heading(node, HEADINGS[name])
        if _is_note(node):
            inner = self._join(self._flow(node))
            return [f"#text(size: 0.85em)[{inner}]"] if inner else []
        if name in ("ul", "ol"):
            return self._list(node)
        if name == "dl":
            return self._terms(node)
        if name == "table":
            return self._table(node)
        if name == "blockquote":
            inner = self._join(self._flow(node))
            return [f"#quote(block: true)[{inner}]"] if inner else []
        if name == "pre":
            text = "".join(node.itertext()).removeprefix("\n").rstrip()
            if not text.strip():
                return []
            return [f"#raw({typst_string(text, multiline=True)}, block: true)"]
        if name == "figure":
            return self._figure_element(node)
        if name == "hr":
            return [ORNAMENT]
        return self._flow(node)

    def _heading(self, node: Element, level: int) -> list[str]:
        inner = self._render(self._content(node))
        if not inner:
            return []
        self.headings += 1
        level = max(1, min(6, level - self._shift))
        return [f"#heading(level: {level})[{inner}]"]

    def _item(self, node: Element) -> str:
        """The content of a list item, table cell or description (or of a stray child of a
        list, such as a nested ``ul`` that is not in an ``li``)."""
        if local_name(node) in ("li", "dd", "td", "th"):
            return self._join(self._flow(node))
        if self._is_block(node):
            return self._join(self._block(node))
        return self._join(self._paragraphs(self._inline(node)))

    def _list(self, node: Element) -> list[str]:
        items = [f"[{self._item(child)}]" for child in self._children(node)]
        if not items:
            return []
        if local_name(node) == "ul":
            return [f"#list({', '.join(items)})"]
        args: list[str] = []
        start = _integer(node.get("start"))
        if start is not None and start != 1:
            args.append(f"start: {start}")
        numbering = {"a": "a.", "A": "A.", "i": "i.", "I": "I."}.get(node.get("type") or "")
        if numbering is not None:
            args.append(f"numbering: {typst_string(numbering)}")
        return [f"#enum({', '.join([*args, *items])})"]

    def _terms(self, node: Element) -> list[str]:
        pairs: list[tuple[list[str], list[str]]] = []

        def walk(parent: Element) -> None:
            for child in self._children(parent):
                name = local_name(child)
                if name == "dt":
                    term = self._render(self._content(child))
                    if pairs and not pairs[-1][1]:
                        pairs[-1][0].append(term)  # several terms for one description
                    else:
                        pairs.append(([term], []))
                elif name == "dd":
                    if not pairs:
                        pairs.append(([], []))
                    pairs[-1][1].append(self._item(child))
                else:
                    walk(child)  # <div> groups (HTML 5)

        walk(node)
        items = [
            "terms.item(["
            + "#linebreak()".join(term for term in terms if term)
            + "], ["
            + self._join([text for text in descriptions if text])
            + "])"
            for terms, descriptions in pairs
        ]
        return [f"#terms({', '.join(items)})"] if items else []

    def _table(self, node: Element) -> list[str]:
        blocks: list[str] = []
        rows: dict[str, list[Element]] = {"thead": [], "tbody": [], "tfoot": []}
        for child in self._children(node):
            name = local_name(child)
            if name == "caption":
                blocks.extend(self._flow(child))
            elif name == "tr":
                rows["tbody"].append(child)
            elif name in rows:
                rows[name].extend(r for r in self._children(child) if local_name(r) == "tr")
        ordered = [*rows["thead"], *rows["tbody"], *rows["tfoot"]]
        taken: set[tuple[int, int]] = set()
        placed: list[list[str]] = []
        columns = 0
        for index, row in enumerate(ordered):
            cells: list[str] = []
            column = 0
            for cell in self._children(row):
                if local_name(cell) not in ("td", "th"):
                    continue
                while (index, column) in taken:
                    column += 1
                colspan = max(1, min(MAX_COLUMNS, _integer(cell.get("colspan")) or 1))
                rowspan = _integer(cell.get("rowspan"))
                left = len(ordered) - index
                rowspan = left if rowspan == 0 else max(1, min(left, rowspan or 1))
                for row_offset in range(rowspan):
                    for column_offset in range(colspan):
                        taken.add((index + row_offset, column + column_offset))
                column += colspan
                content = self._item(cell)
                if local_name(cell) == "th" and content:
                    content = f"#strong[{content}]"
                spans: list[str] = []
                if colspan > 1:
                    spans.append(f"colspan: {colspan}")
                if rowspan > 1:
                    spans.append(f"rowspan: {rowspan}")
                cells.append(
                    f"table.cell({', '.join(spans)})[{content}]" if spans else f"[{content}]"
                )
            columns = max(columns, column)
            placed.append(cells)
        columns = min(columns, MAX_COLUMNS)
        if columns:
            body: list[str] = []
            for index, cells in enumerate(placed):
                free = sum(1 for column in range(columns) if (index, column) not in taken)
                body.extend([*cells, *(["[]"] * free)])
            blocks.append(f"#table(columns: {columns}, {', '.join(body)})")
        return blocks

    def _figure_element(self, node: Element) -> list[str]:
        images = [
            image
            for image in node.iter()
            if is_element(image) and local_name(image) in ("img", "svg")
        ]
        caption_node = next(
            (child for child in self._children(node) if local_name(child) == "figcaption"), None
        )
        parts = self._inline(images[0]) if len(images) == 1 else []
        if parts and parts[0].image is not None:
            caption = self._join(self._flow(caption_node)) if caption_node is not None else ""
            return [self._figure(parts[0].image, parts[0].alt, caption)]
        return self._flow(node)

    # ------------------------------------------------------------ inline

    def _content(self, node: Element) -> list[_Part]:
        """Inline parts for the content of ``node`` (blocks in it are flattened)."""
        parts: list[_Part] = []
        if node.text:
            parts.append(_Part(text=node.text))
        for child in node:
            if is_element(child) and not self._dropped(child):
                parts.extend(self._inline(child))
            if child.tail:
                parts.append(_Part(text=child.tail))
        return parts

    def _inline(self, node: Element) -> list[_Part]:
        """Inline parts for the element ``node`` (without its tail)."""
        name = local_name(node)
        if name == "br":
            return [_Part(markup="#linebreak()", visible=False)]
        if name == "img":
            return self._image(node.get("src"), node.get("alt"))
        if name == "svg":
            return self._svg(node)
        if name == "math":
            self._warn_once("math", "MathML formulas are not supported and were left out")
            return []
        if name in CODE:
            text = "".join(node.itertext())
            return [_Part(markup=f"#raw({typst_string(text)})")] if text.strip() else []
        parts = self._content(node)
        if name in EMPHASIS:
            return self._wrap("#emph[", parts)
        if name in STRONG:
            return self._wrap("#strong[", parts)
        if name in UNDERLINE:
            return self._wrap("#underline[", parts)
        if name in STRIKE:
            return self._wrap("#strike[", parts)
        if name == "sup":
            return self._wrap("#super[", parts)
        if name == "sub":
            return self._wrap("#sub[", parts)
        if name == "small":
            return self._wrap("#text(size: 0.85em)[", parts)
        if name == "a":
            href = (node.get("href") or "").strip()
            if _SAFE_LINK.match(href):
                return self._wrap(f"#link({typst_string(href)})[", parts)
            return parts
        if name == "span":
            return self._span(node, parts)
        return parts

    def _span(self, node: Element, parts: list[_Part]) -> list[_Part]:
        style = node.get("style") or ""
        if _ITALIC.search(style):
            parts = self._wrap("#emph[", parts)
        if _BOLD.search(style):
            parts = self._wrap("#strong[", parts)
        lang = _attr(node, "lang", XML_NS) or node.get("lang")
        if lang and _other_language(typst_lang(lang), typst_lang(self.language)):
            parts = self._wrap(f"#text({text_args(lang)})[", parts)
        return parts

    def _image(self, src: str | None, alt: str | None) -> list[_Part]:
        if not src or not src.strip():
            return []
        image = self.images(src.strip())
        if image is None:
            return []
        return [_Part(image=image, alt=(alt or "").strip() or None)]

    def _svg(self, node: Element) -> list[_Part]:
        """An SVG wrapper around one bitmap (common for full-page images) shows the bitmap;
        other drawings are left out."""
        images = [
            child for child in node.iter() if is_element(child) and local_name(child) == "image"
        ]
        if len(images) == 1:
            href = _attr(images[0], "href", XLINK_NS) or images[0].get("href")
            if href:
                return self._image(href, None)
        self._warn_once("svg", "SVG drawings in the text are not supported and were left out")
        return []
