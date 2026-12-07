"""The built-in PDF reader: pypdfium2 (Apache-2.0 / BSD-3-Clause), no models, no network.

It reads born-digital PDFs (books typeset with InDesign, LaTeX, Word, ...) from their text
layer. Scanned PDFs have no text layer and need OCR, which only the ``pdf`` extra (docling)
offers. See ADR 0016.

Per page, in content-stream order (the reading order of most typeset books, columns included):

1. **Characters** come from PDFium's text page, with their position and their font's size,
   weight, slant and pitch. PDFium marks the hyphens it finds at line ends; those words are
   joined again.
2. **Lines** are characters on one baseline; a jump back to the left or a large gap starts a
   new one.
3. **Figures** are regions of vector drawings and images, merged when they touch. A region
   becomes a figure when it holds a picture, when a ``Figure 1.2.`` caption sits right below or
   above it, or when the only text inside is much smaller than the body text (diagram labels).
   The region is rendered to a PNG and the text inside it leaves the text flow. Tables are not
   figures: their text stays translatable.
4. **Blocks** are lines that follow each other in one column with regular spacing and the
   same font size; a first-line indent, a larger gap, a bullet or a change of size starts a
   new block.
5. **Kinds:** lines that match the PDF's outline (bookmarks) on their page become headings
   with the outline's level; without an outline, text clearly larger than the body text (or a
   short bold line on its own) does. A bullet starts a list item, a monospaced block is code
   (``pre``, not translated), and runs set in bold or italic inside a paragraph become
   ``strong`` / ``em`` spans.

The entries then go through the clean-up and layout shared with the docling reader
(:mod:`~openbooktranslation.formats.pdf_entries`): running headers, page numbers, footnotes,
captions and chapters.

:func:`render_cover` renders the first page as the book's cover, whichever reader read the text.
"""

from __future__ import annotations

import ctypes
import importlib
import io
import logging
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from openbooktranslation.formats.epub.cover import JPEG_QUALITY, MAX_HEIGHT, MAX_WIDTH
from openbooktranslation.formats.errors import InvalidBookError, UnsupportedBookError
from openbooktranslation.formats.pdf_entries import (
    Entry,
    EntryKind,
    Ids,
    PdfContent,
    build_content,
    header_key,
    is_page_number,
)
from openbooktranslation.model import InlineSpan
from openbooktranslation.placeholders import escape, placeholder
from openbooktranslation.xmlutil import normalize_ws

logger = logging.getLogger(__name__)

Progress = Callable[[int, int], None]
"""``progress(done_pages, total_pages)``."""

PAGE_BATCH = 8
"""Pages read between two progress reports."""

_OBJ_PATH = 2
_OBJ_IMAGE = 3
_OBJ_SHADING = 4
_OBJ_FORM = 5
_FONT_FIXED_PITCH = 1
_FONT_ITALIC = 64
_BOLD_WEIGHT = 600

_SOFT_HYPHEN = 0x02
"""What PDFium returns for a hyphen it recognised at the end of a line."""
_BULLET = re.compile(
    r"^[\u2022\u25e6\u25aa\u25ab\u2023\u2043\u25cf\u25cb"
    r"\u25a0\u25a1\u25ba\u25b8\u27a2\u2713\u2714\u2013\u2014-]\s+(?=\S)"
)
"""A bullet (or a dash) and a space at the start of a line."""
_FIGURE_CAPTION = re.compile(
    r"^(?:fig(?:ure)?|figura|abbildung|illustration|plate|diagram|chart)\.?\s*"
    r"[\dIVXivx]+(?:[.\-\u2013]\d+)*[.:]?(?:\s|$)",
    re.IGNORECASE,
)
"""``Figure 1.2.``, ``Fig. 3:``, ``Figure IV``... at the start of a line (``Figure 1.2 shows``
in a sentence matches too, which is harmless: it is only looked for right next to a drawing)."""
_MONO_FONT = re.compile(r"mono|courier|consol|menlo|inconsolata|typewriter|code", re.IGNORECASE)
_BOLD_FONT = re.compile(r"bold|black|heavy|semibold|demi", re.IGNORECASE)
_ITALIC_FONT = re.compile(r"italic|oblique|slanted", re.IGNORECASE)
_LIGATURES = str.maketrans(
    {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
)
_KEY_CHARS = re.compile(r"[\W_]+")
_ROMAN = re.compile(r"\b[ivxlcdm]{1,7}\b")
"""Front-matter page numbers (``xiv``) in running headers."""

_REGION_PAD = 6.0
"""Drawings closer than this (points) belong to one region."""
_MIN_REGION = (72.0, 36.0)
"""Smallest figure (width, height) in points."""
_MIN_PICTURE = 24.0
"""Smallest picture side, in points, that counts as a figure (smaller ones are decoration)."""
_BACKGROUND = 0.85
"""A region covering more of the page than this is a background, not a figure."""
_CAPTION_DISTANCE = 3.0
"""How far (in caption font sizes) a caption may sit from its figure."""
_LABEL_RATIO = 0.9
"""Text inside a drawing smaller than this fraction of the body size is a diagram label."""
_LABEL_REACH = 1.2
"""How far (in font sizes) from a figure such small text still counts as one of its labels."""
_SCRIPT_RATIO = 0.9
"""Raised or lowered text smaller than this fraction of its line is a superscript or a
subscript."""
_MAX_PATH_SEGMENTS = 2000
"""Longer paths keep PDFium's bounds: sampling them would cost more than it gains."""
_REPEATED_PICTURE_PAGES = 3
_MARGIN_ZONE = 0.1
"""Running headers and footers sit in the top or bottom tenth of the page."""
_RUNNING_HEADER_CHARS = 100
_RENDER_SCALE = 2.0
_MAX_RENDER_PIXELS = 16_000_000
_SENTENCE_END = (".", "!", "?", ":", ";", '"', "\u201d", "\u2019", ")", "]", "\u2026")
_HEADING_RATIO = 1.15
_SHORT_HEADING = 90
_MAX_HEADING_LINES = 4
_MAX_SIZE_LEVELS = 4
"""Heading levels told apart by font size (the smaller sizes share the last one)."""


def _pdfium() -> Any:
    return importlib.import_module("pypdfium2")


def _raw() -> Any:
    return importlib.import_module("pypdfium2.raw")


# ---------------------------------------------------------------- opening and metadata


def open_document(pdfium: Any, path: Path) -> Any:
    """Open ``path`` with ``pdfium`` (the ``pypdfium2`` module), mapping its errors."""
    try:
        return pdfium.PdfDocument(str(path))
    except Exception as exc:  # pdfium raises its own error types
        message = str(exc).lower()
        if "password" in message or "security" in message:
            raise UnsupportedBookError("encrypted", f"{path.name} is password-protected") from exc
        raise InvalidBookError(f"{path.name} is not a readable PDF: {exc}") from exc


def document_metadata(document: Any) -> tuple[int, str | None, list[str]]:
    """Page count, title and authors of an open document."""
    pages = len(document)
    meta: Any = document.get_metadata_dict()
    title = str(meta.get("Title") or "").strip() or None
    author = str(meta.get("Author") or "")
    authors = [a.strip() for a in re.split(r"[;,&]| and ", author) if a.strip()]
    return pages, title, authors


# ---------------------------------------------------------------- page geometry


@dataclass
class _Box:
    """A rectangle in PDF page coordinates (origin at the bottom left)."""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    def near(self, other: _Box, pad: float) -> bool:
        return not (
            other.x0 > self.x1 + pad
            or other.x1 < self.x0 - pad
            or other.y0 > self.y1 + pad
            or other.y1 < self.y0 - pad
        )

    def union(self, other: _Box) -> _Box:
        return _Box(
            min(self.x0, other.x0),
            min(self.y0, other.y0),
            max(self.x1, other.x1),
            max(self.y1, other.y1),
        )

    def contains_point(self, x: float, y: float) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1

    def overlaps_x(self, x0: float, x1: float) -> bool:
        return min(self.x1, x1) - max(self.x0, x0) > 0


@dataclass
class _Run:
    text: str
    bold: bool
    italic: bool
    baseline: float = 0.0
    size: float = 0.0
    script: str = ""
    """``sup`` or ``sub`` for raised or lowered smaller text (set by :func:`_settle`)."""

    @property
    def style(self) -> tuple[bool, bool, str]:
        return self.bold, self.italic, self.script


@dataclass(eq=False)
class _Line:
    x0: float
    x1: float
    baseline: float
    top: float
    bottom: float
    size: float
    last_x: float = 0.0
    """Origin of the last character: ligatures share one, so ``x1`` cannot tell order."""
    runs: list[_Run] = field(default_factory=list[_Run])
    mono: bool = True
    hyphenated: bool = False
    """The line ends with a hyphen PDFium recognised: the word goes on in the next line."""
    page: int = 0

    @property
    def text(self) -> str:
        return "".join(run.text for run in self.runs)

    @property
    def bold(self) -> bool:
        """Every visible character is bold."""
        visible = [run for run in self.runs if run.text.strip()]
        return bool(visible) and all(run.bold for run in visible)

    def chars(self) -> int:
        return sum(len(run.text.strip()) for run in self.runs)


@dataclass
class _Region:
    box: _Box
    drawings: int = 0
    pictures: list[tuple[_Box, tuple[int, int]]] = field(
        default_factory=list[tuple[_Box, tuple[int, int]]]
    )


@dataclass
class _Page:
    index: int
    width: float
    height: float
    lines: list[_Line]
    regions: list[_Region]
    renderable: bool
    """The page is not rotated, so a region can be cropped out of a rendering."""
    origin: tuple[float, float, float, float]
    """The page's bounding box (left, bottom, right, top), for crops."""


@dataclass
class _Style:
    size: float
    bold: bool
    italic: bool
    mono: bool


class _CharReader:
    """Reads the characters of one text page through PDFium's C API."""

    def __init__(self, raw: Any, textpage: Any) -> None:
        self.raw = raw
        self.textpage = textpage
        self.styles: dict[int, _Style] = {}
        self.name = ctypes.create_string_buffer(256)
        self.flags = ctypes.c_int()
        self.matrix = raw.FS_MATRIX()
        self.box = raw.FS_RECTF()
        self.x = ctypes.c_double()
        self.y = ctypes.c_double()

    def style(self, index: int) -> _Style:
        raw = self.raw
        obj = raw.FPDFText_GetTextObject(self.textpage, index)
        key = ctypes.cast(obj, ctypes.c_void_p).value or 0
        cached = self.styles.get(key)
        if cached is not None:
            return cached
        size = float(raw.FPDFText_GetFontSize(self.textpage, index))
        if raw.FPDFText_GetMatrix(self.textpage, index, ctypes.byref(self.matrix)):
            scale = math.hypot(self.matrix.c, self.matrix.d)
            if scale > 0:
                size *= scale
        raw.FPDFText_GetFontInfo(self.textpage, index, self.name, 256, ctypes.byref(self.flags))
        name = self.name.value.decode("utf-8", "replace")
        weight = int(raw.FPDFText_GetFontWeight(self.textpage, index))
        flags = self.flags.value
        style = _Style(
            size=round(size, 1),
            bold=weight >= _BOLD_WEIGHT or bool(_BOLD_FONT.search(name)),
            italic=bool(flags & _FONT_ITALIC) or bool(_ITALIC_FONT.search(name)),
            mono=bool(flags & _FONT_FIXED_PITCH) or bool(_MONO_FONT.search(name)),
        )
        if key:
            self.styles[key] = style
        return style

    def lines(self, page: int) -> list[_Line]:
        raw = self.raw
        count = int(raw.FPDFText_CountChars(self.textpage))
        lines: list[_Line] = []
        line: _Line | None = None
        for index in range(count):
            code = int(raw.FPDFText_GetUnicode(self.textpage, index))
            generated = bool(raw.FPDFText_IsGenerated(self.textpage, index))
            if code in (10, 13) or (generated and code not in (32, _SOFT_HYPHEN)):
                continue
            if code == 32:
                if line is not None and line.runs:
                    _unhyphenate(line)
                    line.runs[-1].text += " "
                continue
            style = self.style(index)
            if style.size <= 0:
                continue
            raw.FPDFText_GetCharOrigin(
                self.textpage, index, ctypes.byref(self.x), ctypes.byref(self.y)
            )
            raw.FPDFText_GetLooseCharBox(self.textpage, index, ctypes.byref(self.box))
            x, baseline = self.x.value, self.y.value
            right = max(float(self.box.right), x)
            hyphen = code == _SOFT_HYPHEN or bool(raw.FPDFText_IsHyphen(self.textpage, index))
            if line is None or not _same_line(line, x, baseline, style.size):
                line = _Line(
                    x0=x,
                    x1=right,
                    baseline=baseline,
                    top=baseline + style.size * 0.8,
                    bottom=baseline - style.size * 0.2,
                    size=style.size,
                    last_x=x,
                    page=page,
                )
                lines.append(line)
            if hyphen:
                line.hyphenated = True
                continue
            _unhyphenate(line)
            text = chr(code) if 0 <= code < 0x110000 else ""
            _append(line, _Run(text, style.bold, style.italic, baseline, style.size))
            line.x1 = max(line.x1, right)
            line.last_x = x
            line.mono = line.mono and style.mono
            line.top = max(line.top, baseline + style.size * 0.8)
            line.bottom = min(line.bottom, baseline - style.size * 0.2)
        kept = [line for line in lines if line.chars()]
        for line in kept:
            _settle(line)
        return kept


def _unhyphenate(line: _Line) -> None:
    """The text goes on in the same line: a hyphen PDFium took for a line-end one is kept."""
    if line.hyphenated:
        line.hyphenated = False
        if line.runs:
            line.runs[-1].text += "-"


def _append(line: _Line, run: _Run) -> None:
    last = line.runs[-1] if line.runs else None
    if (
        last is not None
        and (last.bold, last.italic) == (run.bold, run.italic)
        and abs(last.baseline - run.baseline) <= 0.15 * max(run.size, 1.0)
        and abs(last.size - run.size) <= 0.5
    ):
        last.text += run.text
    else:
        line.runs.append(run)


def _settle(line: _Line) -> None:
    """Fix a finished line's metrics from its main text, and mark the smaller raised or
    lowered runs (exponents, note references, indices) as ``sup`` / ``sub``."""
    weights: Counter[tuple[float, float]] = Counter()
    for run in line.runs:
        weights[(round(run.baseline, 1), run.size)] += len(run.text.strip())
    (baseline, size), _ = weights.most_common(1)[0]
    for run in line.runs:
        if run.size < _SCRIPT_RATIO * size and run.text.strip():
            if run.baseline > baseline + 0.2 * size:
                run.script = "sup"
            elif run.baseline < baseline - 0.1 * size:
                run.script = "sub"
    merged: list[_Run] = []
    for run in line.runs:
        if merged and merged[-1].style == run.style and (run.script or not merged[-1].script):
            merged[-1].text += run.text
        else:
            merged.append(run)
    line.runs = merged
    line.baseline = baseline
    line.size = size
    line.top = max(line.top, baseline + 0.8 * size)
    line.bottom = min(line.bottom, baseline - 0.2 * size)


def _same_line(line: _Line, x: float, baseline: float, size: float) -> bool:
    """Whether a character at ``(x, baseline)`` continues ``line``."""
    reference = max(size, line.size)
    if not (line.baseline - 0.5 * reference <= baseline <= line.baseline + 0.6 * reference):
        return False
    if x < line.last_x - reference:  # back to the left: a new line (or a new column)
        return False
    return x <= line.x1 + 3 * reference  # a wide gap separates columns or table cells


_BEZIER_STEPS = (0.0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1.0)


def _path_box(raw: Any, obj: Any) -> _Box | None:
    """The box of the points a path really goes through.

    PDFium bounds curves by their control points, which can lie far outside the curve (and
    then merge two figures into one region); sampling each curve gives a tight box.
    """
    handle = obj.raw
    count = int(raw.FPDFPath_CountSegments(handle))
    matrix = raw.FS_MATRIX()
    if not 0 < count <= _MAX_PATH_SEGMENTS or not raw.FPDFPageObj_GetMatrix(
        handle, ctypes.byref(matrix)
    ):
        return None
    x, y = ctypes.c_float(), ctypes.c_float()
    segments: list[tuple[int, float, float]] = []
    for index in range(count):
        segment = raw.FPDFPath_GetPathSegment(handle, index)
        if not raw.FPDFPathSegment_GetPoint(segment, ctypes.byref(x), ctypes.byref(y)):
            return None
        segments.append((int(raw.FPDFPathSegment_GetType(segment)), x.value, y.value))
    points: list[tuple[float, float]] = []
    index = 0
    while index < len(segments):
        kind, px, py = segments[index]
        if kind == raw.FPDF_SEGMENT_BEZIERTO and points and index + 2 < len(segments):
            (x0, y0), (_, x1, y1), (_, x2, y2), (_, x3, y3) = (
                points[-1],
                segments[index],
                segments[index + 1],
                segments[index + 2],
            )
            for t in _BEZIER_STEPS:
                u = 1 - t
                points.append(
                    (
                        u**3 * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x3,
                        u**3 * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t**3 * y3,
                    )
                )
            index += 3
            continue
        points.append((px, py))
        index += 1
    xs = [matrix.a * px + matrix.c * py + matrix.e for px, py in points]
    ys = [matrix.b * px + matrix.d * py + matrix.f for px, py in points]
    return _Box(min(xs), min(ys), max(xs), max(ys))


def _regions(raw: Any, page: Any, bounds: _Box) -> list[_Region]:
    """Drawings and pictures of a page, merged into regions that touch."""
    regions: list[_Region] = []
    for obj in page.get_objects(
        filter=[_OBJ_PATH, _OBJ_IMAGE, _OBJ_SHADING, _OBJ_FORM], max_depth=0
    ):
        try:
            left, bottom, right, top = obj.get_bounds()
        except Exception:  # noqa: S112 - pdfium cannot bound some objects; they are not drawn
            continue
        box = _Box(left, bottom, right, top)
        if obj.type == _OBJ_PATH:
            box = _path_box(raw, obj) or box
        box = _Box(
            max(box.x0, bounds.x0),
            max(box.y0, bounds.y0),
            min(box.x1, bounds.x1),
            min(box.y1, bounds.y1),
        )
        if box.width < 0 or box.height < 0:
            continue  # outside the page
        if box.width * box.height >= _BACKGROUND * bounds.width * bounds.height:
            continue
        picture: tuple[_Box, tuple[int, int]] | None = None
        if obj.type == _OBJ_IMAGE:
            try:
                px_width, px_height = obj.get_px_size()
            except Exception:  # noqa: S112 - an image pdfium cannot decode is not kept
                continue
            picture = (box, (int(px_width), int(px_height)))
        region = _Region(box, drawings=0 if picture else 1)
        if picture is not None:
            region.pictures.append(picture)
        touching = [r for r in regions if r.box.near(box, _REGION_PAD)]
        for other in touching:
            regions.remove(other)
            region.box = region.box.union(other.box)
            region.drawings += other.drawings
            region.pictures.extend(other.pictures)
        regions.append(region)
    return _merge_regions(regions)


def _merge_regions(regions: list[_Region]) -> list[_Region]:
    merged = True
    while merged:
        merged = False
        for i, first in enumerate(regions):
            for second in regions[i + 1 :]:
                if first.box.near(second.box, _REGION_PAD):
                    first.box = first.box.union(second.box)
                    first.drawings += second.drawings
                    first.pictures.extend(second.pictures)
                    regions.remove(second)
                    merged = True
                    break
            if merged:
                break
    return regions


def _read_page(raw: Any, document: Any, index: int) -> _Page:
    page: Any = document[index]
    try:
        width, height = page.get_size()
        textpage: Any = page.get_textpage()
        try:
            lines = _CharReader(raw, textpage).lines(index)
        finally:
            textpage.close()
        left, bottom, right, top = page.get_bbox()
        bounds = _Box(float(left), float(bottom), float(right), float(top))
        return _Page(
            index=index,
            width=float(width),
            height=float(height),
            lines=lines,
            regions=_regions(raw, page, bounds),
            renderable=int(page.get_rotation()) == 0,
            origin=(float(left), float(bottom), float(right), float(top)),
        )
    finally:
        page.close()


# ---------------------------------------------------------------- figures


@dataclass
class _Figure:
    page: int
    box: _Box
    caption: _Line | None = None
    key: str | None = None
    group: int = 0


_PlaceKey = tuple[int, int, int, int, int, int]


def _place_key(box: _Box, size: tuple[int, int] = (0, 0)) -> _PlaceKey:
    return (round(box.x0), round(box.y0), round(box.x1), round(box.y1), size[0], size[1])


def _repeated(pages: Sequence[_Page]) -> set[_PlaceKey]:
    """Pictures and drawings at the same place on several pages: logos, ornaments, page
    decorations. They are never figures."""
    seen: Counter[_PlaceKey] = Counter()
    for page in pages:
        keys = {_place_key(box, size) for r in page.regions for box, size in r.pictures}
        keys.update(_place_key(r.box) for r in page.regions)
        seen.update(keys)
    return {key for key, pages_seen in seen.items() if pages_seen >= _REPEATED_PICTURE_PAGES}


def _inside(region: _Box, line: _Line) -> bool:
    return region.contains_point((line.x0 + line.x1) / 2, (line.top + line.bottom) / 2)


def _find_figures(page: _Page, body: float, repeated: set[_PlaceKey]) -> list[_Figure]:
    regions = [
        r for r in page.regions if r.box.width >= _MIN_REGION[0] and r.box.height >= _MIN_REGION[1]
    ]
    captions = _assign_captions([r.box for r in regions], page.lines)
    figures: list[_Figure] = []
    for region, caption in zip(regions, captions, strict=True):
        box = region.box
        if caption is None and _place_key(box) in repeated:
            continue
        pictures = [
            p
            for p, size in region.pictures
            if min(p.width, p.height) >= _MIN_PICTURE and _place_key(p, size) not in repeated
        ]
        if caption is None and region.pictures and not pictures and not region.drawings:
            continue  # only decoration
        inside = [line for line in page.lines if _inside(box, line)]
        labels_only = all(line.size < _LABEL_RATIO * body for line in inside)
        if pictures or caption is not None or (labels_only and region.drawings >= 3):
            figure = _Figure(page.index, box, caption)
            _take_labels(figure, page.lines, body)
            figures.append(figure)
    return figures


def _take_labels(figure: _Figure, lines: Sequence[_Line], body: float) -> None:
    """Grow the figure over its text: the whole of every line inside it, and the small text
    around its drawings (labels set as text next to the lines and boxes), but never over or
    past its caption."""
    caption = figure.caption
    grown = True
    while grown:
        grown = False
        box = figure.box
        for line in lines:
            if line is caption:
                continue
            extent = _Box(line.x0, line.bottom, line.x1, line.top)
            if _inside(box, line):
                if box.union(extent) != box:
                    figure.box = box.union(extent)
                    grown = True
                    break
                continue
            if line.size >= _LABEL_RATIO * body:
                continue
            if caption is not None and (
                (caption.top <= box.y0 and line.top <= caption.top)
                or (caption.bottom >= box.y1 and line.bottom >= caption.bottom)
            ):
                continue
            if box.near(extent, _LABEL_REACH * line.size):
                figure.box = box.union(extent)
                grown = True
                break


def _caption_distance(box: _Box, line: _Line) -> float | None:
    """How far a ``Figure 1.2.`` line sits below (or above) ``box``, when it is close enough
    and overlaps it horizontally to be its caption; ``None`` otherwise."""
    if _inside(box, line) or not box.overlaps_x(line.x0, line.x1):
        return None
    if not _FIGURE_CAPTION.match(line.text.strip()):
        return None
    reach = _CAPTION_DISTANCE * line.size + _REGION_PAD
    below = box.y0 - line.top
    if -line.size <= below <= reach:
        return below
    above = line.bottom - box.y1
    if -line.size <= above <= reach:
        return above + _REGION_PAD  # captions usually go below: prefer that on a tie
    return None


def _assign_captions(boxes: Sequence[_Box], lines: Sequence[_Line]) -> list[_Line | None]:
    """The caption of each box: the closest caption line wins, and each line captions one box
    at most."""
    pairs = sorted(
        (distance, box_index, line_index)
        for box_index, box in enumerate(boxes)
        for line_index, line in enumerate(lines)
        if (distance := _caption_distance(box, line)) is not None
    )
    captions: list[_Line | None] = [None] * len(boxes)
    taken: set[int] = set()
    for _, box_index, line_index in pairs:
        if captions[box_index] is None and line_index not in taken:
            captions[box_index] = lines[line_index]
            taken.add(line_index)
    return captions


def _render(document: Any, page: _Page, box: _Box) -> bytes | None:
    """The region ``box`` of the page as a PNG (``None`` when it cannot be rendered)."""
    if not page.renderable:
        return None
    left, bottom, right, top = page.origin
    pad = 2.0
    crop = (
        max(box.x0 - pad - left, 0.0),
        max(box.y0 - pad - bottom, 0.0),
        max(right - box.x1 - pad, 0.0),
        max(top - box.y1 - pad, 0.0),
    )
    width = (right - left - crop[0] - crop[2]) * _RENDER_SCALE
    height = (top - bottom - crop[1] - crop[3]) * _RENDER_SCALE
    if width < 1 or height < 1:
        return None
    scale = _RENDER_SCALE
    if width * height > _MAX_RENDER_PIXELS:
        scale *= math.sqrt(_MAX_RENDER_PIXELS / (width * height))
    pdf_page: Any = document[page.index]
    try:
        bitmap: Any = pdf_page.render(scale=scale, crop=crop)
        image: Any = bitmap.to_pil()
        out = io.BytesIO()
        image.save(out, format="PNG", optimize=True)
        return out.getvalue()
    except Exception as exc:  # rendering is best effort: the text is what matters
        logger.warning("could not render a figure on page %d: %s", page.index + 1, exc)
        return None
    finally:
        pdf_page.close()


def render_cover(path: Path) -> bytes | None:
    """The first page of ``path`` as a baseline JPEG that fits the e-reader cover box, or
    ``None`` when it cannot be rendered or is blank (a PDF has no cover image of its own: its
    first page is the cover)."""
    try:
        document: Any = open_document(_pdfium(), path)
    except (InvalidBookError, UnsupportedBookError) as exc:
        logger.warning("could not open %s to render its cover: %s", path.name, exc)
        return None
    try:
        if len(document) == 0:
            return None
        pdf_page: Any = document[0]
        try:
            width, height = pdf_page.get_size()
            scale = min(MAX_WIDTH / width, MAX_HEIGHT / height)
            image: Any = pdf_page.render(scale=scale).to_pil()
        finally:
            pdf_page.close()
        image = image.convert("RGB")
        image.thumbnail((MAX_WIDTH, MAX_HEIGHT))  # a rotated page swaps the sides
        low, high = image.convert("L").getextrema()
        if low == high:
            logger.info("the first page of %s is blank: no cover", path.name)
            return None
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True, progressive=False)
        return out.getvalue()
    except Exception as exc:  # the cover is best effort: the text is what matters
        logger.warning("could not render the cover of %s: %s", path.name, exc)
        return None
    finally:
        document.close()


# ---------------------------------------------------------------- outline


@dataclass
class _Title:
    key: str
    level: int
    page: int
    used: bool = False


def _key(text: str) -> str:
    """Text reduced to lower-case letters and digits, to compare titles with page text."""
    return _KEY_CHARS.sub("", _clean(text).lower())


def _outline(document: Any) -> list[_Title]:
    titles: list[_Title] = []
    try:
        bookmarks: Any = list(document.get_toc())
    except Exception as exc:  # a broken outline is ignored, not fatal
        logger.info("ignoring the PDF outline: %s", exc)
        return titles
    for bookmark in bookmarks:
        dest: Any = bookmark.get_dest()
        page = dest.get_index() if dest is not None else None
        key = _key(str(bookmark.get_title() or ""))
        if page is None or not key:
            continue
        titles.append(_Title(key, int(bookmark.level) + 1, int(page)))
    return titles


# ---------------------------------------------------------------- lines → blocks


@dataclass
class _Block:
    lines: list[_Line]
    page: int
    kind: EntryKind = "paragraph"
    level: int = 1
    caption_of: int | None = None
    """Figure group this block is the caption of."""

    @property
    def size(self) -> float:
        sizes: Counter[float] = Counter()
        for line in self.lines:
            sizes[line.size] += line.chars()
        return sizes.most_common(1)[0][0]


def _clean(text: str) -> str:
    text = text.translate(_LIGATURES)
    return "".join(
        ch for ch in text if ch in "\t\n" or not unicodedata.category(ch).startswith("C")
    )


def _starts_item(line: _Line) -> bool:
    return bool(_BULLET.match(line.text.lstrip()))


def _breaks(block: _Block, line: _Line) -> bool:
    """Whether ``line`` starts a new block after ``block``."""
    previous = block.lines[-1]
    size = max(line.size, previous.size)
    if abs(line.size - previous.size) > max(0.5, 0.08 * size):
        return True
    gap = previous.baseline - line.baseline
    if gap <= 0:  # up the page: a new column or a new frame
        return True
    # the line spacing so far, from two lines of one column (a block can go on from the
    # previous column or page)
    spacing = 0.0
    if len(block.lines) >= 2 and block.lines[-2].page == previous.page:
        spacing = block.lines[-2].baseline - previous.baseline
    if spacing > 0:
        if gap > spacing * 1.4 + 1:
            return True
    elif gap > 2.2 * size:
        return True
    if line.x0 > previous.x1 or line.x1 < previous.x0:  # another column
        return True
    if _starts_item(line) or previous.bold != line.bold:
        return True
    if block.kind == "list_item":
        return line.x0 <= block.lines[0].x0 + 0.5 * size
    left = min(item.x0 for item in block.lines)
    return len(block.lines) >= 2 and line.x0 > left + 0.8 * size and line.x0 > previous.x0 + size


def _match_title(lines: Sequence[_Line], start: int, titles: Sequence[_Title]) -> tuple[int, int]:
    """``(lines used, level)`` when ``lines[start:]`` begins with an outline title, else
    ``(0, 0)``."""
    if not titles:
        return 0, 0
    key = ""
    for used in range(1, _MAX_HEADING_LINES + 1):
        if start + used > len(lines):
            break
        key += _key(lines[start + used - 1].text)
        if not key:
            continue
        exact = next((t for t in titles if t.key == key), None)
        if exact is not None:
            exact.used = True
            return used, exact.level
        if not any(t.key.startswith(key) for t in titles):
            break
    return 0, 0


def _split_title(line: _Line, titles: Sequence[_Title]) -> tuple[_Line, _Line, int] | None:
    """``(title, rest, level)`` when the line starts with an outline title set in its own
    style, followed by more text on the same line (``1.1. Design Thinking [3*, c1-3]``)."""
    if len(line.runs) < 2:
        return None
    key = _key(line.runs[0].text)
    title = next((t for t in titles if key and t.key == key), None)
    if title is None:
        return None
    title.used = True
    head = replace(line, runs=[line.runs[0]], hyphenated=False)
    rest = replace(line, runs=line.runs[1:])
    return head, rest, title.level


def _continues(block: _Block, line: _Line) -> bool:
    """Whether ``line``, at the top of a column or a page, carries on the sentence that ends
    ``block``: the block stops mid-sentence (or mid-word) and the line starts in lower case."""
    if block.kind not in ("paragraph", "list_item"):
        return False
    last = block.lines[-1]
    if abs(line.size - last.size) > 0.5 or _starts_item(line) or last.mono != line.mono:
        return False
    text = _clean(line.text).lstrip()
    if not text:
        return False
    if last.hyphenated:
        return text[0].isalpha()
    return text[0].islower() and not _clean(last.text).rstrip().endswith(_SENTENCE_END)


def _page_blocks(
    page: _Page,
    lines: Sequence[_Line],
    titles: Sequence[_Title],
    starts: set[int],
    previous: _Block | None,
) -> list[_Block]:
    """Group ``lines`` into the blocks that start on this page. A line whose ``id`` is in
    ``starts`` (a caption) always starts one; lines that carry on ``previous`` (the last block
    so far) across a column or a page join it."""
    candidates = [t for t in titles if not t.used and abs(t.page - page.index) <= 1]
    blocks: list[_Block] = []
    lines = list(lines)
    index = 0
    while index < len(lines):
        used, level = _match_title(lines, index, candidates)
        if used:
            blocks.append(_Block(list(lines[index : index + used]), page.index, "heading", level))
            candidates = [t for t in candidates if not t.used]
            index += used
            continue
        split = _split_title(lines[index], candidates)
        if split is not None:
            head, rest, level = split
            blocks.append(_Block([head], page.index, "heading", level))
            candidates = [t for t in candidates if not t.used]
            lines[index] = rest
        line = lines[index]
        block = blocks[-1] if blocks else previous
        index += 1
        if block is not None and block.kind != "heading" and id(line) not in starts:
            same_page = block.lines[-1].page == line.page
            if (same_page and not _breaks(block, line)) or _continues(block, line):
                block.lines.append(line)
                continue
        kind: EntryKind = "list_item" if _starts_item(line) else "paragraph"
        blocks.append(_Block([line], page.index, kind))
    return blocks


def _furniture(pages: Sequence[_Page], titles: Sequence[_Title]) -> set[int]:
    """``id``s of running headers and footers: short lines in the top or bottom margin that
    repeat on several pages (digits ignored), and bare page numbers there. A line that starts
    an outline title of its page (``CHAPTER 3``) is never furniture."""
    keys: dict[str, set[int]] = {}
    margin: list[tuple[_Line, str]] = []
    for page in pages:
        if not page.height:
            continue
        near = [t.key for t in titles if abs(t.page - page.index) <= 1]
        for line in page.lines:
            text = normalize_ws(_clean(line.text))
            in_margin = (
                line.top / page.height > 1 - _MARGIN_ZONE
                or line.bottom / page.height < _MARGIN_ZONE
            )
            title_key = _key(text)
            if title_key and any(key.startswith(title_key) for key in near):
                continue
            if in_margin and len(text) <= _RUNNING_HEADER_CHARS:
                key = _ROMAN.sub("#", header_key(text))
                margin.append((line, key))
                keys.setdefault(key, set()).add(page.index)
    return {
        id(line)
        for line, key in margin
        if len(keys[key]) >= _REPEATED_PICTURE_PAGES or is_page_number(key.replace("#", "1"))
    }


def _body_size(pages: Sequence[_Page]) -> float:
    sizes: Counter[float] = Counter()
    for page in pages:
        for line in page.lines:
            sizes[round(line.size * 2) / 2] += line.chars()
    return sizes.most_common(1)[0][0] if sizes else 10.0


def _size_headings(blocks: Sequence[_Block], body: float, below: int) -> None:
    """Headings from the font size, for blocks the outline did not claim.

    Levels count down from the largest size. With an outline (``below`` > 0) they all take
    the level after its deepest one, so they never start a chapter of their own.
    """

    def is_heading(block: _Block) -> bool:
        text = normalize_ws(" ".join(line.text for line in block.lines))
        if block.kind != "paragraph" or len(block.lines) > _MAX_HEADING_LINES:
            return False
        if not any(ch.isalpha() for ch in text):
            return False  # page numbers, references, formulas
        if block.size >= body * _HEADING_RATIO:
            return True
        return (
            all(line.bold for line in block.lines)
            and len(text) <= _SHORT_HEADING
            and text[0].isalnum()
            and not text.endswith((".", ",", ";", ":"))
            and abs(block.size - body) < 0.5
        )

    chosen = [block for block in blocks if is_heading(block)]
    sizes = sorted({round(block.size * 2) / 2 for block in chosen}, reverse=True)
    for block in chosen:
        block.kind = "heading"
        rank = sizes.index(round(block.size * 2) / 2)
        block.level = below + 1 if below else min(rank, _MAX_SIZE_LEVELS - 1) + 1


# ---------------------------------------------------------------- blocks → entries


def _block_text(block: _Block, spans: bool) -> tuple[str, list[InlineSpan], str]:
    """``(source, spans, plain)`` of a block. With ``spans``, bold and italic runs that differ
    from the block's dominant style become ``strong`` / ``em`` spans, and superscripts and
    subscripts ``sup`` / ``sub`` spans. A list item's bullet is left out."""
    runs: list[_Run] = []
    for number, line in enumerate(block.lines):
        if number and not block.lines[number - 1].hyphenated and runs:
            runs[-1].text += " "
        for run in line.runs:
            text = _clean(run.text)
            if runs and runs[-1].style == run.style:
                runs[-1].text += text
            else:
                runs.append(_Run(text, run.bold, run.italic, script=run.script))
    if block.kind == "list_item":
        _drop_bullet(runs)
    plain = normalize_ws("".join(run.text for run in runs))
    weights: Counter[tuple[bool, bool]] = Counter()
    for run in runs:
        weights[(run.bold, run.italic)] += len(run.text.strip())
    bold, italic = weights.most_common(1)[0][0] if weights else (False, False)
    parts: list[str] = []
    inline: list[InlineSpan] = []
    for run in runs:
        tags = [
            tag
            for tag, wanted in (
                ("strong", run.bold and not bold),
                ("em", run.italic and not italic),
                (run.script, bool(run.script)),
            )
            if wanted
        ]
        if not spans or not tags or not run.text.strip():
            parts.append(escape(run.text))
            continue
        lead = run.text[: len(run.text) - len(run.text.lstrip())]
        trail = run.text[len(run.text.rstrip()) :]
        opened: list[int] = []
        chunk = [lead]
        for tag in tags:
            number = len(inline) + 1
            inline.append(InlineSpan(n=number, tag=tag))
            chunk.append(placeholder("open", number))
            opened.append(number)
        chunk.append(escape(run.text.strip()))
        chunk.extend(placeholder("close", n) for n in reversed(opened))
        chunk.append(trail)
        parts.append("".join(chunk))
    return normalize_ws("".join(parts)), inline, plain


def _drop_bullet(runs: list[_Run]) -> None:
    """Remove the bullet (and the space after it) from the start of ``runs``."""
    text = "".join(run.text for run in runs)
    match = _BULLET.match(text.lstrip())
    if match is None:
        return
    drop = len(text) - len(text.lstrip()) + match.end()
    while drop and runs:
        first = runs[0]
        if len(first.text) <= drop:
            drop -= len(first.text)
            runs.pop(0)
        else:
            first.text = first.text[drop:]
            drop = 0


def _entry(block: _Block, page: _Page) -> Entry | None:
    spans = block.kind in ("paragraph", "list_item")
    source, inline, plain = _block_text(block, spans)
    if not plain:
        return None
    kind: EntryKind = block.kind
    if kind == "paragraph" and all(line.mono for line in block.lines):
        kind = "pre"
        source, inline = escape(plain), []
    top = max(line.top for line in block.lines)
    bottom = min(line.bottom for line in block.lines)
    return Entry(
        kind,
        source,
        inline,
        page=page.index + 1,
        top=top / page.height if page.height else None,
        bottom=bottom / page.height if page.height else None,
        plain=plain,
        level=block.level,
    )


def _figure_entry(figure: _Figure, page: _Page, alt: str) -> Entry:
    span = InlineSpan(n=1, tag="img", attrs={"src": figure.key or "", "alt": alt}, void=True)
    return Entry(
        "figure",
        placeholder("void", 1),
        [span],
        page=page.index + 1,
        top=figure.box.y1 / page.height if page.height else None,
        bottom=figure.box.y0 / page.height if page.height else None,
        group=figure.group,
    )


def _page_entries(
    page: _Page, blocks: Sequence[_Block], figures: Sequence[_Figure], lists: Ids
) -> list[Entry]:
    """The page's entries in reading order. Each rendered figure, followed by its caption,
    goes before the first block of its column that starts below the figure's top edge (or at
    the end of the page)."""
    drawn = [f for f in figures if f.key is not None]
    by_caption = {id(f.caption): f for f in drawn if f.caption is not None}
    captions: dict[int, Entry] = {}
    placed: list[tuple[_Block | None, Entry]] = []
    for block in blocks:
        entry = _entry(block, page)
        if entry is None:
            continue
        figure = by_caption.get(id(block.lines[0]))
        if figure is None:
            placed.append((block, entry))
            continue
        entry.kind = "caption"
        entry.caption_of = "figure"
        entry.group = figure.group
        entry.spans = []
        entry.source = escape(entry.plain)
        captions[figure.group] = entry
    for figure in drawn:
        caption = captions.get(figure.group)
        group = [_figure_entry(figure, page, caption.plain if caption else "")]
        if caption is not None:
            group.append(caption)
        position = next(
            (
                i
                for i, (block, _) in enumerate(placed)
                if block is not None
                and max(line.top for line in block.lines) <= figure.box.y1 + 1
                and any(figure.box.overlaps_x(line.x0, line.x1) for line in block.lines)
            ),
            len(placed),
        )
        placed[position:position] = [(None, entry) for entry in group]
    entries = [entry for _, entry in placed]
    _group_lists(entries, lists)
    return entries


def _group_lists(entries: Sequence[Entry], lists: Ids) -> None:
    current: int | None = None
    for entry in entries:
        if entry.kind == "list_item":
            if current is None:
                current = lists.next("list")
            entry.group = current
        elif entry.kind not in ("footnote",):
            current = None


# ---------------------------------------------------------------- the reader


def load_basic(path: Path, progress: Progress | None = None) -> PdfContent:
    """Read ``path`` with pypdfium2 and map it (see the module docstring)."""
    pdfium = _pdfium()
    raw = _raw()
    document: Any = open_document(pdfium, path)
    try:
        total, title, authors = document_metadata(document)
        if total == 0:
            raise InvalidBookError(f"{path.name} has no pages")
        pages: list[_Page] = []
        for index in range(total):
            pages.append(_read_page(raw, document, index))
            done = index + 1
            if progress is not None and (done % PAGE_BATCH == 0 or done == total):
                progress(done, total)
        if not any(page.lines for page in pages):
            raise UnsupportedBookError(
                "scanned",
                f"{path.name} has no text layer (a scanned book?); reading it needs OCR: "
                "install openbooktranslation[pdf]",
            )
        entries, images = _map_pages(document, pages, _outline(document))
    finally:
        document.close()
    logger.info("read %d pages of %s with the basic PDF reader", total, path.name)
    return build_content(entries, images, name=path.stem, title=title, authors=authors)


def _map_pages(
    document: Any, pages: Sequence[_Page], titles: Sequence[_Title]
) -> tuple[list[Entry], dict[str, bytes]]:
    body = _body_size(pages)
    repeated = _repeated(pages)
    ids = Ids()
    images: dict[str, bytes] = {}
    furniture = _furniture(pages, titles)
    page_blocks: list[tuple[_Page, list[_Block], list[_Figure]]] = []
    previous: _Block | None = None
    for page in pages:
        figures = _find_figures(page, body, repeated)
        for figure in figures:
            figure.group = ids.next("figure")
            data = _render(document, page, figure.box)
            if data is not None:
                figure.key = f"images/image-{ids.next('image'):04d}.png"
                images[figure.key] = data
        drawn = [f.box for f in figures if f.key is not None]
        lines = [
            line
            for line in page.lines
            if id(line) not in furniture and not any(_inside(box, line) for box in drawn)
        ]
        starts = {id(f.caption) for f in figures if f.caption is not None}
        blocks = _page_blocks(page, lines, titles, starts, previous)
        # the next page may carry on the last block of body text (not a caption or a note)
        body_text = [
            block
            for block in blocks
            if id(block.lines[0]) not in starts and block.size >= _LABEL_RATIO * body
        ]
        previous = body_text[-1] if body_text else previous
        page_blocks.append((page, blocks, figures))
    matched = any(t.used for t in titles)
    below = max((t.level for t in titles if t.used), default=0) if matched else 0
    _size_headings([b for _, blocks, _ in page_blocks for b in blocks], body, below)
    entries: list[Entry] = []
    for page, blocks, figures in page_blocks:
        entries.extend(_page_entries(page, blocks, figures, ids))
    return entries, images
