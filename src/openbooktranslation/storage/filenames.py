"""File names: exported books (``"<title> - <authors>.<ext>"``) and uploaded files.

An export is named after the book's title and authors in the target language (E16), the same
name on disk and in the download. :func:`export_stem` turns any title and authors into a name
every common file system accepts:

- the text is NFC-normalized, runs of whitespace become one space, and control, format
  (bidi overrides, zero-width spaces...), surrogate, private-use and unassigned characters are
  dropped, except the zero-width joiners some scripts need (U+200C, U+200D);
- characters that Windows, macOS or Linux refuse in a name are replaced: ``:`` → ``" -"``
  (``"Title: Sub"`` → ``"Title - Sub"``), ``/ \\ |`` → ``-``, ``? * < >`` are dropped and
  ``"`` → ``'``;
- leading dots, spaces and hyphens and trailing dots and spaces are stripped (a leading dot
  hides a file; Windows drops trailing dots and spaces);
- one to three authors are joined with ``", "``; more become ``"<first> et al."``;
- the name fits ``max_chars`` characters and ``max_bytes`` UTF-8 bytes: the author list is
  shortened first (down to the first author), then the title is cut at a word boundary;
- a name Windows reserves for a device (``CON``, ``NUL``, ``COM1``...) gets a ``_`` prefix.

The result is idempotent: cleaning a stem again returns it unchanged.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from pathlib import PurePosixPath

from openbooktranslation.storage.paths import is_windows_reserved

MAX_STEM_CHARS = 150
MAX_STEM_BYTES = 184
"""Leaves room for the longest extension (``.bilingual.epub``) and the writer's temporary
suffix within the 255-byte name limit of common file systems."""
FALLBACK_STEM = "book"
MAX_NAME_BYTES = 255
MAX_LISTED_AUTHORS = 3

_JOINERS = frozenset({"‌", "‍"})
"""Zero-width non-joiner and joiner: needed to spell words in Persian, Indic scripts..."""
_DROPPED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn"})
_UNSAFE_CATEGORIES = frozenset({"Cc", "Cf"})
_REPLACEMENTS = {":": " -", "/": "-", "\\": "-", "|": "-", '"': "'"}
_REMOVED = frozenset("?*<>")
_LEADING = " .-"
_TRAILING = " ."
_TRAILING_CUT = " .-,"
_SEPARATOR = " - "
_ET_AL = " et al."

_UNSAFE_UPLOAD = re.compile(r"[^\w.\- ]+")
MAX_UPLOAD_STEM = 120


def _is_mark(char: str) -> bool:
    return unicodedata.category(char).startswith("M")


def _strip_edges(text: str) -> str:
    """Strip leading ``. -`` (and combining marks left without a base) and trailing ``. ``."""
    while True:
        stripped = text.lstrip(_LEADING).rstrip(_TRAILING)
        while stripped and _is_mark(stripped[0]):
            stripped = stripped[1:]
        if stripped == text:
            return text
        text = stripped


def clean_part(text: str) -> str:
    """One title or author name, cleaned by the rules in the module docstring (no length
    limit)."""
    chars: list[str] = []
    for char in unicodedata.normalize("NFC", text):
        if char.isspace():
            chars.append(" ")
        elif char in _REPLACEMENTS:
            chars.append(_REPLACEMENTS[char])
        elif char in _REMOVED or (
            unicodedata.category(char) in _DROPPED_CATEGORIES and char not in _JOINERS
        ):
            continue
        else:
            chars.append(char)
    # Dropping a character can bring a base letter and its combining mark together again.
    collapsed = " ".join(unicodedata.normalize("NFC", "".join(chars)).split())
    return _strip_edges(collapsed)


def clean_authors(authors: Iterable[str]) -> list[str]:
    """The cleaned, non-empty author names, without case-insensitive duplicates, in order."""
    result: list[str] = []
    seen: set[str] = set()
    for author in authors:
        name = clean_part(author)
        key = name.casefold()
        if name and key not in seen:
            seen.add(key)
            result.append(name)
    return result


def _author_options(authors: list[str]) -> list[str]:
    """The author part, from the fullest to the shortest."""
    if not authors:
        return [""]
    first = authors[0]
    if len(authors) > MAX_LISTED_AUTHORS:
        return [first + _ET_AL, first]
    options = [", ".join(authors)]
    if len(authors) > 1:
        options.append(first + _ET_AL)
    options.append(first)
    return options


def _fits(text: str, max_chars: int, max_bytes: int) -> bool:
    return len(text) <= max_chars and len(text.encode("utf-8")) <= max_bytes


def _truncate(text: str, max_chars: int, max_bytes: int) -> str:
    """The longest prefix of ``text`` within the limits, cut at a word boundary when one is
    reasonably close, never inside a character and its combining marks or a joined sequence,
    and without trailing spaces, dots, hyphens or commas."""
    if _fits(text, max_chars, max_bytes):
        return text
    cut = 0
    used = 0
    for char in text[: max(0, max_chars)]:
        size = len(char.encode("utf-8"))
        if used + size > max_bytes:
            break
        used += size
        cut += 1
    # Do not split a letter from its combining marks, or a sequence held by a joiner.
    while 0 < cut < len(text) and (
        _is_mark(text[cut]) or text[cut] in _JOINERS or text[cut - 1] in _JOINERS
    ):
        cut -= 1
    head = text[:cut]
    if cut < len(text) and text[cut] != " " and " " in head[len(head) // 2 :]:
        head = head[: head.rindex(" ")]
    return head.rstrip(_TRAILING_CUT)


def _compose(title: str, authors: list[str], max_chars: int, max_bytes: int) -> str:
    options = _author_options(authors)
    for option in options:
        candidate = f"{title}{_SEPARATOR}{option}" if option else title
        if _fits(candidate, max_chars, max_bytes):
            return candidate
    shortest = options[-1]
    if not shortest:
        return _truncate(title, max_chars, max_bytes)
    tail = f"{_SEPARATOR}{shortest}"
    head = _truncate(title, max_chars - len(tail), max_bytes - len(tail.encode("utf-8")))
    if head:
        return head + tail
    return _truncate(f"{title}{tail}", max_chars, max_bytes)


def export_stem(
    title: str,
    authors: Iterable[str],
    *,
    max_chars: int = MAX_STEM_CHARS,
    max_bytes: int = MAX_STEM_BYTES,
    fallback: str = FALLBACK_STEM,
) -> str:
    """``"<title> - <authors>"``, safe as a file name on every common system (see the module
    docstring). ``fallback`` names a book without a usable title."""
    clean_title = clean_part(title)
    if not clean_title:
        return fallback
    stem = _strip_edges(_compose(clean_title, clean_authors(authors), max_chars, max_bytes))
    if not stem:
        return fallback
    if is_windows_reserved(stem):
        return "_" + _truncate(stem, max_chars - 1, max_bytes - 1)
    return stem


def export_filename(
    title: str,
    authors: Iterable[str],
    extension: str,
    *,
    max_chars: int = MAX_STEM_CHARS,
    max_bytes: int = MAX_STEM_BYTES,
    fallback: str = FALLBACK_STEM,
) -> str:
    """:func:`export_stem` plus ``.<extension>`` (e.g. ``"epub"`` or ``"bilingual.epub"``)."""
    stem = export_stem(title, authors, max_chars=max_chars, max_bytes=max_bytes, fallback=fallback)
    return f"{stem}.{extension}"


def is_safe_export_name(name: str) -> bool:
    """Whether ``name`` can be listed and served as an export: a plain file name (no path
    separators, no NUL), 1 to 255 UTF-8 bytes, no control or invisible format characters
    (except the zero-width joiners), not hidden (no leading dot), no leading space, no
    trailing space or dot before the extension, and not a Windows device name."""
    try:
        size = len(name.encode("utf-8"))
    except UnicodeEncodeError:  # lone surrogates (undecodable bytes in a listed name)
        return False
    if not 1 <= size <= MAX_NAME_BYTES or any(char in name for char in "/\\\x00"):
        return False
    if any(
        unicodedata.category(char) in _UNSAFE_CATEGORIES and char not in _JOINERS for char in name
    ):
        return False
    if name.startswith((".", " ")) or name.endswith((".", " ")):
        return False
    suffix = PurePosixPath(name).suffix
    stem = name[: len(name) - len(suffix)]
    return not stem.endswith((".", " ")) and not is_windows_reserved(name)


def safe_upload_name(name: str, suffix: str) -> str:
    """An upload's base name, without directories or odd characters (it is stored as the
    project's ``original_filename``)."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    stem = _UNSAFE_UPLOAD.sub("_", base[: -len(suffix)] if suffix else base).strip(" .")
    stem = stem[:MAX_UPLOAD_STEM] or FALLBACK_STEM
    if is_windows_reserved(stem):  # "con.epub" would open the console device on Windows
        stem = f"_{stem}"
    return f"{stem}{suffix}"


__all__ = [
    "FALLBACK_STEM",
    "MAX_STEM_BYTES",
    "MAX_STEM_CHARS",
    "clean_authors",
    "clean_part",
    "export_filename",
    "export_stem",
    "is_safe_export_name",
    "safe_upload_name",
]
