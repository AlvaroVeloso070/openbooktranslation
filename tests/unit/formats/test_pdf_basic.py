"""The built-in PDF reader (pypdfium2): real conversions of PDFs written in code.

Each heuristic gets a small synthetic page (``tests/helpers/pdf.py``): headings from the outline
and from the font size, paragraphs across indents, gaps, columns and pages, lists, code,
inline styles, figures (vector drawings and pictures) and the page furniture.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Any

import pypdf
import pypdfium2
import pytest
from PIL import Image as PilImage

from openbooktranslation.formats import pdf_basic
from openbooktranslation.formats.epub.cover import MAX_HEIGHT, MAX_WIDTH, prepare_cover
from openbooktranslation.formats.errors import InvalidBookError, UnsupportedBookError
from openbooktranslation.formats.pdf_basic import load_basic, render_cover
from openbooktranslation.formats.pdf_entries import PdfContent
from openbooktranslation.model import Block
from openbooktranslation.placeholders import strip_placeholders
from tests.helpers.pdf import (
    LEFT,
    RUNNING_HEADER,
    Bookmark,
    Image,
    Page,
    Text,
    build_pdf,
    build_sample_pdf,
    gradient,
)


def read(tmp_path: Path, pages: list[Page], **kwargs: Any) -> PdfContent:
    return load_basic(build_pdf(pages, tmp_path / "book.pdf", **kwargs))


def blocks(content: PdfContent) -> list[Block]:
    return [b for d in content.book.documents for b in d.blocks]


def _text(block: Block) -> str:
    if block.spans and block.spans[0].tag == "img":
        return "<img>"
    return strip_placeholders(block.source)


def texts(content: PdfContent) -> list[str]:
    """The text of every block; ``<img>`` for a figure."""
    return [_text(b) for b in blocks(content)]


def tags(content: PdfContent) -> list[tuple[str, str]]:
    """``(element, text)`` for every block: ``h2``, ``p``, ``li``, ``pre``, ``figcaption``..."""
    result: list[tuple[str, str]] = []
    for block in blocks(content):
        element = block.locator.split("#")[0].rsplit("/", 1)[-1].split("[")[0]
        result.append((element, _text(block)))
    return result


def lines(page: Page, y: float, rows: list[str], *, x: float = LEFT, **style: Any) -> float:
    """Lines 14 pt apart (11 pt text); returns the next baseline."""
    for row in rows:
        page.texts.append(Text(x, y, row, **style))
        y -= 14
    return y


def png_size(data: bytes) -> tuple[int, int]:
    with PilImage.open(io.BytesIO(data)) as image:
        assert image.format == "PNG"
        return image.size


# ---------------------------------------------------------------- the sample book


def test_the_sample_book(tmp_path: Path) -> None:
    progress: list[tuple[int, int]] = []

    content = load_basic(
        build_sample_pdf(tmp_path / "keeper.pdf"), lambda d, t: progress.append((d, t))
    )

    book = content.book
    assert progress == [(4, 4)]
    assert book.format == "pdf"
    assert book.title == "The Lighthouse Keeper"
    assert [(d.href, d.title) for d in book.documents] == [
        ("main-0000", "Chapter One"),
        ("main-0001", "Chapter Two"),
    ]
    first = [(b.kind, b.locator.removeprefix("/html[1]/body[1]")) for b in book.documents[0].blocks]
    assert first == [
        ("heading", "/h1[1]"),
        ("paragraph", "/p[1]"),
        ("paragraph", "/p[2]"),
        ("paragraph", "/p[3]"),
        ("paragraph", "/p[4]"),
        ("other", "/figure[1]#0"),
        ("caption", "/figure[1]/figcaption[1]"),
        ("paragraph", "/p[5]"),
        ("paragraph", "/aside[1]/p[1]"),
    ]
    text = texts(content)
    assert text[1] == (
        "The keeper climbed the spiral stairs every evening at dusk. He carried a can of oil, a "
        "clean rag and a small notebook in which he wrote down the colour of the sea and the "
        "names of the ships that passed the rock."
    )
    assert "Figure 1. The lamp at dusk." in text
    assert text[8] == "1 The first keeper's logbook was lost in a fire long ago."
    assert not any(RUNNING_HEADER in t for t in text)
    assert not any(t.strip().isdigit() for t in text)  # page numbers

    figure = book.documents[0].blocks[5]
    assert figure.tokens == 0
    assert figure.spans[0].tag == "img"
    assert figure.spans[0].attrs == {
        "src": "images/image-0001.png",
        "alt": "Figure 1. The lamp at dusk.",
    }
    width, height = png_size(content.images["images/image-0001.png"])
    assert (width, height) == (488, 368)  # 240 x 180 pt plus a 2 pt margin, at 2x


def test_title_and_authors_come_from_the_metadata(tmp_path: Path) -> None:
    page = Page()
    lines(page, 700, ["Some text."])

    content = read(tmp_path, [page], title="  ", author="Ann Keeper; Bo Lamp and Cy Wick")

    assert content.book.title == "book"  # no title anywhere: the file name
    assert content.book.authors == ["Ann Keeper", "Bo Lamp", "Cy Wick"]


def test_progress_is_reported_per_batch_of_pages(tmp_path: Path) -> None:
    pages = [Page(texts=[Text(LEFT, 700, f"Page {n} text.")]) for n in range(10)]
    progress: list[tuple[int, int]] = []

    load_basic(build_pdf(pages, tmp_path / "b.pdf"), lambda d, t: progress.append((d, t)))

    assert progress == [(8, 10), (10, 10)]


# ---------------------------------------------------------------- headings


def test_the_outline_gives_the_headings_and_the_chapters(tmp_path: Path) -> None:
    first, second = Page(), Page()
    y = lines(first, 700, ["Part One"])
    y = lines(first, y - 10, ["Opening words of the first part."])
    y = lines(first, y - 10, ["1. Getting started"])
    y = lines(first, y - 10, ["How to begin."])
    lines(first, y - 10, ["A side note"], bold=True)
    y = lines(second, 700, ["Part Two"])
    y = lines(second, y - 10, ["2.1 Details of", "the second part"])
    y = lines(second, y - 10, ["Some details here."])
    second.texts.append(Text(LEFT, y - 10, "2.2 Notes", italic=True))
    second.texts.append(Text(LEFT + 60, y - 10, "[3, c4]"))
    outline = (
        Bookmark("Cover", 0),
        Bookmark("Part One", 0, (Bookmark("1. Getting started", 0),)),
        Bookmark(
            "Part Two",
            1,
            (Bookmark("2.1 Details of the second part", 1), Bookmark("2.2 Notes", 1)),
        ),
    )

    content = read(tmp_path, [first, second], outline=outline)

    assert [d.title for d in content.book.documents] == ["Part One", "Part Two"]
    assert tags(content) == [
        ("h1", "Part One"),
        ("p", "Opening words of the first part."),
        ("h2", "1. Getting started"),
        ("p", "How to begin."),
        ("h3", "A side note"),  # bold, not in the outline: under its deepest level
        ("h1", "Part Two"),
        ("h2", "2.1 Details of the second part"),
        ("p", "Some details here."),
        ("h2", "2.2 Notes"),
        ("p", "[3, c4]"),
    ]


def test_without_an_outline_the_font_size_gives_the_headings(tmp_path: Path) -> None:
    first, second = Page(), Page()
    first.texts.append(Text(LEFT, 700, "Big Title", 24, bold=True))
    y = lines(first, 660, ["The body text of the book, in its usual size."])
    first.texts.append(Text(LEFT, y - 20, "Section A", 16))
    y = lines(first, y - 50, ["More body text under the section."])
    y = lines(first, y - 10, ["Short bold line"], bold=True)
    y = lines(first, y - 10, ["Text again, and more text to make the body size win."])
    lines(first, y - 10, ["A bold sentence that ends with a period."], bold=True)
    second.texts.append(Text(LEFT, 700, "Second Title", 24, bold=True))
    second.texts.append(Text(LEFT, 650, "1-1", 24))
    lines(second, 600, ["The last words of the book, in the body size."])

    content = read(tmp_path, [first, second])

    assert [d.title for d in content.book.documents] == ["Big Title", "Second Title"]
    assert tags(content) == [
        ("h1", "Big Title"),
        ("p", "The body text of the book, in its usual size."),
        ("h2", "Section A"),
        ("p", "More body text under the section."),
        ("h3", "Short bold line"),
        ("p", "Text again, and more text to make the body size win."),
        ("p", "A bold sentence that ends with a period."),
        ("h1", "Second Title"),
        ("p", "1-1"),  # no letters: not a heading
        ("p", "The last words of the book, in the body size."),
    ]


def test_an_outline_title_in_the_page_margin_is_not_furniture(tmp_path: Path) -> None:
    pages = []
    for number in range(1, 4):
        page = Page()
        page.texts.append(Text(LEFT, 760, f"CHAPTER {number}", 11))
        lines(page, 600, [f"The text of chapter {number}."])
        pages.append(page)
    outline = tuple(Bookmark(f"CHAPTER {n}", n - 1) for n in range(1, 4))

    content = read(tmp_path, pages, outline=outline)

    assert [d.title for d in content.book.documents] == ["CHAPTER 1", "CHAPTER 2", "CHAPTER 3"]


def test_a_broken_outline_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(self: Any) -> Any:
        raise RuntimeError("bad outline")

    monkeypatch.setattr(pypdfium2.PdfDocument, "get_toc", broken)
    page = Page()
    lines(page, 700, ["Plain text."])

    with caplog.at_level(logging.INFO):
        content = read(tmp_path, [page], outline=(Bookmark("Plain text.", 0),))

    assert tags(content) == [("p", "Plain text.")]
    assert "ignoring the PDF outline" in caplog.text


# ---------------------------------------------------------------- paragraphs


def test_paragraphs_split_on_indents_and_gaps(tmp_path: Path) -> None:
    page = Page()
    y = lines(page, 700, ["Indented first line of the first paragraph"], x=LEFT + 12)
    y = lines(page, y, ["which goes on here", "and ends here."])
    y = lines(page, y, ["Second paragraph, indented too,"], x=LEFT + 12)
    y = lines(page, y, ["on two lines."])
    y = lines(page, y - 12, ["A block paragraph after a gap,", "with no indent."])

    content = read(tmp_path, [page])

    assert texts(content) == [
        "Indented first line of the first paragraph which goes on here and ends here.",
        "Second paragraph, indented too, on two lines.",
        "A block paragraph after a gap, with no indent.",
    ]


def test_a_paragraph_goes_on_in_the_next_column_and_on_the_next_page(tmp_path: Path) -> None:
    first, second = Page(), Page()
    lines(first, 120, ["The left column ends in the middle of"])
    y = lines(first, 700, ["a sentence that goes on at the top of the right column."], x=320)
    lines(first, y, ["A new paragraph in the right column, which goes on to"], x=332)
    y = lines(second, 700, ["the next page and ends there."])
    lines(second, y - 30, ["Another paragraph."])

    content = read(tmp_path, [first, second])

    assert texts(content) == [
        "The left column ends in the middle of a sentence that goes on at the top of the "
        "right column.",
        "A new paragraph in the right column, which goes on to the next page and ends there.",
        "Another paragraph.",
    ]


def test_words_hyphenated_at_the_end_of_a_line_are_joined(tmp_path: Path) -> None:
    page = Page()
    lines(page, 700, ["The keeper watched a beauti-", "ful evening over the", "calm sea."])

    content = read(tmp_path, [page])

    text = texts(content)[0]
    assert "beautiful evening" in text
    assert text.startswith("The keeper watched a ")
    assert text.endswith("sea.")


def test_lists_and_code(tmp_path: Path) -> None:
    page = Page()
    y = lines(page, 700, ["The keeper's duties:"])
    y = lines(page, y, ["\u2022 trim the wick and polish the"])
    y = lines(page, y, ["great lens every morning;"], x=LEFT + 10)
    y = lines(page, y, ["\u2022 log the ships."])
    y = lines(page, y, ["After the list."])
    y = lines(page, y - 12, ["\u2013 a dashed item"])
    y = lines(page, y - 12, ["def light():", "    return True"], mono=True)

    content = read(tmp_path, [page])

    assert tags(content) == [
        ("p", "The keeper's duties:"),
        ("li", "trim the wick and polish the great lens every morning;"),
        ("li", "log the ships."),
        ("p", "After the list."),
        ("li", "a dashed item"),
        ("pre", "def light(): return True"),
    ]
    items = [b for b in blocks(content) if b.kind == "list_item"]
    assert items[0].locator.endswith("/ul[1]/li[1]")
    assert items[1].locator.endswith("/ul[1]/li[2]")
    assert items[2].locator.endswith("/ul[2]/li[1]")


def test_inline_styles_become_spans(tmp_path: Path) -> None:
    page = Page()
    page.texts.append(Text(LEFT, 700, "The word"))
    page.texts.append(Text(LEFT + 50, 700, "lantern", italic=True))
    page.texts.append(Text(LEFT + 92, 700, "shines and the"))
    page.texts.append(Text(LEFT + 172, 700, "sea", bold=True))
    page.texts.append(Text(LEFT + 194, 700, "is calm."))
    page.texts.append(Text(LEFT, 686, "Energy is E = mc"))
    page.texts.append(Text(LEFT + 83.5, 686, "2", 7, rise=4))  # Helvetica widths
    page.texts.append(Text(LEFT + 94, 686, "and water is H"))
    page.texts.append(Text(LEFT + 164.4, 686, "2", 7, rise=-2))
    page.texts.append(Text(LEFT + 168.4, 686, "O."))
    lines(page, 650, ["Entirely in italics, so no span at all."], italic=True)

    content = read(tmp_path, [page])

    first, second = blocks(content)
    assert first.source == (
        "The word ⟦1⟧lantern⟦/1⟧ shines and the ⟦2⟧sea⟦/2⟧ is calm. "
        "Energy is E = mc⟦3⟧2⟦/3⟧ and water is H⟦4⟧2⟦/4⟧O."
    )
    assert [s.tag for s in first.spans] == ["em", "strong", "sup", "sub"]
    assert second.source == "Entirely in italics, so no span at all."
    assert second.spans == []


def test_text_cleanup() -> None:
    assert pdf_basic._clean("ﬁne ﬂow\x07￾") == "fine flow"


# ---------------------------------------------------------------- figures


def _diagram(page: Page, x: float, y: float, caption: str | None, label_size: float = 8) -> None:
    """A box with an arrow in it (vector drawing) and small labels, then a caption."""
    page.drawings.append(f"{x} {y} 200 100 re S {x + 20} {y + 20} m {x + 180} {y + 80} l S")
    page.drawings.append(f"{x + 170} {y + 70} m {x + 180} {y + 80} l {x + 175} {y + 68} l S")
    page.texts.append(Text(x + 10, y + 80, "Input", label_size))
    page.texts.append(Text(x + 140, y + 10, "Output", label_size))
    page.texts.append(Text(x + 204, y + 50, "side", label_size))  # just outside the box
    if caption is not None:
        page.texts.append(Text(x, y - 16, caption, 9))


def test_a_vector_drawing_with_a_caption_becomes_a_figure(tmp_path: Path) -> None:
    page = Page()
    lines(page, 700, ["Text before the figure."])
    _diagram(page, LEFT, 520, "Figure 2. The machine.")
    lines(page, 460, ["Text after the figure."])

    content = read(tmp_path, [page])

    assert tags(content) == [
        ("p", "Text before the figure."),
        ("figure", "<img>"),
        ("figcaption", "Figure 2. The machine."),
        ("p", "Text after the figure."),
    ]
    width, height = png_size(content.images["images/image-0001.png"])
    assert width > 2 * 215  # the box and the "side" label next to it
    assert height > 2 * 100


def test_a_figure_goes_before_the_text_below_it_in_its_column(tmp_path: Path) -> None:
    page = Page()
    lines(page, 700, ["Left column, top.", "Left column, more."])
    lines(page, 300, ["Left column, bottom."])
    _diagram(page, 320, 560, "Figure 1. On the right.")
    lines(page, 500, ["Right column, under the figure."], x=320)

    content = read(tmp_path, [page])

    assert texts(content) == [
        "Left column, top. Left column, more.",
        "Left column, bottom.",
        "<img>",
        "Figure 1. On the right.",
        "Right column, under the figure.",
    ]


def test_stacked_figures_keep_their_own_captions(tmp_path: Path) -> None:
    page = Page()
    # a curve whose control points reach far below it, into the second figure
    page.drawings.append(f"{LEFT} 600 m {LEFT} 700 {LEFT + 200} 400 {LEFT + 200} 600 c S")
    page.drawings.append(f"{LEFT} 640 m {LEFT + 200} 640 l S {LEFT} 560 m {LEFT} 660 l S")
    page.texts.append(Text(LEFT, 505, "Figure 1. A curve.", 9))
    _diagram(page, LEFT, 380, "Figure 2. A box.")
    lines(page, 300, ["The text after both figures."])

    content = read(tmp_path, [page])

    assert texts(content) == [
        "<img>",
        "Figure 1. A curve.",
        "<img>",
        "Figure 2. A box.",
        "The text after both figures.",
    ]
    assert len(content.images) == 2


def test_a_captionless_diagram_with_small_labels_is_a_figure(tmp_path: Path) -> None:
    page = Page()
    lines(page, 700, ["Some text before the drawing."])
    _diagram(page, LEFT, 500, None)

    content = read(tmp_path, [page])

    assert texts(content) == ["Some text before the drawing.", "<img>"]
    assert blocks(content)[1].spans[0].attrs["alt"] == ""


def test_a_ruled_table_stays_text(tmp_path: Path) -> None:
    page = Page()
    page.drawings.append(f"{LEFT} 560 300 100 re S {LEFT} 610 m {LEFT + 300} 610 l S")
    page.drawings.append(f"{LEFT + 150} 560 m {LEFT + 150} 660 l S")
    page.texts.append(Text(LEFT + 10, 630, "Ship"))
    page.texts.append(Text(LEFT + 160, 630, "Harbour"))
    page.texts.append(Text(LEFT + 10, 580, "Albatross"))
    page.texts.append(Text(LEFT + 160, 580, "Northport"))

    content = read(tmp_path, [page])

    assert content.images == {}
    assert "Albatross" in " ".join(texts(content))


def test_pictures_become_figures_unless_they_are_decoration(tmp_path: Path) -> None:
    pages = []
    for words in ["The sea was calm.", "A ship sailed by.", "Night fell."]:
        page = Page()
        lines(page, 600, [words])
        page.images.append(Image(500, 740, 60, 30, gradient(6, 3)))  # a logo on every page
        page.images.append(Image(LEFT, 300, 10, 10, gradient(2, 2)))  # a tiny ornament
        pages.append(page)
    pages[1].images.append(Image(LEFT, 400, 200, 150, gradient(20, 15)))

    content = read(tmp_path, pages)

    assert texts(content) == ["The sea was calm.", "A ship sailed by.", "<img>", "Night fell."]
    assert list(content.images) == ["images/image-0001.png"]


def test_a_figure_that_cannot_be_rendered_leaves_its_text_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(self: Any, **kwargs: Any) -> Any:
        raise RuntimeError("no memory")

    monkeypatch.setattr(pypdfium2.PdfPage, "render", broken)
    page = Page()
    _diagram(page, LEFT, 520, "Figure 3. Not drawn.")

    content = read(tmp_path, [page])

    assert content.images == {}
    assert ("p", "Figure 3. Not drawn.") in tags(content)
    assert "could not render a figure on page 1" in caplog.text


def test_figures_on_rotated_pages_are_not_cut_out(tmp_path: Path) -> None:
    page = Page(rotate=90)
    _diagram(page, LEFT, 520, "Figure 4. Sideways.")

    content = read(tmp_path, [page])

    assert content.images == {}
    assert ("p", "Figure 4. Sideways.") in tags(content)


# ---------------------------------------------------------------- page furniture


def test_running_headers_and_page_numbers_are_removed(tmp_path: Path) -> None:
    body = ["The keeper rose early.", "He climbed the stairs.", "The lamp was lit at dusk."]
    pages = []
    for number, (roman, words) in enumerate(zip(["iv", "v", "vi"], body, strict=True), start=1):
        page = Page()
        page.texts.append(Text(LEFT, 760, f"{roman}  THE GUIDE", 9))
        page.texts.append(Text(300, 30, str(number), 9))
        lines(page, 700, [words])
        pages.append(page)
    pages[0].texts.insert(0, Text(300, 760, "Only once in the margin", 9))

    content = read(tmp_path, pages)

    assert texts(content) == [
        "Only once in the margin",
        *body,
    ]


# ---------------------------------------------------------------- unreadable PDFs


def test_a_pdf_without_text_needs_ocr(tmp_path: Path) -> None:
    page = Page(images=[Image(0, 0, 612, 792, gradient(30, 40))])

    with pytest.raises(UnsupportedBookError) as info:
        read(tmp_path, [page])

    assert info.value.reason == "scanned"
    assert "openbooktranslation[pdf]" in str(info.value)


def test_an_encrypted_pdf_is_refused(tmp_path: Path) -> None:
    source = build_sample_pdf(tmp_path / "plain.pdf")
    writer = pypdf.PdfWriter(clone_from=pypdf.PdfReader(source))
    writer.encrypt("secret", algorithm="RC4-128")
    locked = tmp_path / "locked.pdf"
    with locked.open("wb") as out:
        writer.write(out)

    with pytest.raises(UnsupportedBookError, match="password-protected"):
        load_basic(locked)


def test_a_broken_pdf_is_invalid(tmp_path: Path) -> None:
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 not really %%EOF")

    with pytest.raises(InvalidBookError, match="not a readable PDF"):
        load_basic(broken)


def test_a_pdf_without_pages_is_invalid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # PDFium refuses to open a PDF with no pages; guard against one that would open anyway
    monkeypatch.setattr(pdf_basic, "document_metadata", lambda document: (0, None, []))

    with pytest.raises(InvalidBookError, match="has no pages"):
        load_basic(build_sample_pdf(tmp_path / "book.pdf"))


# ---------------------------------------------------------------- cover


def jpeg(data: bytes | None) -> PilImage.Image:
    assert data is not None
    image = PilImage.open(io.BytesIO(data))
    assert image.format == "JPEG"
    return image


def test_the_first_page_is_rendered_as_the_cover(tmp_path: Path) -> None:
    data = render_cover(build_sample_pdf(tmp_path / "keeper.pdf"))

    with jpeg(data) as image:
        assert image.mode == "RGB"
        assert image.width == MAX_WIDTH  # a Letter page fills the cover box's width
        assert image.height <= MAX_HEIGHT
        assert round(image.height / image.width, 2) == round(792 / 612, 2)
    assert data is not None
    assert prepare_cover(data).reencoded is False  # already what e-readers want


def test_a_rotated_first_page_fits_the_cover_box(tmp_path: Path) -> None:
    page = Page(rotate=90)
    lines(page, 600, ["A sideways cover."])

    with jpeg(render_cover(build_pdf([page], tmp_path / "sideways.pdf"))) as image:
        assert image.width <= MAX_WIDTH
        assert image.height <= MAX_HEIGHT
        assert image.width > image.height


def test_a_blank_first_page_is_no_cover(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    text = Page()
    lines(text, 600, ["The text starts on page two."])

    with caplog.at_level(logging.INFO):
        assert render_cover(build_pdf([Page(), text], tmp_path / "blank.pdf")) is None

    assert "the first page of blank.pdf is blank" in caplog.text


def test_a_pdf_that_cannot_be_opened_has_no_cover(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 not really %%EOF")

    with caplog.at_level(logging.WARNING):
        assert render_cover(broken) is None

    assert "could not open broken.pdf to render its cover" in caplog.text


def test_a_cover_that_cannot_be_rendered_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(self: Any, **kwargs: Any) -> Any:
        raise RuntimeError("no memory")

    monkeypatch.setattr(pypdfium2.PdfPage, "render", broken)

    with caplog.at_level(logging.WARNING):
        assert render_cover(build_sample_pdf(tmp_path / "keeper.pdf")) is None

    assert "could not render the cover of keeper.pdf: no memory" in caplog.text


def test_a_pdf_without_pages_has_no_cover(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # PDFium refuses to open a PDF with no pages; guard against one that would open anyway
    monkeypatch.setattr(pypdfium2.PdfDocument, "__len__", lambda self: 0)

    assert render_cover(build_sample_pdf(tmp_path / "keeper.pdf")) is None
