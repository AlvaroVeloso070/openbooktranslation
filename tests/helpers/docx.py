"""Generate DOCX test books in code with python-docx (no copyrighted content)."""

from __future__ import annotations

import struct
import zlib
from io import BytesIO
from pathlib import Path
from typing import Any, cast

import docx
from docx.document import Document as DocxDocument
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches
from docx.text.paragraph import Paragraph

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def oxml(tag: str) -> Any:
    """A new ``w:`` element (``OxmlElement``), typed loosely: python-docx's own types are
    narrower than the lxml API the tests use."""
    return OxmlElement(tag)


def body_of(document: DocxDocument) -> Any:
    """The ``w:body`` element of a python-docx document."""
    return cast(Any, document.element).body


def png(width: int = 8, height: int = 6, rgb: tuple[int, int, int] = (200, 80, 40)) -> bytes:
    """A tiny solid-colour PNG."""
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def add_hyperlink(paragraph: Paragraph, text: str, url: str, *, italic: bool = False) -> None:
    """Append an external hyperlink (python-docx has no API for it)."""
    rid = paragraph.part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    link = oxml("w:hyperlink")
    link.set(qn("r:id"), rid)
    run = oxml("w:r")
    rpr = oxml("w:rPr")
    style = oxml("w:rStyle")
    style.set(qn("w:val"), "Hyperlink")
    rpr.append(style)
    if italic:
        rpr.append(oxml("w:i"))
    run.append(rpr)
    node = oxml("w:t")
    node.text = text
    run.append(node)
    link.append(run)
    paragraph._p.append(link)  # pyright: ignore[reportPrivateUsage]


def add_bookmark(paragraph: Paragraph, name: str, *, at_start: bool = True) -> None:
    start = oxml("w:bookmarkStart")
    start.set(qn("w:id"), "7")
    start.set(qn("w:name"), name)
    end = oxml("w:bookmarkEnd")
    end.set(qn("w:id"), "7")
    p = paragraph._p  # pyright: ignore[reportPrivateUsage]
    if at_start:
        ppr = p.find(qn("w:pPr"))
        index = 1 if ppr is not None else 0
        p.insert(index, start)
        p.insert(index + 1, end)
    else:
        p.append(start)
        p.append(end)


def add_page_field(paragraph: Paragraph) -> None:
    """A complex PAGE field (begin / instr / separate / result / end)."""
    p = paragraph._p  # pyright: ignore[reportPrivateUsage]
    for kind, text in (
        ("begin", None),
        ("instr", " PAGE "),
        ("separate", None),
        ("t", "7"),
        ("end", None),
    ):
        run = oxml("w:r")
        if kind in ("begin", "separate", "end"):
            node = oxml("w:fldChar")
            node.set(qn("w:fldCharType"), kind)
        elif kind == "instr":
            node = oxml("w:instrText")
            node.text = text
        else:
            node = oxml("w:t")
            node.text = text
        run.append(node)
        p.append(run)


def build_sample_docx(out: Path) -> Path:
    """A two-chapter manuscript exercising headings, runs, links, lists, tables and images."""
    document = docx.Document()
    document.core_properties.title = "The Garden Notebook"
    document.core_properties.author = "A. Gardener"
    document.core_properties.language = "en-GB"

    document.add_paragraph("The Garden Notebook", style="Title")
    document.add_heading("Spring", level=1)
    intro = document.add_paragraph("The ")
    intro.add_run("first").bold = True
    intro.add_run(" seeds go in when the ")
    intro.add_run("soil").italic = True
    intro.add_run(" is warm. See ")
    add_hyperlink(intro, "the almanac", "https://example.org/almanac")
    intro.add_run(" for dates.")
    add_bookmark(intro, "spring_intro")

    tabbed = document.add_paragraph("Sow\tWater")
    tabbed.add_run().add_break()
    tabbed.add_run("Wait for H")
    sub = tabbed.add_run("2")
    sub.font.subscript = True
    tabbed.add_run("O.")

    document.add_heading("Tools", level=2)
    document.add_paragraph("A spade", style="List Bullet")
    document.add_paragraph("A rake", style="List Bullet")
    document.add_paragraph("Dig the beds", style="List Number")
    document.add_paragraph("Rake the soil", style="List Number")

    picture = document.add_paragraph()
    picture.add_run().add_picture(BytesIO(png()), width=Inches(1))
    document.add_paragraph("A seed tray, seen from above.", style="Caption")

    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Plant"
    table.cell(0, 1).text = "Month"
    table.cell(1, 0).text = "Peas"
    table.cell(1, 1).text = "March"

    document.add_heading("Summer", level=1)
    quote = document.add_paragraph("Water early, water deep.", style="Quote")
    quote.runs[0].italic = True
    page = document.add_paragraph("This is page ")
    add_page_field(page)
    page.add_run(" of the notebook.")
    document.add_paragraph("   ")  # whitespace only: not a block

    out.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(out))
    return out
