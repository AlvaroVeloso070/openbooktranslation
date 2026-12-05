"""What the library shows of a book besides its text (E12): its cover and its chapter count.

The cover of a project is the one the user chose for exports (E11) when there is one, else
the book's own cover, found in the source EPUB (or the EPUB made at import from a PDF) with
the e-reader pass's detection. Finding it means opening the archive, so the result is cached
in ``<project>/cache/``: ``book.json`` records the source file's size and modification time,
and the image is ``book-cover.jpg`` (or ``.png``). The cache is rebuilt when the source
changes or a file is missing; a book without a cover is cached too.

A cover's ``version`` is a hash of the image, so a URL that carries it changes with the
image. Other sources (TXT, Markdown, DOCX) have no cover of their own.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

from openbooktranslation.formats.epub.cover import EXTENSIONS, CoverFormat
from openbooktranslation.formats.epub.ereader import EpubInspection, inspect_epub
from openbooktranslation.pipeline.config import atomic_write_text
from openbooktranslation.storage.paths import ProjectPaths
from openbooktranslation.storage.repository import DocumentInfo

logger = logging.getLogger(__name__)

INDEX_FILENAME = "book.json"
BOOK_COVER_STEM = "book-cover"
CACHE_VERSION = 1
_MEDIA_TYPES: dict[str, CoverFormat] = {".jpg": "image/jpeg", ".png": "image/png"}

CoverSource = Literal["custom", "found"]


@dataclass(frozen=True)
class CoverImage:
    path: Path
    media_type: CoverFormat
    version: str
    """A hash of the image: it changes when the image changes."""
    source: CoverSource
    """``custom``: chosen by the user; ``found``: the book's own."""


@dataclass(frozen=True)
class BookInfo:
    cover: CoverImage | None
    """The book's own cover (cached), whatever the user chose."""
    linear: list[str] | None
    """The EPUB's linear spine documents (``None``: not an EPUB, every document counts)."""


def image_version(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _source_key(source: Path) -> str:
    stat = source.stat()
    return f"{stat.st_size}-{stat.st_mtime_ns}"


def _read_cached(paths: ProjectPaths, key: str) -> BookInfo | None:
    try:
        raw: Any = json.loads((paths.cache_dir / INDEX_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    index = cast("dict[str, Any]", raw)
    if index.get("version") != CACHE_VERSION or index.get("source") != key:
        return None
    linear: Any = index.get("linear")
    if not isinstance(linear, list) or not all(isinstance(p, str) for p in linear):  # pyright: ignore[reportUnknownVariableType]
        return None
    cover: Any = index.get("cover")
    if cover is None:
        return BookInfo(cover=None, linear=cast("list[str]", linear))
    if not isinstance(cover, dict):
        return None
    entry = cast("dict[str, Any]", cover)
    name, version = entry.get("file"), entry.get("hash")
    if not isinstance(name, str) or not isinstance(version, str):
        return None
    suffix = Path(name).suffix
    path = paths.cache_dir / name
    if name != f"{BOOK_COVER_STEM}{suffix}" or suffix not in _MEDIA_TYPES or not path.is_file():
        return None
    return BookInfo(
        cover=CoverImage(path, _MEDIA_TYPES[suffix], version, "found"),
        linear=cast("list[str]", linear),
    )


def _write_bytes(path: Path, data: bytes) -> None:
    tmp = path.parent / f".{path.name}.{secrets.token_hex(6)}.tmp"
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _store(paths: ProjectPaths, key: str, inspection: EpubInspection) -> BookInfo:
    cache = paths.cache_dir
    cover: CoverImage | None = None
    entry: dict[str, str] | None = None
    try:
        cache.mkdir(exist_ok=True)
        for suffix in _MEDIA_TYPES:
            (cache / f"{BOOK_COVER_STEM}{suffix}").unlink(missing_ok=True)
        if inspection.cover is not None:
            prepared = inspection.cover
            path = cache / f"{BOOK_COVER_STEM}{EXTENSIONS[prepared.media_type]}"
            _write_bytes(path, prepared.data)
            version = image_version(prepared.data)
            cover = CoverImage(path, prepared.media_type, version, "found")
            entry = {"file": path.name, "hash": version}
        index = {
            "version": CACHE_VERSION,
            "source": key,
            "cover": entry,
            "linear": inspection.linear,
        }
        atomic_write_text(cache / INDEX_FILENAME, json.dumps(index, indent=2) + "\n")
    except OSError as exc:
        logger.warning("could not cache the cover of %s: %s", paths.slug, exc)
        return BookInfo(cover=None, linear=inspection.linear)
    return BookInfo(cover=cover, linear=inspection.linear)


def book_info(paths: ProjectPaths) -> BookInfo:
    """The book's own cover and linear spine, from the cache when the source is unchanged."""
    try:
        source = paths.source
    except FileNotFoundError:
        return BookInfo(cover=None, linear=None)
    if source.suffix.lower() != ".epub":
        return BookInfo(cover=None, linear=None)
    key = _source_key(source)
    cached = _read_cached(paths, key)
    if cached is not None:
        return cached
    try:
        inspection = inspect_epub(source)
    except Exception as exc:  # a book that was imported should open; never fail the library
        logger.warning("could not look for the cover of %s (%s)", paths.slug, type(exc).__name__)
        return BookInfo(cover=None, linear=None)
    return _store(paths, key, inspection)


def project_cover(paths: ProjectPaths, book: BookInfo | None = None) -> CoverImage | None:
    """The cover to show: the one the user chose, else the book's own (from ``book`` when
    given), else ``None``."""
    chosen = paths.cover
    if chosen is not None:
        try:
            data = chosen.read_bytes()
        except FileNotFoundError:  # removed meanwhile
            pass
        else:
            return CoverImage(chosen, _MEDIA_TYPES[chosen.suffix], image_version(data), "custom")
    return (book if book is not None else book_info(paths)).cover


def count_chapters(documents: Sequence[DocumentInfo], linear: Sequence[str] | None) -> int:
    """Documents with text to translate, in the linear spine for an EPUB (the table of
    contents files and non-linear documents such as footnotes do not count)."""
    allowed = None if linear is None else set(linear)
    return sum(
        1 for doc in documents if doc.blocks > 0 and (allowed is None or doc.href in allowed)
    )
