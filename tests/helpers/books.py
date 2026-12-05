"""Build EPUB test fixtures from the unpacked trees in ``tests/fixtures/books/``.

The trees are readable sources; :func:`build_epub` zips them following the EPUB packaging
rules (``mimetype`` first and stored, everything else deflated). ``overrides`` replaces, adds or
(with ``None``) removes entries, which lets tests derive quirky variants from a clean tree.
"""

from __future__ import annotations

import zipfile
from collections.abc import Mapping
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
BOOKS = FIXTURES / "books"
TEXTS = FIXTURES / "text"
EPUB_TREES = ("minimal-epub3", "minimal-epub2-ncx", "inline-heavy", "public-domain-short")

Override = bytes | str | None


def tree_files(tree: Path) -> dict[str, bytes]:
    """All files of an unpacked tree, keyed by their archive path."""
    return {
        path.relative_to(tree).as_posix(): path.read_bytes()
        for path in sorted(tree.rglob("*"))
        if path.is_file()
    }


def build_epub(
    tree: str | Path,
    out: Path,
    overrides: Mapping[str, Override] | None = None,
) -> Path:
    """Zip the fixture tree ``tree`` (a name under ``BOOKS`` or a path) into ``out``."""
    source = BOOKS / tree if isinstance(tree, str) else tree
    files = tree_files(source)
    for name, content in (overrides or {}).items():
        if content is None:
            files.pop(name, None)
        else:
            files[name] = content.encode("utf-8") if isinstance(content, str) else content
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as archive:
        if "mimetype" in files:
            archive.writestr(
                zipfile.ZipInfo("mimetype", (2026, 1, 1, 0, 0, 0)),
                files.pop("mimetype"),
                compress_type=zipfile.ZIP_STORED,
            )
        for name, data in files.items():
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    return out


def fables_with_cover(cover: bytes, name: str = "cover.png") -> dict[str, Override]:
    """Overrides that give ``public-domain-short`` a raster cover image (instead of SVG)."""
    opf = (BOOKS / "public-domain-short" / "OEBPS" / "content.opf").read_text(encoding="utf-8")
    media = "image/png" if name.endswith(".png") else "image/jpeg"
    opf = opf.replace(
        'href="cover.svg" media-type="image/svg+xml"', f'href="{name}" media-type="{media}"'
    )
    return {"OEBPS/content.opf": opf, f"OEBPS/{name}": cover, "OEBPS/cover.svg": None}


def read_entry(epub: Path, name: str) -> bytes:
    with zipfile.ZipFile(epub) as archive:
        return archive.read(name)
