"""EPUB → one Typst document (E16-7): preamble, cover, title page, contents, body.

:func:`epub_to_typst` reads a (translated) EPUB and writes the Typst source of the PDF plus
the images it shows. Images are checked with Pillow and copied under neutral names
(``img-0001.png``): paths from the book never reach Typst. SVG images are kept as SVG
(Typst draws them), without their links to other files: Typst would read those relative to
the compilation root, and fails the whole PDF on a link it cannot follow.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Literal

from lxml import etree
from PIL import Image, UnidentifiedImageError

from openbooktranslation.formats.epub.cover import MAX_PIXELS
from openbooktranslation.formats.epub.ereader import CoverStatus, inspect_epub
from openbooktranslation.formats.epub.reader import (
    EpubPackage,
    open_archive,
    open_package,
    resolve_href,
)
from openbooktranslation.formats.errors import UnsafeBookError
from openbooktranslation.formats.pdf_export.typst_markup import (
    Converter,
    ImageRef,
    TextArea,
    text_args,
    typst_string,
)
from openbooktranslation.xmlutil import Element, local_name, parse_document, parse_xml

logger = logging.getLogger(__name__)

PageSize = Literal["a5", "a4", "us-letter", "6x9in"]

MAX_IMAGE_SIDE = 3000
MAX_SVG_BYTES = 10_000_000
"""Larger SVG images are left out (bytes)."""
"""Longer images are scaled down (pixels): a PDF page does not need more."""
JPEG_QUALITY = 90
FONTS = ("Libertinus Serif", "New Computer Modern")
"""Serif fonts embedded in Typst; other scripts fall back to the system's fonts."""
MM_TO_PT = 72 / 25.4
_SVG_UNITS = {"": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "in": 96.0, "cm": 96 / 2.54}
_SVG_UNITS["mm"] = _SVG_UNITS["cm"] / 10
_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_EMBEDDED_BITMAP = re.compile(r"data:image/(png|jpeg|jpg|gif|webp)[;,]", re.IGNORECASE)


@dataclass(frozen=True)
class PdfOptions:
    """How the PDF looks."""

    page_size: PageSize = "a5"
    toc: bool = True
    """Add a table of contents (when the book has at least two headings)."""
    system_fonts: bool = True
    """Let Typst use the system's fonts (scripts the embedded fonts lack: CJK, Arabic…)."""


@dataclass
class PdfReport:
    """What the PDF export did."""

    cover: CoverStatus = "none"
    warnings: list[str] = field(default_factory=list[str])


class PdfRenderError(Exception):
    """Typst could not render the PDF."""


@dataclass(frozen=True)
class _Paper:
    size: str
    """Typst arguments of ``page`` for the paper."""
    width: float
    height: float
    margins: tuple[float, float, float, float]
    """Inside, outside, top and bottom, in millimetres."""

    @property
    def area(self) -> TextArea:
        inside, outside, top, bottom = self.margins
        return TextArea(
            (self.width - inside - outside) * MM_TO_PT, (self.height - top - bottom) * MM_TO_PT
        )


PAPERS: dict[PageSize, _Paper] = {
    "a5": _Paper('paper: "a5"', 148, 210, (20, 15, 18, 22)),
    "a4": _Paper('paper: "a4"', 210, 297, (30, 25, 25, 30)),
    "us-letter": _Paper('paper: "us-letter"', 215.9, 279.4, (30, 25, 25, 30)),
    "6x9in": _Paper("width: 6in, height: 9in", 152.4, 228.6, (20, 16, 18, 22)),
}


def preamble(*, language: str, title: str, authors: Sequence[str], options: PdfOptions) -> str:
    """Document metadata, page and text settings, and heading styles."""
    paper = PAPERS[options.page_size]
    inside, outside, top, bottom = paper.margins
    author_list = "".join(f"{typst_string(author)}, " for author in authors)
    fonts = ", ".join(typst_string(font) for font in FONTS)
    return "\n".join(
        [
            f"#set document(title: {typst_string(title)}, author: ({author_list}))",
            f"#set page({paper.size}, margin: (inside: {inside}mm, outside: {outside}mm, "
            f"top: {top}mm, bottom: {bottom}mm), numbering: none)",
            f"#set text({text_args(language)}, font: ({fonts}), fallback: true, size: 10.5pt, "
            "hyphenate: auto)",
            "#set par(justify: true, first-line-indent: 1.2em, leading: 0.65em, spacing: 0.65em)",
            "#set heading(numbering: none)",
            "#set figure(numbering: none)",
            "#show heading: set block(above: 1.6em, below: 1em)",
            "#show heading.where(level: 1): it => {",
            "  pagebreak(weak: true)",
            "  v(10%)",
            "  align(center, text(size: 1.3em, it))",
            "  v(1.5em)",
            "}",
            "#show heading.where(level: 2): it => align(center, it)",
            "#show figure: set block(above: 1.2em, below: 1.2em)",
        ]
    )


def title_page(title: str, authors: Sequence[str]) -> str:
    lines = [f'#text(size: 2em, weight: "bold")[#{typst_string(title)}]'] if title else []
    if authors:
        lines.append(f"#v(2em)\n#text(size: 1.2em)[#{typst_string(', '.join(authors))}]")
    body = "\n\n".join(lines)
    return f"#page(numbering: none)[#align(center + horizon)[{body}]]"


def cover_page(image: ImageRef) -> str:
    call = f'image({typst_string(image.path)}, width: 100%, height: 100%, fit: "contain")'
    return f"#page(margin: 0pt, numbering: none)[#align(center + horizon, {call})]"


class _ImageError(ValueError):
    pass


def _svg_length(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip().lower()
    number = value.rstrip("abcdefghijklmnopqrstuvwxyz%")
    unit = value[len(number) :]
    if unit not in _SVG_UNITS:
        return None
    try:
        length = float(number) * _SVG_UNITS[unit]
    except ValueError:
        return None
    return length if length > 0 else None


def _svg_size(root: Element) -> tuple[int | None, int | None]:
    width, height = _svg_length(root.get("width")), _svg_length(root.get("height"))
    if width is None or height is None:
        box = (root.get("viewBox") or "").replace(",", " ").split()
        try:
            width, height = float(box[2]), float(box[3])
        except (IndexError, ValueError):
            return None, None
    if width <= 0 or height <= 0:
        return None, None
    return round(width), round(height)


def confine_svg(root: Element) -> int:
    """Remove the links of an SVG to other files; returns how many were removed.

    A ``href`` (or ``xlink:href``) may point into the SVG itself (``#id``) or embed a bitmap
    (``data:image/png;…``); any other value (a file, a URL, an embedded SVG, which Typst
    does not draw) is removed.
    """
    removed = 0
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        for name in ("href", _XLINK_HREF):
            value = (node.get(name) or "").strip()
            if name not in node.attrib or value.startswith("#") or _EMBEDDED_BITMAP.match(value):
                continue
            del node.attrib[name]
            removed += 1
    return removed


def _prepare_svg(data: bytes, notes: list[str]) -> tuple[bytes, str, int | None, int | None]:
    if len(data) > MAX_SVG_BYTES:
        raise _ImageError(f"the SVG image is too large ({len(data)} bytes)")
    try:
        root = parse_xml(data)
    except etree.XMLSyntaxError as exc:
        raise _ImageError(f"not a valid SVG image ({exc})") from exc
    if local_name(root) != "svg":
        raise _ImageError("not an image")
    tree = root.getroottree()
    dtd = tree.docinfo.internalDTD
    if dtd is not None and any(entity.system_url for entity in dtd.iterentities()):
        raise _ImageError("the SVG image includes other files (external entities)")
    removed = confine_svg(root)
    if removed:
        notes.append(f"{removed} link(s) to other files were removed from the SVG image")
        data = etree.tostring(tree, xml_declaration=True, encoding="utf-8")
    width, height = _svg_size(root)
    return data, ".svg", width, height


def prepare_image(
    data: bytes, notes: list[str] | None = None
) -> tuple[bytes, str, int | None, int | None]:
    """Check an image and make it one Typst reads well.

    Returns the bytes, their extension and the natural size in pixels. PNG, JPEG, GIF and
    SVG are kept as they are (an SVG loses its links to other files, see
    :func:`confine_svg`); other formats (WebP, TIFF, BMP…) become PNG; images with a side
    over :data:`MAX_IMAGE_SIDE` are scaled down. What was changed is appended to ``notes``.
    Raises :class:`ValueError` for data that is not a usable image.
    """
    head = data[:2048].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith(b"<"):
        return _prepare_svg(data, notes if notes is not None else [])
    try:
        image = Image.open(io.BytesIO(data))
        if image.width * image.height > MAX_PIXELS:
            raise _ImageError(f"the image is too large ({image.width}x{image.height} pixels)")
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise _ImageError(f"not a readable image ({exc})") from exc
    kept = {"PNG": ".png", "JPEG": ".jpg", "GIF": ".gif"}
    fmt = image.format or ""
    if fmt in kept and max(image.size) <= MAX_IMAGE_SIDE:
        return data, kept[fmt], image.width, image.height
    if max(image.size) > MAX_IMAGE_SIDE:
        image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    out = io.BytesIO()
    if fmt == "JPEG" and image.mode in ("RGB", "L", "CMYK"):
        image.convert("RGB" if image.mode == "CMYK" else image.mode).save(
            out, "JPEG", quality=JPEG_QUALITY
        )
        return out.getvalue(), ".jpg", image.width, image.height
    alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
    image.convert("RGBA" if alpha else "RGB").save(out, "PNG")
    return out.getvalue(), ".png", image.width, image.height


class ImageStore:
    """Images of the book, checked and copied to ``assets_dir`` under neutral names.

    Typst reads them as ``<assets_dir name>/img-0001.<ext>``, relative to the directory that
    holds ``assets_dir`` (the compilation root).
    """

    def __init__(self, archive: zipfile.ZipFile, assets_dir: Path, names: set[str]) -> None:
        self.archive = archive
        self.assets_dir = assets_dir
        self.names = names
        self.warnings: list[str] = []
        self._cache: dict[str, ImageRef | None] = {}
        self._count = 0

    def add(self, data: bytes, label: str) -> ImageRef | None:
        """Store ``data``; ``None`` (with a warning naming ``label``) if it is not an image."""
        notes: list[str] = []
        try:
            stored, extension, width, height = prepare_image(data, notes)
        except ValueError as exc:
            self.warnings.append(f"{label} was left out: {exc}")
            return None
        self.warnings.extend(f"{label}: {note}" for note in notes)
        self._count += 1
        name = f"img-{self._count:04d}{extension}"
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        (self.assets_dir / name).write_bytes(stored)
        return ImageRef(f"{self.assets_dir.name}/{name}", width, height)

    def resolve(self, document: str, src: str) -> ImageRef | None:
        """The image ``src`` of the document at archive path ``document``."""
        if src.lower().startswith("data:"):
            self.warnings.append(f"{document}: an embedded (data:) image was left out")
            return None
        try:
            path = resolve_href(document, src)
        except UnsafeBookError:
            self.warnings.append(f"{document}: the image {src!r} is not in the book; left out")
            return None
        if path not in self._cache and path not in self.names:
            self.warnings.append(f"{document}: the image {path} is missing; left out")
            self._cache[path] = None
        return self.load(path)

    def load(self, path: str) -> ImageRef | None:
        """The image at archive path ``path`` (which must exist), stored once."""
        if path not in self._cache:
            self._cache[path] = self.add(self.archive.read(path), f"the image {path}")
        return self._cache[path]


def _svg_cover(package: EpubPackage, path: str | None) -> str | None:
    """``path`` if it is an SVG image of the book (by its manifest media type or name)."""
    if path is None or path not in package.names:
        return None
    media_types = {item.media_type for item in package.manifest.values() if item.path == path}
    svg = "image/svg+xml" in media_types or path.lower().endswith(".svg")
    return path if svg else None


def _body(root: Element) -> Element | None:
    return next((node for node in root.iter() if local_name(node) == "body"), None)


def epub_to_typst(
    epub: Path,
    assets_dir: Path,
    *,
    language: str,
    title: str,
    authors: Sequence[str],
    cover: bytes | None,
    options: PdfOptions,
) -> tuple[str, PdfReport]:
    """The Typst source of the PDF of ``epub``; its images are written to ``assets_dir``.

    ``language`` is the language of the text; ``title`` and ``authors`` go on the title page
    and into the PDF's metadata. ``cover`` is a cover chosen by the user; without it (or if it
    is not an image) the book's own cover is used. The book's own cover page is left out
    when the PDF has a cover page.
    """
    report = PdfReport()
    inspection = inspect_epub(epub)
    area = PAPERS[options.page_size].area
    with open_archive(epub) as archive:
        package = open_package(archive)
        store = ImageStore(archive, assets_dir, package.names)
        cover_image: ImageRef | None = None
        if cover is not None:
            cover_image = store.add(cover, "the chosen cover")
            report.cover = "custom" if cover_image is not None else "none"
        if cover_image is None and inspection.cover is not None:
            cover_image = store.add(inspection.cover.data, "the book's cover")
            report.cover = "found" if cover_image is not None else "none"
        elif cover_image is None and (svg := _svg_cover(package, inspection.cover_image)):
            # e-readers cannot show an SVG cover (``inspection.cover`` is None); Typst can
            cover_image = store.load(svg)
            report.cover = "found" if cover_image is not None else "none"
        skipped = {package.nav_path, package.ncx_path}
        if cover_image is not None:
            skipped.add(inspection.cover_page)
        linear = [path for path in inspection.linear if path in package.spine]
        order = [*linear, *(path for path in package.spine if path not in linear)]

        bodies: list[str] = []
        headings = 0
        warnings: list[str] = []
        for path in order:
            if path in skipped:
                continue
            body = _body(parse_document(archive.read(path), name=path).root)
            if body is None:
                continue
            converter = Converter(
                language=language,
                images=partial(store.resolve, path),
                area=area,
                name=path,
            )
            markup = converter.convert(body)
            warnings.extend(converter.warnings)
            headings += converter.headings
            if markup:
                bodies.append(markup)
        report.warnings = [*store.warnings, *warnings]

    parts = [preamble(language=language, title=title, authors=authors, options=options)]
    if cover_image is not None:
        parts.append(cover_page(cover_image))
    parts.append(title_page(title, authors))
    if options.toc and headings >= 2:
        parts.append("#outline(depth: 2)")
    parts.append('#set page(numbering: "1")\n#counter(page).update(1)')
    parts.append("\n\n#pagebreak(weak: true)\n\n".join(bodies))
    return "\n\n".join(parts) + "\n", report
