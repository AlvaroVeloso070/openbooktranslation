"""EPUB writer: apply translations by rewriting XHTML in place (ADR 0003).

Every archive entry is copied unchanged, except:

- the XHTML documents (including ``nav.xhtml``) and ``toc.ncx`` whose blocks got a translation
  that differs from the source; their prolog (XML declaration, doctype), epilog and the
  leading/trailing whitespace of every block are preserved;
- the OPF, where ``dc:language`` is set to the target language.

``mimetype`` is written first and stored uncompressed; other entries keep their order and
compression method.
"""

from __future__ import annotations

import logging
import os
import tempfile
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from openbooktranslation.formats.base import FormatOptions, WriteReport
from openbooktranslation.formats.epub.ncx import segment_ncx
from openbooktranslation.formats.epub.reader import DC_NS, open_archive, open_package
from openbooktranslation.formats.epub.segmenter import Target, segment
from openbooktranslation.formats.errors import BookMismatchError
from openbooktranslation.model import Block, Book, Document
from openbooktranslation.placeholders import Fragment, PlaceholderError, decode, parse
from openbooktranslation.xmlutil import (
    XML_NS,
    Element,
    ParsedDocument,
    close_empty_xhtml_elements,
    leading_ws,
    local_name,
    parse_document,
    parse_xml,
    serialize_document,
    split_prolog,
    trailing_ws,
)

logger = logging.getLogger(__name__)

MIMETYPE = "mimetype"
EPUB_MIMETYPE = b"application/epub+zip"

Pending = list[tuple[Block, str]]


def write_epub(
    source_path: Path,
    book: Book,
    translations: Mapping[str, str],
    out_path: Path,
    target_language: str,
    options: FormatOptions | None = None,
) -> WriteReport:
    """Write a translated copy of the EPUB at ``source_path`` to ``out_path``.

    ``book`` must be the result of reading ``source_path`` with the same ``options``.
    Blocks without a translation keep their source text and are listed in the report.
    """
    options = options or FormatOptions()
    if book.format != "epub":
        raise BookMismatchError(f"expected an EPUB book, got {book.format!r}")
    report = WriteReport()
    replacements: dict[str, bytes | None] = {}
    with open_archive(source_path) as archive:
        package = open_package(archive, options.limits)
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
                new = _rewrite_ncx(data, document, pending, report)
            else:
                new = _rewrite_xhtml(data, document, pending, report, options, target_language)
            if new is not None:
                replacements[document.href] = new
                report.rewritten.append(document.href)

        opf = rewrite_xml(
            archive.read(package.opf_path), lambda root: _set_dc_language(root, target_language)
        )
        if opf is not None:
            replacements[package.opf_path] = opf
            report.rewritten.append(package.opf_path)
        write_archive(archive, out_path, replacements)
    return report


class _HasBlock(Protocol):
    @property
    def block(self) -> Block: ...


def find_target[T: _HasBlock](targets: Mapping[str, T], block: Block, href: str) -> T:
    target = targets.get(block.locator)
    if target is None or target.block.id != block.id or target.block.source != block.source:
        raise BookMismatchError(
            f"block {block.id} ({block.locator}) does not match {href}: the source file "
            "changed or was segmented with different options"
        )
    return target


def _rewrite_xhtml(
    data: bytes,
    document: Document,
    pending: Pending,
    report: WriteReport,
    options: FormatOptions,
    target_language: str,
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
    changed = False
    for block, text in pending:
        target = find_target(targets, block, document.href)
        try:
            fragment = decode(text, target.block.spans, nsmap=target.container.nsmap)
        except PlaceholderError as exc:
            logger.warning("invalid translation for block %s: %s", block.id, exc)
            report.invalid.append(block.id)
            continue
        apply_fragment(target, fragment)
        changed = True
    if not changed:
        return None
    _set_root_language(parsed.root, target_language)
    if not parsed.is_html:
        close_empty_xhtml_elements(parsed.root)
    return serialize_document(parsed)


def apply_fragment(target: Target, fragment: Fragment) -> None:
    """Replace the block's inline content, keeping its leading and trailing whitespace."""
    container = target.container
    lead = target.lead
    last_text = target.nodes[-1].tail if target.nodes else lead
    before, after = leading_ws(lead), trailing_ws(last_text)
    for node in target.nodes:
        container.remove(node)

    new_lead = before + fragment.text
    children = fragment.children
    if children:
        children[-1].tail = (children[-1].tail or "") + after
    else:
        new_lead += after
    if target.lead_is_tail:
        target.lead_owner.tail = new_lead or None
        index = container.index(target.lead_owner) + 1
    else:
        container.text = new_lead or None
        index = 0
    for offset, child in enumerate(children):
        container.insert(index + offset, child)


def _set_root_language(root: Element, language: str) -> None:
    """Update the root element's ``xml:lang`` / ``lang`` attributes when they exist."""
    for name in (f"{{{XML_NS}}}lang", "lang"):
        if root.get(name) is not None:
            root.set(name, language)


def _rewrite_ncx(
    data: bytes, document: Document, pending: Pending, report: WriteReport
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
            original = target.element.text
            target.element.text = leading_ws(original) + plain + trailing_ws(original)
            changed = True
        return changed

    return rewrite_xml(data, mutate)


def _set_dc_language(opf: Element, language: str) -> bool:
    node = next(opf.iter(f"{{{DC_NS}}}language"), None)
    if node is None:
        metadata = next((n for n in opf.iter() if local_name(n) == "metadata"), None)
        if metadata is None:
            logger.warning("the OPF has no metadata element; dc:language not set")
            return False
        node = metadata.makeelement(f"{{{DC_NS}}}language", nsmap={"dc": DC_NS})
        metadata.append(node)
    node.text = language
    return True


def rewrite_xml(data: bytes, mutate: Callable[[Element], bool]) -> bytes | None:
    """Parse strictly, apply ``mutate`` and serialize with the original prolog and epilog."""
    root = parse_xml(data)
    if not mutate(root):
        return None
    prolog, epilog = split_prolog(data)
    encoding = root.getroottree().docinfo.encoding or "UTF-8"
    return serialize_document(ParsedDocument(root, False, prolog, epilog, encoding))


def _copy_info(info: zipfile.ZipInfo) -> zipfile.ZipInfo:
    new = zipfile.ZipInfo(info.filename, date_time=info.date_time)
    new.compress_type = info.compress_type
    new.external_attr = info.external_attr
    new.create_system = info.create_system
    new.comment = info.comment
    return new


def write_archive(
    archive: zipfile.ZipFile,
    out_path: Path,
    replacements: Mapping[str, bytes | None],
    additions: Mapping[str, bytes] | None = None,
) -> None:
    """Copy ``archive`` to ``out_path`` with ``replacements``; ``additions`` (new entries,
    deflated) go at the end."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    handle, tmp_name = tempfile.mkstemp(dir=out_path.parent, prefix=".obt-", suffix=".epub")
    os.close(handle)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w") as out:
            infos = archive.infolist()
            original = next((i for i in infos if i.filename == MIMETYPE), None)
            mimetype = zipfile.ZipInfo(
                MIMETYPE, date_time=original.date_time if original else (1980, 1, 1, 0, 0, 0)
            )
            mimetype.compress_type = zipfile.ZIP_STORED
            out.writestr(mimetype, archive.read(original) if original else EPUB_MIMETYPE)
            written = {MIMETYPE}
            for info in infos:
                if info.filename in written:
                    continue
                written.add(info.filename)
                replacement = replacements.get(info.filename)
                data = replacement if replacement is not None else archive.read(info)
                out.writestr(_copy_info(info), data)
            for name, data in (additions or {}).items():
                if name in written:
                    raise ValueError(f"{name} is already in the archive")
                written.add(name)
                info = zipfile.ZipInfo(name, date_time=mimetype.date_time)
                info.compress_type = zipfile.ZIP_DEFLATED
                out.writestr(info, data)
        tmp.replace(out_path)
    finally:
        tmp.unlink(missing_ok=True)
