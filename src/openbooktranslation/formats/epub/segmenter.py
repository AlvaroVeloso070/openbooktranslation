"""Split an (X)HTML document into translatable blocks (architecture §3, segmentation rules).

- **Block-level tags:** ``p, h1-h6, li, dt, dd, blockquote, figcaption, caption, td, th, div,
  section, aside``. Structural containers (``body``, ``ul``, ``table``, ``figure``, ``nav``,
  ...) and any element that contains one of these also separate blocks.
- **A block** is the deepest block-level element that directly contains non-whitespace text.
  When an element mixes text with nested block elements, each contiguous text run becomes its
  own block (``kind="other"``).
- **Skipped:** the configured tags (default ``script, style, pre, code, math, svg``), elements
  with ``translate="no"``, ``epub:type="pagebreak"``, the ``page-list`` navigation (page
  numbers, like the NCX ``pageList``) and the extra CSS ``skip_selectors``.
  A skipped element inside a block becomes an opaque ``⟦n/⟧`` placeholder.
- **Navigation:** inside ``nav``, the ``a``/``span`` label of each ``li`` is its own
  ``toc_label`` block (EPUB allows nothing else in a navigation ``li``).

Locators are element paths built from local names, e.g. ``/html[1]/body[1]/section[1]/p[3]``.
A text run of a mixed-content element gets a ``#k`` suffix: the run that follows the element's
k-th block-level child (``#0`` is the run before the first one).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import cast

from cssselect import GenericTranslator, SelectorError
from cssselect.parser import Element as SelectorElement
from cssselect.xpath import XPathExpr

from openbooktranslation.formats.base import SegmentOptions
from openbooktranslation.model import Block, BlockKind, estimate_tokens, make_block_id
from openbooktranslation.placeholders import Encoded, encode, strip_placeholders
from openbooktranslation.xmlutil import EPUB_NS, Element, local_name

BLOCK_TAGS = frozenset(
    {
        "p",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
        "dt",
        "dd",
        "blockquote",
        "figcaption",
        "caption",
        "td",
        "th",
        "div",
        "section",
        "aside",
    }
)
"""Block-level tags from architecture §3: the elements that become blocks."""

STRUCTURAL_TAGS = frozenset(
    {
        "html",
        "head",
        "body",
        "article",
        "header",
        "footer",
        "nav",
        "main",
        "figure",
        "hgroup",
        "address",
        "details",
        "summary",
        "ul",
        "ol",
        "dl",
        "menu",
        "table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "colgroup",
        "col",
        "hr",
        "pre",
        "form",
        "fieldset",
        "legend",
        "center",
        "dialog",
        "noscript",
    }
)
"""Other block-level containers: they separate blocks but are not blocks themselves."""

KIND_BY_TAG: dict[str, BlockKind] = {
    "h1": "heading",
    "h2": "heading",
    "h3": "heading",
    "h4": "heading",
    "h5": "heading",
    "h6": "heading",
    "p": "paragraph",
    "div": "paragraph",
    "blockquote": "paragraph",
    "li": "list_item",
    "dt": "list_item",
    "dd": "list_item",
    "td": "table_cell",
    "th": "table_cell",
    "figcaption": "caption",
    "caption": "caption",
}

EPUB_TYPE = f"{{{EPUB_NS}}}type"
_SKIPPED_TYPES = frozenset({"pagebreak", "page-list"})
"""``epub:type`` values whose element is never translated (page numbers)."""


class _AnyNamespaceTranslator(GenericTranslator):
    """CSS → XPath where a bare type selector (``p``) matches the element in any namespace."""

    def xpath_element(self, selector: SelectorElement) -> XPathExpr:
        if selector.element and selector.namespace is None:
            selector.namespace = "*"
        return super().xpath_element(selector)


class InvalidSelectorError(ValueError):
    """A ``skip_selectors`` entry is not a valid CSS selector."""


def _selected(root: Element, selectors: Iterable[str]) -> set[Element]:
    translator = _AnyNamespaceTranslator()
    selected: set[Element] = set()
    for selector in selectors:
        try:
            xpath = translator.css_to_xpath(selector)
        except SelectorError as exc:
            raise InvalidSelectorError(f"invalid skip selector {selector!r}: {exc}") from exc
        result: object = root.xpath(xpath)
        if isinstance(result, list):
            for node in cast(list[object], result):
                if isinstance(node, Element):
                    selected.add(node)
    return selected


@dataclass
class Target:
    """A block plus the lxml nodes it was built from (used by the writer to apply text)."""

    block: Block
    container: Element
    lead_owner: Element
    """Element whose ``text`` (when it is ``container``) or ``tail`` holds the leading text."""
    nodes: list[Element] = field(default_factory=list[Element])
    """The inline nodes of the block, in order (their tails belong to the block)."""

    @property
    def lead_is_tail(self) -> bool:
        return self.lead_owner is not self.container

    @property
    def lead(self) -> str | None:
        return self.lead_owner.tail if self.lead_is_tail else self.lead_owner.text


def is_nav_label(node: Element) -> bool:
    """An ``a`` or ``span`` label of a ``li`` inside a ``nav`` element.

    EPUB navigation documents only allow one ``a``/``span`` (and a nested ``ol``) in each
    ``li``, so the label itself is the block: a translation cannot move text outside it.
    """
    if local_name(node) not in ("a", "span"):
        return False
    parent = node.getparent()
    if parent is None or local_name(parent) != "li":
        return False
    return any(local_name(ancestor) == "nav" for ancestor in node.iterancestors())


class _Segmenter:
    def __init__(self, root: Element, doc_index: int, href: str, options: SegmentOptions) -> None:
        self.doc_index = doc_index
        self.href = href
        self.skip_tags = frozenset(tag.lower() for tag in options.skip_tags)
        self.selected = _selected(root, options.skip_selectors)
        self.targets: list[Target] = []
        self._contains_block: dict[Element, bool] = {}

    def is_skipped(self, node: Element) -> bool:
        if not isinstance(node.tag, str):
            return False
        return (
            local_name(node) in self.skip_tags
            or node.get("translate", "").strip().lower() == "no"
            or any(t in _SKIPPED_TYPES for t in node.get(EPUB_TYPE, "").split())
            or node in self.selected
        )

    def is_blockish(self, node: Element) -> bool:
        """Block-level by tag, or an inline element that contains block-level elements."""
        if not isinstance(node.tag, str):
            return False
        cached = self._contains_block.get(node)
        if cached is None:
            name = local_name(node)
            cached = (
                name in BLOCK_TAGS
                or name in STRUCTURAL_TAGS
                or is_nav_label(node)
                or any(self.is_blockish(child) for child in node)
            )
            self._contains_block[node] = cached
        return cached

    def add(
        self,
        container: Element,
        lead_owner: Element,
        nodes: list[Element],
        locator: str,
        kind: BlockKind,
    ) -> None:
        lead = lead_owner.text if lead_owner is container else lead_owner.tail
        encoded: Encoded = encode(lead, nodes, opaque=self.is_skipped)
        if not strip_placeholders(encoded.source).strip():
            return
        seq = len(self.targets)
        block = Block(
            id=make_block_id(self.doc_index, seq),
            document_href=self.href,
            seq=seq,
            locator=locator,
            kind=kind,
            source=encoded.source,
            spans=encoded.spans,
            tokens=estimate_tokens(encoded.source),
        )
        self.targets.append(Target(block, container, lead_owner, nodes))

    def walk(self, element: Element, path: str) -> None:
        if self.is_skipped(element):
            return
        children = list(element)
        block_children = [child for child in children if self.is_blockish(child)]
        if not block_children:
            kind = (
                "toc_label"
                if is_nav_label(element)
                else KIND_BY_TAG.get(local_name(element), "other")
            )
            self.add(element, element, children, path, kind)
            return
        run_owner = element
        run_nodes: list[Element] = []
        run_index = 0
        for child, child_path in _child_paths(element, path):
            if child_path is None or not self.is_blockish(child):
                run_nodes.append(child)
                continue
            self.add(element, run_owner, run_nodes, f"{path}#{run_index}", "other")
            self.walk(child, child_path)
            run_owner, run_nodes = child, []
            run_index += 1
        self.add(element, run_owner, run_nodes, f"{path}#{run_index}", "other")


def _child_paths(element: Element, path: str) -> Iterator[tuple[Element, str | None]]:
    """Children with their locator paths (``None`` for comments and processing instructions)."""
    counts: dict[str, int] = {}
    for child in element:
        if not isinstance(child.tag, str):
            yield child, None
            continue
        name = local_name(child)
        counts[name] = counts.get(name, 0) + 1
        yield child, f"{path}/{name}[{counts[name]}]"


def find_body(root: Element) -> tuple[Element, str]:
    """The ``body`` element (or the root when there is none) and its locator path."""
    root_path = f"/{local_name(root)}[1]"
    for child, child_path in _child_paths(root, root_path):
        if child_path is not None and local_name(child) == "body":
            return child, child_path
    return root, root_path


def segment(
    root: Element,
    *,
    doc_index: int,
    href: str,
    options: SegmentOptions | None = None,
) -> list[Target]:
    """Segment the ``body`` of a parsed (X)HTML document into blocks, in document order."""
    segmenter = _Segmenter(root, doc_index, href, options or SegmentOptions())
    body, path = find_body(root)
    segmenter.walk(body, path)
    return segmenter.targets


def document_title(root: Element, blocks: Iterable[Block]) -> str | None:
    """The first heading's text, else the ``<title>``, else ``None``."""
    for block in blocks:
        if block.kind == "heading":
            return strip_placeholders(block.source).strip() or None
    for node in root.iter():
        if local_name(node) == "title":
            text = " ".join("".join(node.itertext()).split())
            return text or None
    return None
