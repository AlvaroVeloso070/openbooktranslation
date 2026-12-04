"""Bilingual EPUB writer: each original block followed by its translation (E07).

The book keeps every original block; the translation is inserted next to it, reusing the
segmenter's :class:`~openbooktranslation.formats.epub.segmenter.Target` to find the nodes:

- **Paragraph-like blocks** (``p``, ``div``, ``blockquote``, ``section``, ``aside`` holding
  the whole block): a clone of the element follows the original, with the translated content,
  class ``obt-translation`` and ``lang``/``xml:lang`` set to the target language.
- **Other blocks** (list items, table cells, captions, text runs of mixed content): a
  ``<span class="obt-translation obt-block">`` is appended to the block's content (cloning a
  ``li`` or ``td`` would add list items or columns).
- **Headings and navigation labels:** "Original / Translation" in the same element (the
  translation in an inline ``span``), or the translation only (``headings="translation"``).
  The NCX gets the same text, as plain text.

Inserted nodes lose their ``id`` attributes (ids must stay unique). A stylesheet
(:data:`DEFAULT_CSS`, or the configured one) is added to the archive and the manifest, and
linked from every modified document; the OPF gains a ``dc:language`` for the target. Blocks
without a translation, or whose translation equals the source, are left as they are.
"""

from __future__ import annotations

import logging
import posixpath
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from openbooktranslation.formats.base import FormatOptions, WriteReport
from openbooktranslation.formats.epub.ncx import segment_ncx
from openbooktranslation.formats.epub.reader import DC_NS, open_archive, open_package
from openbooktranslation.formats.epub.segmenter import Target, is_nav_label, segment
from openbooktranslation.formats.epub.writer import (
    Pending,
    apply_fragment,
    find_target,
    rewrite_xml,
    write_archive,
)
from openbooktranslation.formats.errors import BookMismatchError
from openbooktranslation.model import Book, Document
from openbooktranslation.placeholders import Fragment, PlaceholderError, decode, parse
from openbooktranslation.xmlutil import (
    XML_NS,
    Element,
    close_empty_xhtml_elements,
    leading_ws,
    local_name,
    parse_document,
    serialize_document,
    trailing_ws,
)

logger = logging.getLogger(__name__)

HeadingMode = Literal["both", "translation"]

TRANSLATION_CLASS = "obt-translation"
BLOCK_CLASS = "obt-block"
CSS_NAME = "obt-bilingual.css"
CSS_ID = "obt-bilingual-css"
SEPARATOR = " / "

CLONE_TAGS = frozenset({"p", "div", "blockquote", "section", "aside"})
"""Block elements that are cloned: a sibling copy holds the translation."""
HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})

DEFAULT_CSS = """\
/* OpenBookTranslation: bilingual edition. Translations follow their original. */
.obt-translation {
  color: #3d4f6e;
}
p.obt-translation,
div.obt-translation,
blockquote.obt-translation,
section.obt-translation,
aside.obt-translation {
  margin-top: 0.3em;
}
span.obt-block {
  display: block;
  margin-top: 0.3em;
}
"""


@dataclass(frozen=True)
class BilingualOptions:
    headings: HeadingMode = "both"
    """Headings, navigation labels and the NCX: "Original / Translation" or the translation."""
    css: str | None = None
    """The stylesheet; ``None`` uses :data:`DEFAULT_CSS`."""


def write_bilingual_epub(
    source_path: Path,
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str,
    options: FormatOptions | None = None,
    bilingual: BilingualOptions | None = None,
) -> WriteReport:
    """Write a bilingual copy of the EPUB at ``source_path`` to ``out_path``.

    ``book`` must be the result of reading ``source_path`` with the same ``options``.
    """
    options = options or FormatOptions()
    bilingual = bilingual or BilingualOptions()
    if book.format != "epub":
        raise BookMismatchError(f"expected an EPUB book, got {book.format!r}")
    report = WriteReport()
    replacements: dict[str, bytes | None] = {}
    with open_archive(source_path) as archive:
        package = open_package(archive, options.limits)
        css_path = _free_name(
            posixpath.join(posixpath.dirname(package.opf_path), CSS_NAME), package.names
        )
        styled = False
        for document in book.documents:
            pending: Pending = []
            for block in document.blocks:
                text = translations.get(block.id)
                if text is None:
                    report.untranslated.append(block.id)
                elif text != block.source:
                    pending.append((block, text))
            if not pending:
                continue
            try:
                data = archive.read(document.href)
            except KeyError:
                raise BookMismatchError(f"{document.href} is not in {source_path.name}") from None
            if document.href == package.ncx_path:
                new = _rewrite_ncx(data, document, pending, report, bilingual.headings)
            else:
                css_href = quote(posixpath.relpath(css_path, posixpath.dirname(document.href)))
                new = _rewrite_xhtml(
                    data, document, pending, report, options, target_language, bilingual, css_href
                )
                styled = styled or new is not None
            if new is not None:
                replacements[document.href] = new
                report.rewritten.append(document.href)

        css_href = quote(posixpath.relpath(css_path, posixpath.dirname(package.opf_path)))
        opf = rewrite_xml(
            archive.read(package.opf_path),
            lambda root: _update_opf(root, target_language, css_href if styled else None),
        )
        if opf is not None:
            replacements[package.opf_path] = opf
            report.rewritten.append(package.opf_path)
        css = (DEFAULT_CSS if bilingual.css is None else bilingual.css).encode("utf-8")
        additions = {css_path: css} if styled else {}
        write_archive(archive, out_path, replacements, additions)
    return report


def _free_name(path: str, names: set[str]) -> str:
    """``path``, or ``path`` with a numeric suffix when the archive already has it."""
    if path not in names:
        return path
    stem, ext = posixpath.splitext(path)
    counter = 2
    while f"{stem}-{counter}{ext}" in names:
        counter += 1
    return f"{stem}-{counter}{ext}"


def _namespace(element: Element) -> str:
    tag = element.tag if isinstance(element.tag, str) else ""
    return tag[1:].split("}", 1)[0] if tag.startswith("{") else ""


def _qualified(element: Element, name: str) -> str:
    namespace = _namespace(element)
    return f"{{{namespace}}}{name}" if namespace else name


def _strip_ids(node: Element) -> None:
    for element in node.iter():
        if isinstance(element.tag, str):
            element.attrib.pop("id", None)
            element.attrib.pop(f"{{{XML_NS}}}id", None)


def _language_attributes(root: Element, *, is_html: bool) -> tuple[str, ...]:
    """The language attributes a document uses: ``lang`` (HTML, EPUB 3) and ``xml:lang``
    (XHTML); an XHTML 1.1 document (only ``xml:lang`` on its root) gets ``xml:lang`` only."""
    xml_lang = f"{{{XML_NS}}}lang"
    if is_html:
        return ("lang",)
    if root.get(xml_lang) is not None and root.get("lang") is None:
        return (xml_lang,)
    return ("lang", xml_lang)


def _set_language(element: Element, language: str, *, lang_attrs: tuple[str, ...]) -> None:
    for name in lang_attrs:
        element.set(name, language)


def _add_class(element: Element, *names: str) -> None:
    classes = (element.get("class") or "").split()
    element.set("class", " ".join([*classes, *(n for n in names if n not in classes)]))


def _end_of_run(target: Target) -> tuple[Element, bool, int]:
    """Where the block's inline content ends: the node whose text (``False``) or tail
    (``True``) holds the last text, and the index in the container to insert after it."""
    container = target.container
    if target.nodes:
        last = target.nodes[-1]
        return last, True, container.index(last) + 1
    if target.lead_is_tail:
        return target.lead_owner, True, container.index(target.lead_owner) + 1
    return container, False, 0


def _append_to_block(target: Target, text: str, children: list[Element]) -> None:
    """Append ``text`` and ``children`` at the end of the block's content, before the
    block's trailing whitespace (and before anything that follows the run)."""
    owner, is_tail, index = _end_of_run(target)
    current = (owner.tail if is_tail else owner.text) or ""
    after = trailing_ws(current)
    head = current[: len(current) - len(after)] + text
    if children:
        children[-1].tail = (children[-1].tail or "") + after
    else:
        head += after
    if is_tail:
        owner.tail = head or None
    else:
        owner.text = head or None
    for offset, child in enumerate(children):
        target.container.insert(index + offset, child)


def _translation_span(
    target: Target, fragment: Fragment, language: str, *, block: bool, lang_attrs: tuple[str, ...]
) -> Element:
    span = target.container.makeelement(_qualified(target.container, "span"), {})
    _add_class(span, TRANSLATION_CLASS, *([BLOCK_CLASS] if block else []))
    _set_language(span, language, lang_attrs=lang_attrs)
    span.text = fragment.text or None
    span.extend(fragment.children)
    _strip_ids(span)
    return span


def _clone_after(
    target: Target, fragment: Fragment, language: str, *, lang_attrs: tuple[str, ...]
) -> None:
    original = target.container
    clone = original.makeelement(original.tag, {})
    for name, value in original.attrib.items():
        if name not in ("id", f"{{{XML_NS}}}id"):
            clone.set(name, value)
    _add_class(clone, TRANSLATION_CLASS)
    _set_language(clone, language, lang_attrs=lang_attrs)
    clone.text = fragment.text or None
    clone.extend(fragment.children)
    _strip_ids(clone)
    # The clone takes the original's tail; the original gets the indentation before it.
    previous = original.getprevious()
    parent = original.getparent()
    before = previous.tail if previous is not None else (parent.text if parent is not None else "")
    tail = original.tail
    original.tail = leading_ws(before) or leading_ws(tail) or None
    clone.tail = tail
    original.addnext(clone)


def _is_whole_element(target: Target) -> bool:
    """The block is the element's entire content (not a text run of mixed content)."""
    return "#" not in target.block.locator and not target.lead_is_tail


def _insert(
    target: Target,
    fragment: Fragment,
    language: str,
    headings: HeadingMode,
    *,
    lang_attrs: tuple[str, ...],
) -> None:
    name = local_name(target.container)
    whole = _is_whole_element(target)
    if whole and (name in HEADING_TAGS or is_nav_label(target.container)):
        if headings == "translation":
            apply_fragment(target, fragment)
            _set_language(target.container, language, lang_attrs=lang_attrs)
        else:
            span = _translation_span(target, fragment, language, block=False, lang_attrs=lang_attrs)
            _append_to_block(target, SEPARATOR, [span])
    elif whole and name in CLONE_TAGS:
        _clone_after(target, fragment, language, lang_attrs=lang_attrs)
    else:
        span = _translation_span(target, fragment, language, block=True, lang_attrs=lang_attrs)
        _append_to_block(target, "", [span])


def _link_stylesheet(root: Element, href: str) -> None:
    head = next((child for child in root if local_name(child) == "head"), None)
    if head is None:
        head = root.makeelement(_qualified(root, "head"), {})
        root.insert(0, head)
    link = head.makeelement(
        _qualified(root, "link"), {"rel": "stylesheet", "type": "text/css", "href": href}
    )
    if len(head):
        link.tail = head[-1].tail
        head[-1].tail = head.text or "\n"
    head.append(link)


def _rewrite_xhtml(
    data: bytes,
    document: Document,
    pending: Pending,
    report: WriteReport,
    options: FormatOptions,
    target_language: str,
    bilingual: BilingualOptions,
    css_href: str,
) -> bytes | None:
    parsed = parse_document(data, name=document.href)
    targets = {
        target.block.locator: target
        for target in segment(
            parsed.root,
            doc_index=document.index,
            href=document.href,
            options=options.segmentation,
        )
    }
    # Resolve every target before changing the tree (insertions shift positions).
    resolved = [
        (find_target(targets, block, document.href), block, text) for block, text in pending
    ]
    lang_attrs = _language_attributes(parsed.root, is_html=parsed.is_html)
    changed = False
    for target, block, text in resolved:
        try:
            fragment = decode(text, block.spans, nsmap=target.container.nsmap)
        except PlaceholderError as exc:
            logger.warning("invalid translation for block %s: %s", block.id, exc)
            report.invalid.append(block.id)
            continue
        _insert(target, fragment, target_language, bilingual.headings, lang_attrs=lang_attrs)
        changed = True
    if not changed:
        return None
    _link_stylesheet(parsed.root, css_href)
    if not parsed.is_html:
        close_empty_xhtml_elements(parsed.root)
    return serialize_document(parsed)


def _rewrite_ncx(
    data: bytes, document: Document, pending: Pending, report: WriteReport, headings: HeadingMode
) -> bytes | None:
    def mutate(root: Element) -> bool:
        targets = {
            target.block.locator: target
            for target in segment_ncx(root, doc_index=document.index, href=document.href)
        }
        changed = False
        for block, text in pending:
            target = find_target(targets, block, document.href)
            try:
                plain = "".join(token.text for token in parse(text, []))
            except PlaceholderError as exc:
                logger.warning("invalid translation for block %s: %s", block.id, exc)
                report.invalid.append(block.id)
                continue
            original = target.element.text or ""
            label = original.strip()
            new = plain if headings == "translation" else f"{label}{SEPARATOR}{plain}"
            target.element.text = leading_ws(original) + new + trailing_ws(original)
            changed = True
        return changed

    return rewrite_xml(data, mutate)


def _update_opf(opf: Element, language: str, css_href: str | None) -> bool:
    """Add a ``dc:language`` for the translation, and the stylesheet to the manifest."""
    changed = False
    languages = list(opf.iter(f"{{{DC_NS}}}language"))
    if languages and all((node.text or "").strip() != language for node in languages):
        last = languages[-1]
        node = last.makeelement(f"{{{DC_NS}}}language", {})
        node.text = language
        node.tail = last.tail
        last.addnext(node)
        changed = True
    if css_href is not None:
        manifest = next((n for n in opf.iter() if local_name(n) == "manifest"), None)
        if manifest is None:
            logger.warning("the OPF has no manifest; the bilingual stylesheet is not listed")
        else:
            ids = {node.get("id") for node in opf.iter() if isinstance(node.tag, str)}
            item_id = _free_id(CSS_ID, ids)
            item = manifest.makeelement(
                _qualified(manifest, "item"),
                {"id": item_id, "href": css_href, "media-type": "text/css"},
            )
            if len(manifest):
                item.tail = manifest[-1].tail
                manifest[-1].tail = manifest.text or "\n"
            manifest.append(item)
            changed = True
    return changed


def _free_id(base: str, taken: set[str | None]) -> str:
    candidate, counter = base, 2
    while candidate in taken:
        candidate, counter = f"{base}-{counter}", counter + 1
    return candidate


__all__ = [
    "DEFAULT_CSS",
    "BilingualOptions",
    "HeadingMode",
    "write_bilingual_epub",
]
