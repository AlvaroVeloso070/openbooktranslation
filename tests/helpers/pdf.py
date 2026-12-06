"""Generate small PDF test books in code (no PDF library, no copyrighted content).

:func:`build_pdf` writes a PDF 1.4 file with the standard Helvetica fonts (and, when a page
asks for them, Helvetica-Oblique and Courier), optional images (raw RGB, Flate-compressed),
vector drawings (raw path operators), an outline (bookmarks) and rotated pages.
:func:`sample_pdf_pages` is the fixture the PDF tests use: two chapters over four pages, with a
running header, page numbers, a footnote and an image with a caption.
"""

from __future__ import annotations

import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

PAGE_WIDTH = 612
PAGE_HEIGHT = 792
LEFT = 72

RUNNING_HEADER = "The Lighthouse Keeper - A Sample Book"


@dataclass(frozen=True)
class Text:
    x: float
    y: float
    text: str
    size: float = 11
    bold: bool = False
    italic: bool = False
    mono: bool = False
    """Courier (a fixed-pitch font)."""
    rise: float = 0
    """Text rise (``Ts``): raised for superscripts, negative for subscripts."""


@dataclass(frozen=True)
class Image:
    x: float
    y: float
    width: int
    height: int
    pixels: bytes
    """Raw RGB bytes, ``width * height * 3`` long."""


@dataclass
class Page:
    texts: list[Text] = field(default_factory=list[Text])
    images: list[Image] = field(default_factory=list[Image])
    drawings: list[str] = field(default_factory=list[str])
    """Raw path operators, e.g. ``"100 400 200 120 re S"``."""
    rotate: int = 0


@dataclass(frozen=True)
class Bookmark:
    """An outline entry pointing at the top of a page (``page`` counts from 0)."""

    title: str
    page: int
    children: tuple[Bookmark, ...] = ()


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _font_name(text: Text) -> str:
    if text.mono:
        return "F4"
    if text.italic:
        return "F3"
    return "F2" if text.bold else "F1"


def build_pdf(
    pages: list[Page],
    out: Path,
    *,
    title: str = "Sample",
    author: str | None = None,
    outline: tuple[Bookmark, ...] = (),
) -> Path:
    """Write ``pages`` as a PDF file."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")  # placeholder, filled in below
    pages_id = add(b"")
    regular = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    bold = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )
    extra_fonts = ""
    texts = [text for page in pages for text in page.texts]
    if any(text.italic and not text.mono for text in texts):
        italic = add(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Oblique"
            b" /Encoding /WinAnsiEncoding >>"
        )
        extra_fonts += f" /F3 {italic} 0 R"
    if any(text.mono for text in texts):
        mono = add(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"
        )
        extra_fonts += f" /F4 {mono} 0 R"
    page_ids: list[int] = []
    for page in pages:
        image_ids: list[int] = []
        for image in page.images:
            data = zlib.compress(image.pixels)
            header = (
                f"<< /Type /XObject /Subtype /Image /Width {image.width} /Height {image.height}"
                f" /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode"
                f" /Length {len(data)} >>\nstream\n"
            ).encode()
            image_ids.append(add(header + data + b"\nendstream"))
        content: list[str] = []
        for text in page.texts:
            rise = f" {text.rise} Ts" if text.rise else ""
            content.append(
                f"BT /{_font_name(text)} {text.size} Tf{rise} {text.x} {text.y} Td"
                f" ({_escape(text.text)}) Tj ET"
            )
        content.extend(page.drawings)
        for index, image in enumerate(page.images):
            content.append(
                f"q {image.width} 0 0 {image.height} {image.x} {image.y} cm /Im{index + 1} Do Q"
            )
        stream = "\n".join(content).encode("cp1252")
        content_id = add(
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        )
        xobjects = " ".join(f"/Im{i + 1} {oid} 0 R" for i, oid in enumerate(image_ids))
        resources = f"<< /Font << /F1 {regular} 0 R /F2 {bold} 0 R{extra_fonts} >>"
        if xobjects:
            resources += f" /XObject << {xobjects} >>"
        resources += " >>"
        rotate = f" /Rotate {page.rotate}" if page.rotate else ""
        page_ids.append(
            add(
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}]"
                f"{rotate} /Resources {resources} /Contents {content_id} 0 R >>".encode()
            )
        )
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()
    outlines = ""
    if outline:
        root = add(b"")
        first, last, count = _bookmarks(outline, root, page_ids, objects, add)
        objects[root - 1] = (
            f"<< /Type /Outlines /First {first} 0 R /Last {last} 0 R /Count {count} >>".encode()
        )
        outlines = f" /Outlines {root} 0 R"
    objects[catalog - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R{outlines} >>".encode()
    author_entry = f" /Author ({_escape(author)})" if author else ""
    info = add(
        f"<< /Title ({_escape(title)}){author_entry}"
        " /Producer (openbooktranslation tests) >>".encode()
    )

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(output)
    output += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        output += f"{offset:010d} 00000 n \n".encode()
    output += (
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R /Info {info} 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(output))
    return out


def _bookmarks(
    items: tuple[Bookmark, ...],
    parent: int,
    page_ids: list[int],
    objects: list[bytes],
    add: Callable[[bytes], int],
) -> tuple[int, int, int]:
    """Write ``items`` as outline entries under ``parent``: ``(first, last, count)``."""
    ids = [add(b"") for _ in items]
    total = len(items)
    for index, (item, oid) in enumerate(zip(items, ids, strict=True)):
        entry = (
            f"<< /Title ({_escape(item.title)}) /Parent {parent} 0 R"
            f" /Dest [{page_ids[item.page]} 0 R /XYZ 0 {PAGE_HEIGHT} 0]"
        )
        if index:
            entry += f" /Prev {ids[index - 1]} 0 R"
        if index + 1 < len(ids):
            entry += f" /Next {ids[index + 1]} 0 R"
        if item.children:
            first, last, count = _bookmarks(item.children, oid, page_ids, objects, add)
            entry += f" /First {first} 0 R /Last {last} 0 R /Count {count}"
            total += count
        objects[oid - 1] = (entry + " >>").encode()
    return ids[0], ids[-1], total


def gradient(width: int, height: int) -> bytes:
    """A colourful RGB gradient (easy for a layout model to see as a picture)."""
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            pixels += bytes(((x * 255) // width, (y * 255) // height, 160))
    return bytes(pixels)


def _paragraph(page: Page, y: float, lines: list[str], size: float = 11) -> float:
    """Lines of one paragraph (first line indented), followed by a clear gap."""
    for index, line in enumerate(lines):
        page.texts.append(Text(LEFT + (18 if index == 0 else 0), y, line, size))
        y -= size * 1.5
    return y - size * 2.5


def _furniture(page: Page, number: int) -> None:
    page.texts.append(Text(LEFT, PAGE_HEIGHT - 40, RUNNING_HEADER, 9))
    page.texts.append(Text(PAGE_WIDTH / 2, 36, str(number), 9))


def sample_pdf_pages() -> list[Page]:
    """Two chapters over four pages: header, page numbers, a footnote and a captioned image."""
    pages = [Page() for _ in range(4)]
    for number, page in enumerate(pages, start=1):
        _furniture(page, number)

    first = pages[0]
    first.texts.append(Text(LEFT, 680, "Chapter One", 24, bold=True))
    y = _paragraph(
        first,
        630,
        [
            "The keeper climbed the spiral stairs every evening at dusk. He carried",
            "a can of oil, a clean rag and a small notebook in which he wrote down",
            "the colour of the sea and the names of the ships that passed the rock.",
        ],
    )
    y = _paragraph(
        first,
        y,
        [
            "Nobody on the island remembered when the light had first been lit.1",
            "The old fishermen said it had always been there, like the wind.",
        ],
    )
    _paragraph(
        first,
        y,
        [
            "In winter the storms came from the north and shook the windows of the",
            "lamp room until the glass sang. The keeper did not mind the noise.",
        ],
    )
    first.texts.append(
        Text(LEFT, 80, "1 The first keeper's logbook was lost in a fire long ago.", 8)
    )

    second = pages[1]
    y = _paragraph(
        second,
        700,
        [
            "Each morning he trimmed the wick and polished the great lens until it",
            "shone. Then he slept until noon, when the gulls woke him with their",
            "quarrels over the scraps he left on the gallery rail.",
        ],
    )
    second.images.append(Image(LEFT + 100, 380, 240, 180, gradient(240, 180)))
    second.texts.append(Text(LEFT + 100, 360, "Figure 1. The lamp at dusk.", 10))
    _paragraph(
        second,
        320,
        [
            "The lamp turned all night, and its beam swept over the dark water like",
            "a slow and patient hand that searched for something it had lost.",
        ],
    )

    third = pages[2]
    third.texts.append(Text(LEFT, 680, "Chapter Two", 24, bold=True))
    y = _paragraph(
        third,
        630,
        [
            "One spring a girl rowed out from the harbour with a basket of bread",
            "and a letter. She said the letter was for the keeper, and that it had",
            "waited in the post office for more than forty years.",
        ],
    )
    _paragraph(
        third,
        y,
        [
            "The keeper read it twice, folded it carefully and put it in his",
            "notebook. He did not say what it said, and the girl did not ask.",
        ],
    )

    fourth = pages[3]
    _paragraph(
        fourth,
        700,
        [
            "That night the beam seemed brighter than before. The fishermen saw it",
            "from far out at sea and steered for home, and none of them was lost.",
        ],
    )
    return pages


def build_sample_pdf(out: Path) -> Path:
    """Write the sample PDF book used by the PDF tests."""
    return build_pdf(sample_pdf_pages(), out, title="The Lighthouse Keeper")
