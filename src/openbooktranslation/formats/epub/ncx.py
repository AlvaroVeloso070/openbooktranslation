"""EPUB 2 ``toc.ncx``: ``navLabel/text`` entries become ``toc_label`` blocks.

Labels under ``pageList`` (page numbers) are not translated.
"""

from __future__ import annotations

from dataclasses import dataclass

from openbooktranslation.model import Block, estimate_tokens, make_block_id
from openbooktranslation.placeholders import escape
from openbooktranslation.xmlutil import Element, local_name, normalize_ws

NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"
NCX_MEDIA_TYPE = "application/x-dtbncx+xml"


@dataclass
class NcxTarget:
    block: Block
    element: Element
    """The ``<text>`` element holding the label."""


def element_path(node: Element) -> str:
    """Locator path of ``node`` built from local names, e.g. ``/ncx[1]/navMap[1]/navPoint[2]``."""
    steps: list[str] = []
    current: Element | None = node
    while current is not None:
        name = local_name(current)
        parent = current.getparent()
        if parent is None:
            steps.append(f"{name}[1]")
        else:
            position = 1
            for sibling in parent:
                if sibling is current:
                    break
                if isinstance(sibling.tag, str) and local_name(sibling) == name:
                    position += 1
            steps.append(f"{name}[{position}]")
        current = parent
    return "/" + "/".join(reversed(steps))


def _inside_page_list(node: Element) -> bool:
    return any(local_name(ancestor).lower() == "pagelist" for ancestor in node.iterancestors())


def segment_ncx(root: Element, *, doc_index: int, href: str) -> list[NcxTarget]:
    """Blocks for every navigation label of an NCX document, in document order."""
    targets: list[NcxTarget] = []
    for label in root.iter():
        if local_name(label).lower() != "navlabel" or _inside_page_list(label):
            continue
        for text in label:
            if local_name(text).lower() != "text":
                continue
            source = escape(normalize_ws(text.text or ""))
            if not source:
                continue
            seq = len(targets)
            block = Block(
                id=make_block_id(doc_index, seq),
                document_href=href,
                seq=seq,
                locator=element_path(text),
                kind="toc_label",
                source=source,
                tokens=estimate_tokens(source),
            )
            targets.append(NcxTarget(block, text))
    return targets
