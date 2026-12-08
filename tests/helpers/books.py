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


#: The chapters of ``public-domain-short``: file, heading, and who its long paragraphs are about.
FABLES = (
    ("fable1.xhtml", "I. The Fox and the Grapes", "fox"),
    ("fable2.xhtml", "II. The Tortoise and the Hare", "tortoise"),
    ("fable3.xhtml", "III. The Boy Who Cried Wolf", "shepherd boy"),
)


def long_fables(paragraphs: int) -> dict[str, Override]:
    """Overrides that give each fable of ``public-domain-short`` ``paragraphs`` paragraphs.

    Their lengths vary (one to eight sentences), so the rows of the Review list differ in height:
    the e2e specs use it to check that the list lands on a chapter past hundreds of paragraphs.
    """
    sentence = "The {who} walked on past the fields and the river, and the road went on."
    overrides: dict[str, Override] = {}
    for href, heading, who in FABLES:
        body = "\n".join(
            f"    <p>{n + 1}. " + " ".join([sentence.format(who=who)] * (1 + n % 8)) + "</p>"
            for n in range(paragraphs)
        )
        title = heading.split(". ", 1)[1]
        overrides[f"OEBPS/{href}"] = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            "<!DOCTYPE html>\n"
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
            ' lang="en" xml:lang="en">\n'
            f"<head><title>{title}</title></head>\n"
            f'<body>\n  <section epub:type="chapter">\n    <h2>{heading}</h2>\n'
            f"{body}\n  </section>\n</body>\n</html>\n"
        )
    return overrides


def read_entry(epub: Path, name: str) -> bytes:
    with zipfile.ZipFile(epub) as archive:
        return archive.read(name)
