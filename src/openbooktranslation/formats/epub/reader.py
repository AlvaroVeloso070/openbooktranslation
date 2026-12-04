"""EPUB 2 and 3 reader: ``META-INF/container.xml`` → OPF → spine → XHTML documents.

The archive is checked before anything is parsed: entry count and sizes (zip bombs), unsafe
paths (zip-slip) and encrypted content (DRM) are rejected with clear errors.
"""

from __future__ import annotations

import logging
import posixpath
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urldefrag

from lxml import etree

from openbooktranslation.formats.base import ArchiveLimits, FormatOptions
from openbooktranslation.formats.epub.ncx import NCX_MEDIA_TYPE, segment_ncx
from openbooktranslation.formats.epub.segmenter import document_title, segment
from openbooktranslation.formats.errors import (
    BookTooLargeError,
    InvalidBookError,
    UnsafeBookError,
    UnsupportedBookError,
)
from openbooktranslation.model import Book, Document
from openbooktranslation.xmlutil import Element, local_name, parse_document, parse_xml

logger = logging.getLogger(__name__)

CONTAINER_PATH = "META-INF/container.xml"
ENCRYPTION_PATH = "META-INF/encryption.xml"
DC_NS = "http://purl.org/dc/elements/1.1/"
ENC_NS = "http://www.w3.org/2001/04/xmlenc#"
XHTML_MEDIA_TYPES = frozenset({"application/xhtml+xml", "text/html"})
# Font obfuscation is not DRM: fonts are copied unchanged, so it is accepted.
FONT_OBFUSCATION = frozenset(
    {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}
)


@dataclass(frozen=True)
class ManifestItem:
    id: str
    path: str
    """Path of the entry inside the archive (decoded and normalized)."""
    media_type: str
    properties: frozenset[str] = frozenset()


@dataclass
class EpubPackage:
    """What the reader and the writer need from the container and the OPF."""

    opf_path: str
    title: str | None
    authors: list[str]
    language: str | None
    manifest: dict[str, ManifestItem]
    spine: list[str]
    """Archive paths of the XHTML spine documents, in reading order, without duplicates."""
    nav_path: str | None = None
    ncx_path: str | None = None
    names: set[str] = field(default_factory=set[str])

    def content_paths(self) -> list[str]:
        """Documents that become :class:`Document` objects, in order: spine, nav, NCX."""
        paths = list(self.spine)
        if self.nav_path is not None and self.nav_path not in paths:
            paths.append(self.nav_path)
        if self.ncx_path is not None:
            paths.append(self.ncx_path)
        return [path for path in paths if path in self.names]


def check_archive(archive: zipfile.ZipFile, limits: ArchiveLimits) -> None:
    """Reject archives that are too large or contain unsafe paths."""
    infos = archive.infolist()
    if len(infos) > limits.max_entries:
        raise BookTooLargeError(
            f"the archive has {len(infos)} entries (limit: {limits.max_entries})"
        )
    total = 0
    for info in infos:
        check_entry_name(info.filename)
        if info.file_size > limits.max_entry_bytes:
            raise BookTooLargeError(
                f"entry {info.filename!r} is {info.file_size} bytes uncompressed "
                f"(limit: {limits.max_entry_bytes})"
            )
        total += info.file_size
        if total > limits.max_total_bytes:
            raise BookTooLargeError(
                f"the archive is over {limits.max_total_bytes} bytes uncompressed"
            )


def check_entry_name(name: str) -> None:
    """Reject absolute paths, drive letters and ``..`` components (zip-slip)."""
    parts = name.replace("\\", "/").split("/")
    if name.startswith(("/", "\\")) or (parts and parts[0].endswith(":")) or ".." in parts:
        raise UnsafeBookError(f"unsafe path in archive: {name!r}")


def resolve_href(base_path: str, href: str) -> str:
    """Resolve a (URL-encoded, relative) href against the archive path ``base_path``."""
    target, _ = urldefrag(href)
    target = unquote(target)
    if target.startswith("/") or "://" in target:
        raise UnsafeBookError(f"href points outside the archive: {href!r}")
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(base_path), target))
    if joined == ".." or joined.startswith("../"):
        raise UnsafeBookError(f"href points outside the archive: {href!r}")
    return joined


def _read_xml(archive: zipfile.ZipFile, name: str) -> Element:
    try:
        data = archive.read(name)
    except KeyError:
        raise InvalidBookError(f"missing {name}") from None
    try:
        return parse_xml(data)
    except etree.XMLSyntaxError as exc:
        raise InvalidBookError(f"{name} is not well-formed XML: {exc}") from exc


def _find_opf_path(archive: zipfile.ZipFile) -> str:
    container = _read_xml(archive, CONTAINER_PATH)
    rootfiles = [node for node in container.iter() if local_name(node) == "rootfile"]
    preferred = [
        node for node in rootfiles if node.get("media-type") == "application/oebps-package+xml"
    ]
    for node in preferred or rootfiles:
        full_path = node.get("full-path")
        if full_path:
            check_entry_name(full_path)
            return posixpath.normpath(full_path)
    raise InvalidBookError(f"{CONTAINER_PATH} does not name a package document")


def _first_text(root: Element, tag: str) -> str | None:
    for node in root.iter(tag):
        text = " ".join("".join(node.itertext()).split())
        if text:
            return text
    return None


def _language(value: str | None) -> str | None:
    """``dc:language``; ``und`` (undetermined, e.g. a converted PDF) counts as unknown."""
    return None if value is None or value.lower() == "und" else value


def _check_encryption(archive: zipfile.ZipFile, protected: set[str]) -> None:
    """Raise ``UnsupportedBookError("encrypted")`` if content documents are encrypted."""
    if ENCRYPTION_PATH not in archive.namelist():
        return
    try:
        root = parse_xml(archive.read(ENCRYPTION_PATH))
    except etree.XMLSyntaxError as exc:
        raise UnsupportedBookError("encrypted", f"unreadable {ENCRYPTION_PATH}") from exc
    for data in root.iter(f"{{{ENC_NS}}}EncryptedData"):
        method = data.find(f"{{{ENC_NS}}}EncryptionMethod")
        algorithm = method.get("Algorithm", "") if method is not None else ""
        if algorithm in FONT_OBFUSCATION:
            continue
        for reference in data.iter(f"{{{ENC_NS}}}CipherReference"):
            uri = reference.get("URI", "")
            # URIs in encryption.xml are relative to the root of the container.
            path = posixpath.normpath(unquote(urldefrag(uri)[0]).lstrip("/"))
            if path in protected:
                raise UnsupportedBookError(
                    "encrypted", f"{path} is encrypted (DRM-protected books are not supported)"
                )


def open_package(archive: zipfile.ZipFile, limits: ArchiveLimits | None = None) -> EpubPackage:
    """Check the archive and read the container and the package document (OPF)."""
    check_archive(archive, limits or ArchiveLimits())
    names = set(archive.namelist())
    opf_path = _find_opf_path(archive)
    opf = _read_xml(archive, opf_path)

    manifest: dict[str, ManifestItem] = {}
    for node in opf.iter():
        parent = node.getparent()
        if local_name(node) != "item" or parent is None or local_name(parent) != "manifest":
            continue
        item_id, href = node.get("id"), node.get("href")
        if not item_id or not href:
            continue
        manifest[item_id] = ManifestItem(
            id=item_id,
            path=resolve_href(opf_path, href),
            media_type=(node.get("media-type") or "").strip().lower(),
            properties=frozenset((node.get("properties") or "").split()),
        )

    spine: list[str] = []
    ncx_id: str | None = None
    for node in opf.iter():
        if local_name(node) == "spine":
            ncx_id = node.get("toc")
        if local_name(node) != "itemref":
            continue
        item = manifest.get(node.get("idref") or "")
        if item is None:
            logger.warning("spine item %r is not in the manifest", node.get("idref"))
            continue
        if item.media_type not in XHTML_MEDIA_TYPES:
            logger.info("skipping non-XHTML spine item %s (%s)", item.path, item.media_type)
            continue
        if item.path not in names:
            logger.warning("spine item %s is missing from the archive", item.path)
            continue
        if item.path not in spine:
            spine.append(item.path)

    nav = next((item for item in manifest.values() if "nav" in item.properties), None)
    ncx = manifest.get(ncx_id or "")
    if ncx is None:
        ncx = next((i for i in manifest.values() if i.media_type == NCX_MEDIA_TYPE), None)

    package = EpubPackage(
        opf_path=opf_path,
        title=_first_text(opf, f"{{{DC_NS}}}title"),
        authors=[
            text
            for node in opf.iter(f"{{{DC_NS}}}creator")
            if (text := " ".join("".join(node.itertext()).split()))
        ],
        language=_language(_first_text(opf, f"{{{DC_NS}}}language")),
        manifest=manifest,
        spine=spine,
        nav_path=nav.path if nav is not None else None,
        ncx_path=ncx.path if ncx is not None else None,
        names=names,
    )
    _check_encryption(archive, {opf_path, *package.content_paths()})
    return package


def open_archive(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise InvalidBookError(f"{path.name} is not a valid EPUB (zip) file") from exc


def read_epub(path: Path, options: FormatOptions | None = None) -> Book:
    """Read an EPUB 2 or 3 file into a :class:`Book`.

    Documents are the XHTML spine items in reading order, then the EPUB 3 navigation document
    (if it is not in the spine), then the EPUB 2 ``toc.ncx``.
    """
    options = options or FormatOptions()
    with open_archive(path) as archive:
        package = open_package(archive, options.limits)
        documents: list[Document] = []
        for index, href in enumerate(package.content_paths()):
            data = archive.read(href)
            if href == package.ncx_path:
                try:
                    root = parse_xml(data)
                except etree.XMLSyntaxError as exc:
                    raise InvalidBookError(f"{href} is not well-formed XML: {exc}") from exc
                blocks = [t.block for t in segment_ncx(root, doc_index=index, href=href)]
                documents.append(Document(index=index, href=href, blocks=blocks))
                continue
            parsed = parse_document(data, name=href)
            targets = segment(parsed.root, doc_index=index, href=href, options=options.segmentation)
            blocks = [target.block for target in targets]
            title = document_title(parsed.root, blocks)
            documents.append(Document(index=index, href=href, title=title, blocks=blocks))
    return Book(
        format="epub",
        title=package.title or PurePosixPath(path.name).stem,
        authors=package.authors,
        language=package.language,
        documents=documents,
    )
