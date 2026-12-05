"""Write the book's title and authors in the target language into an EPUB (E16).

:func:`set_epub_metadata` copies an EPUB, changing only the OPF and the NCX:

- **Title**: the main ``dc:title`` (the one refined with ``title-type`` ``main``, else the
  first) gets the new text. Sort keys and alternate-script forms of the old title
  (``opf:file-as``, ``meta refines`` with ``file-as`` / ``alternate-script``, Calibre's
  ``title_sort``) are dropped, since they would describe the old title.
- **Authors**: the ``dc:creator`` elements with the role ``aut`` (an EPUB 2 ``opf:role``
  attribute or an EPUB 3 ``role`` refinement) or no role at all. With as many new names as
  there are author creators, each gets its new name (dropping its sort key and
  alternate-script forms when the name changes). Otherwise they are all removed and the new
  names are inserted where the first one was. Creators with another role (illustrator,
  translator...) are left untouched, and a new name that is already one of them is not
  added twice.
- **NCX**: ``docTitle/text`` and ``docAuthor/text`` get the new title and names.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from lxml import etree

from openbooktranslation.formats.epub.ncx import NCX_NS
from openbooktranslation.formats.epub.reader import DC_NS, open_archive, open_package
from openbooktranslation.formats.epub.writer import rewrite_xml, write_archive
from openbooktranslation.xmlutil import Element, local_name

OPF_NS = "http://www.idpf.org/2007/opf"
AUTHOR_ROLE = "aut"
_STALE_PROPERTIES = frozenset({"file-as", "alternate-script"})
_STALE_ATTRIBUTES = tuple(f"{{{OPF_NS}}}{name}" for name in ("file-as", "alt-rep", "alt-rep-lang"))
_CALIBRE_TITLE_SORT = "calibre:title_sort"


def set_epub_metadata(source: Path, out: Path, *, title: str, authors: Sequence[str]) -> None:
    """Copy the EPUB at ``source`` to ``out`` with ``title`` and ``authors`` in its metadata.

    ``out`` must not be ``source``.
    """
    replacements: dict[str, bytes | None] = {}
    with open_archive(source) as archive:
        package = open_package(archive)
        replacements[package.opf_path] = rewrite_xml(
            archive.read(package.opf_path), lambda opf: _update_opf(opf, title, authors)
        )
        if package.ncx_path is not None and package.ncx_path in package.names:
            replacements[package.ncx_path] = rewrite_xml(
                archive.read(package.ncx_path), lambda ncx: _update_ncx(ncx, title, authors)
            )
        write_archive(archive, out, replacements)


# ---------------------------------------------------------------- OPF


class _Opf:
    def __init__(self, root: Element) -> None:
        self.root = root
        self.epub2 = (root.get("version") or "3.0").startswith("2")
        metadata = next((node for node in root if local_name(node) == "metadata"), None)
        if metadata is None:
            nsmap = {None: OPF_NS} if root.prefix is None else None
            metadata = etree.SubElement(root, f"{{{OPF_NS}}}metadata", nsmap=nsmap)
            root.insert(0, metadata)
        self.metadata: Element = metadata
        self.ids = {value for node in root.iter() if (value := node.get("id"))}

    def metas(self, node: Element) -> list[Element]:
        """The ``meta`` elements that refine ``node``."""
        node_id = node.get("id")
        if not node_id:
            return []
        return [
            meta
            for meta in self.metadata
            if local_name(meta) == "meta" and meta.get("refines") == f"#{node_id}"
        ]

    def property(self, node: Element, name: str) -> str | None:
        meta = next((m for m in self.metas(node) if m.get("property") == name), None)
        return None if meta is None else (meta.text or "").strip()

    def role(self, node: Element) -> str | None:
        role = node.get(f"{{{OPF_NS}}}role") or self.property(node, "role")
        return role.strip() if role else None

    def drop_stale(self, node: Element) -> None:
        """Forget the sort key and the alternate-script forms of ``node``'s old text."""
        for name in _STALE_ATTRIBUTES:
            node.attrib.pop(name, None)
        for meta in self.metas(node):
            if meta.get("property") in _STALE_PROPERTIES:
                _remove(meta)

    def remove(self, node: Element) -> None:
        for meta in self.metas(node):
            _remove(meta)
        _remove(node)

    def free_id(self, base: str) -> str:
        candidate, counter = base, 1
        while candidate in self.ids:
            counter += 1
            candidate = f"{base}-{counter}"
        self.ids.add(candidate)
        return candidate

    def new_meta(self, attrib: dict[str, str]) -> Element:
        last = self.metadata[-1] if len(self.metadata) else None
        # Created in place with the package's default namespace: lxml would otherwise pick
        # any prefix bound to the OPF namespace ("opf:meta").
        nsmap = {None: OPF_NS} if self.root.prefix is None else None
        node = etree.SubElement(self.metadata, f"{{{OPF_NS}}}meta", attrib, nsmap=nsmap)
        _indent_like(node, last)
        return node


def _set_text(node: Element, text: str) -> bool:
    """Replace the content of ``node`` with ``text``; whether it changed."""
    if (node.text or "") == text and len(node) == 0:
        return False
    for child in list(node):
        node.remove(child)
    node.text = text
    return True


def _remove(node: Element) -> None:
    """Remove ``node``, keeping the indentation of what follows."""
    parent = node.getparent()
    if parent is None:  # pragma: no cover - never called on a root
        return
    previous = node.getprevious()
    if previous is not None:
        previous.tail = node.tail
    else:
        parent.text = node.tail
    parent.remove(node)


def _indent_like(node: Element, last: Element | None) -> None:
    """Indent ``node``, just appended after ``last``, like ``last``."""
    if last is None:
        return
    parent = node.getparent()
    node.tail = last.tail
    last.tail = (parent.text if parent is not None else None) or "\n"


def _main_title(opf: _Opf) -> Element | None:
    titles = list(opf.metadata.iter(f"{{{DC_NS}}}title"))
    main = next((t for t in titles if opf.property(t, "title-type") == "main"), None)
    return main if main is not None else next(iter(titles), None)


def _update_title(opf: _Opf, title: str) -> bool:
    node = _main_title(opf)
    if node is None:
        node = etree.SubElement(opf.metadata, f"{{{DC_NS}}}title")
        opf.metadata.insert(0, node)
        node.tail = opf.metadata.text
    if not _set_text(node, title):
        return False
    opf.drop_stale(node)
    for meta in list(opf.metadata):
        if local_name(meta) == "meta" and meta.get("name") == _CALIBRE_TITLE_SORT:
            _remove(meta)
    return True


def _update_authors(opf: _Opf, authors: Sequence[str]) -> bool:
    creators = list(opf.metadata.iter(f"{{{DC_NS}}}creator"))
    current = [node for node in creators if opf.role(node) in (None, AUTHOR_ROLE)]
    if len(current) == len(authors):
        changed = False
        for node, name in zip(current, authors, strict=True):
            if _set_text(node, name):
                opf.drop_stale(node)
                changed = True
        return changed
    others = {
        " ".join("".join(node.itertext()).split()).casefold()
        for node in creators
        if node not in current
    }
    anchor = current[0] if current else None
    for name in authors:
        if name.casefold() not in others:
            _new_creator(opf, name, anchor)
    for node in current:
        opf.remove(node)
    return True


def _new_creator(opf: _Opf, name: str, anchor: Element | None) -> Element:
    """A new author creator, before ``anchor`` (else at the end of the metadata)."""
    if anchor is None:
        last = opf.metadata[-1] if len(opf.metadata) else None
        node = etree.SubElement(opf.metadata, f"{{{DC_NS}}}creator")
        _indent_like(node, last)
    else:
        node = opf.metadata.makeelement(f"{{{DC_NS}}}creator")
        anchor.addprevious(node)
        node.tail = anchor.tail
    node.text = name
    if opf.epub2:
        node.set(f"{{{OPF_NS}}}role", AUTHOR_ROLE)
    else:
        node_id = opf.free_id("obt-creator")
        node.set("id", node_id)
        role = opf.new_meta(
            {"refines": f"#{node_id}", "property": "role", "scheme": "marc:relators"}
        )
        role.text = AUTHOR_ROLE
    return node


def _update_opf(root: Element, title: str, authors: Sequence[str]) -> bool:
    opf = _Opf(root)
    changed_title = _update_title(opf, title)
    changed_authors = _update_authors(opf, authors)
    return changed_title or changed_authors


# ---------------------------------------------------------------- NCX


def _ncx(name: str) -> str:
    return f"{{{NCX_NS}}}{name}"


def _ncx_text(parent: Element, text: str) -> bool:
    node = parent.find(_ncx("text"))
    if node is None:
        node = etree.SubElement(parent, _ncx("text"))
    return _set_text(node, text)


def _update_ncx(root: Element, title: str, authors: Sequence[str]) -> bool:
    changed = False
    doc_title = root.find(_ncx("docTitle"))
    if doc_title is not None:
        changed = _ncx_text(doc_title, title)
    doc_authors = root.findall(_ncx("docAuthor"))
    if len(doc_authors) == len(authors):
        for node, name in zip(doc_authors, authors, strict=True):
            changed = _ncx_text(node, name) or changed
        return changed
    anchor = doc_authors[0] if doc_authors else None
    if anchor is None:
        return changed  # no docAuthor to replace: the NCX does not need one
    for name in authors:
        node = etree.SubElement(root, _ncx("docAuthor"))
        etree.SubElement(node, _ncx("text")).text = name
        anchor.addprevious(node)
        node.tail = anchor.tail
    for node in doc_authors:
        _remove(node)
    return True


__all__ = ["set_epub_metadata"]
