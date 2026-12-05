"""The data-directory layout and project slugs (architecture §6).

::

    <data_dir>/projects/<slug>/
      source.<ext>          # the imported file, never modified
      project.sqlite
      pipeline.yaml
      glossary.yaml
      output/
      cache/                # derived files, rebuilt when missing (the book's cover, E12)
      .lock                 # held while a job runs (storage/lock.py)

A slug is ASCII, lowercase and hyphenated (``[a-z0-9]+(-[a-z0-9]+)*``, at most
:data:`SLUG_MAX_LENGTH` characters). :class:`ProjectPaths` refuses anything else, so a slug can
never point outside ``<data_dir>/projects/``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

PROJECTS_DIRNAME = "projects"
DB_FILENAME = "project.sqlite"
PIPELINE_FILENAME = "pipeline.yaml"
GLOSSARY_FILENAME = "glossary.yaml"
OUTPUT_DIRNAME = "output"
CACHE_DIRNAME = "cache"
LOCK_FILENAME = ".lock"
SOURCE_STEM = "source"
COVER_STEM = "cover"
COVER_SUFFIXES = (".jpg", ".png")
"""Suffixes of the user's cover image (it is stored normalized, as JPEG or PNG)."""

SLUG_MAX_LENGTH = 64
FALLBACK_SLUG = "book"

_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SUFFIX_RE = re.compile(r"\.[a-z0-9]{1,10}")
_SEPARATORS_RE = re.compile(r"[^a-z0-9]+")
# Apostrophes (ASCII, right single quote, modifier letter, grave, acute) join words:
# "Alice's" → "alices".
_DROPPED = str.maketrans("", "", "'\u2019\u02bc`\u00b4")
# Letters that Unicode decomposition does not reduce to ASCII.
_TRANSLITERATE = str.maketrans(
    {
        "ß": "ss",
        "æ": "ae",
        "œ": "oe",
        "ø": "o",
        "đ": "d",
        "ð": "d",
        "ł": "l",
        "þ": "th",
        "\u0131": "i",  # dotless i
    }
)
# Device names that Windows does not allow as file or folder names.
_WINDOWS_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


def is_windows_reserved(name: str) -> bool:
    """Whether Windows refuses ``name`` as a file name: ``CON``, ``nul.txt``, ``LPT1.tar.gz``..."""
    return name.split(".", 1)[0].rstrip(" ").lower() in _WINDOWS_RESERVED


class InvalidSlugError(ValueError):
    """A string that is not a valid project slug."""


def is_valid_slug(slug: str) -> bool:
    return (
        len(slug) <= SLUG_MAX_LENGTH
        and _SLUG_RE.fullmatch(slug) is not None
        and slug not in _WINDOWS_RESERVED
    )


def validate_slug(slug: str) -> str:
    """Return ``slug`` unchanged, or raise :class:`InvalidSlugError`."""
    if not is_valid_slug(slug):
        raise InvalidSlugError(f"invalid project slug: {slug!r}")
    return slug


def _truncate(slug: str, length: int) -> str:
    if len(slug) <= length:
        return slug
    cut = slug[:length]
    # Prefer cutting at a word boundary when one is reasonably close.
    if slug[length] != "-" and "-" in cut[length // 2 :]:
        cut = cut[: cut.rindex("-")]
    return cut.strip("-")


def slugify(title: str) -> str:
    """Turn a book title into a slug: ASCII, lowercase, hyphenated, never empty."""
    text = title.lower().translate(_DROPPED).translate(_TRANSLITERATE)
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = _truncate(_SEPARATORS_RE.sub("-", ascii_text.lower()).strip("-"), SLUG_MAX_LENGTH)
    if not slug:
        return FALLBACK_SLUG
    if slug in _WINDOWS_RESERVED:
        return f"{slug}-{FALLBACK_SLUG}"
    return slug


def slug_candidates(title: str) -> Iterator[str]:
    """``slugify(title)``, then the same slug with ``-2``, ``-3``, ... appended."""
    base = slugify(title)
    yield base
    n = 2
    while True:
        suffix = f"-{n}"
        yield _truncate(base, SLUG_MAX_LENGTH - len(suffix)) + suffix
        n += 1


def projects_dir(data_dir: Path) -> Path:
    """The folder that holds every project: ``<data_dir>/projects``."""
    return data_dir / PROJECTS_DIRNAME


def unique_slug(title: str, root: Path) -> str:
    """The first slug candidate for ``title`` that has no folder in ``root`` yet."""
    return next(slug for slug in slug_candidates(title) if not (root / slug).exists())


@dataclass(frozen=True)
class ProjectPaths:
    """Where the files of project ``slug`` live under ``data_dir``."""

    data_dir: Path
    slug: str

    def __post_init__(self) -> None:
        validate_slug(self.slug)

    @property
    def root(self) -> Path:
        return projects_dir(self.data_dir) / self.slug

    @property
    def db(self) -> Path:
        return self.root / DB_FILENAME

    @property
    def pipeline(self) -> Path:
        return self.root / PIPELINE_FILENAME

    @property
    def glossary(self) -> Path:
        return self.root / GLOSSARY_FILENAME

    @property
    def output_dir(self) -> Path:
        return self.root / OUTPUT_DIRNAME

    @property
    def cache_dir(self) -> Path:
        """Derived files that can be rebuilt at any time (e.g. the book's own cover)."""
        return self.root / CACHE_DIRNAME

    @property
    def lock(self) -> Path:
        """The lock file held while a job runs (see :mod:`openbooktranslation.storage.lock`)."""
        return self.root / LOCK_FILENAME

    @property
    def source(self) -> Path:
        """The imported source file (``source.epub``, ``source.md``, ...).

        Raises :class:`FileNotFoundError` if the project has no source file.
        """
        for path in sorted(self.root.glob(f"{SOURCE_STEM}.*")):
            if path.is_file():
                return path
        raise FileNotFoundError(f"no source file in {self.root}")

    @property
    def cover(self) -> Path | None:
        """The cover image chosen by the user for exports (``cover.jpg`` or ``cover.png``)."""
        for suffix in COVER_SUFFIXES:
            path = self.root / f"{COVER_STEM}{suffix}"
            if path.is_file():
                return path
        return None

    def cover_for(self, suffix: str) -> Path:
        """Where a cover image with this suffix (``.jpg`` or ``.png``) is stored."""
        if suffix not in COVER_SUFFIXES:
            raise ValueError(f"invalid cover suffix: {suffix!r}")
        return self.root / f"{COVER_STEM}{suffix}"

    def source_for(self, suffix: str) -> Path:
        """The source file path for a format's file suffix, e.g. ``".epub"``."""
        if _SUFFIX_RE.fullmatch(suffix) is None:
            raise ValueError(f"invalid source file suffix: {suffix!r}")
        return self.root / f"{SOURCE_STEM}{suffix}"
