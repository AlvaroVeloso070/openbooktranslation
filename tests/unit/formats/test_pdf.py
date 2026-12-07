"""PDF: mapping docling's document to a Book, conversion to EPUB, choosing the reader.

The mapping is tested on docling's recorded export of the sample PDF (and on small synthetic
documents); the conversion runs on a fake docling. Real conversions:
``tests/integration/formats/test_pdf_docling.py`` (opt-in ``pdf`` marker). The built-in reader
has its own tests: ``test_pdf_basic.py``.
"""

from __future__ import annotations

import base64
import zipfile
from pathlib import Path
from typing import Any

import pytest

from openbooktranslation.formats import pdf
from openbooktranslation.formats.base import detect_format, get_format, output_formats, read_book
from openbooktranslation.formats.epub.ereader import inspect_epub
from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.formats.errors import (
    InvalidBookError,
    MissingExtraError,
    UnsupportedBookError,
)
from openbooktranslation.formats.pdf import convert_pdf, load_pdf, map_docling, read_pdf, write_pdf
from openbooktranslation.model import Book
from openbooktranslation.placeholders import strip_placeholders
from tests.helpers import fake_docling
from tests.helpers.docx import png
from tests.helpers.fake_docling import sample_exports, write_fake_pdf
from tests.helpers.pdf import RUNNING_HEADER, build_sample_pdf

PNG_URI = "data:image/png;base64," + base64.b64encode(png()).decode()


def texts(book: Book) -> list[list[str]]:
    return [[strip_placeholders(b.source) for b in d.blocks] for d in book.documents]


# ---------------------------------------------------------------- the recorded sample


@pytest.fixture
def sample_book() -> pdf.PdfContent:
    return map_docling(sample_exports(), name="sample", title="The Lighthouse Keeper")


def test_chapters_come_from_the_headings(sample_book: pdf.PdfContent) -> None:
    book = sample_book.book

    assert book.format == "pdf"
    assert book.title == "The Lighthouse Keeper"
    assert [(d.href, d.title) for d in book.documents] == [
        ("main-0000", "Chapter One"),
        ("main-0001", "Chapter Two"),
    ]
    assert [b.kind for b in book.documents[1].blocks] == [
        "heading",
        "paragraph",
        "paragraph",
        "paragraph",
    ]


def test_running_headers_and_page_numbers_are_removed(sample_book: pdf.PdfContent) -> None:
    all_text = " ".join(t for doc in texts(sample_book.book) for t in doc)

    assert RUNNING_HEADER not in all_text
    assert not any(t.strip().isdigit() for doc in texts(sample_book.book) for t in doc)


def test_footnotes_go_to_the_end_of_their_chapter(sample_book: pdf.PdfContent) -> None:
    first = sample_book.book.documents[0].blocks

    assert first[-1].locator == "/html[1]/body[1]/aside[1]/p[1]"
    assert first[-1].source.startswith("1 The first keeper's logbook")
    assert sum(1 for b in first if "/aside[" in b.locator) == 1


def test_images_are_extracted_with_their_caption(sample_book: pdf.PdfContent) -> None:
    blocks = sample_book.book.documents[0].blocks
    figure = next(b for b in blocks if b.locator.endswith("/figure[1]#0"))
    caption = next(b for b in blocks if b.locator.endswith("/figure[1]/figcaption[1]"))

    assert figure.source == "⟦1/⟧"
    assert figure.tokens == 0
    assert figure.spans[0].tag == "img"
    key = figure.spans[0].attrs["src"]
    assert key == "images/image-0001.png"
    assert sample_book.images[key].startswith(b"\x89PNG")
    assert caption.kind == "caption"
    assert caption.source == "Figure 1. The lamp at dusk."
    assert blocks.index(caption) == blocks.index(figure) + 1


# ---------------------------------------------------------------- synthetic documents


def text_item(
    ref: int,
    text: str,
    label: str = "text",
    *,
    page: int = 1,
    top: float = 600,
    bottom: float | None = None,
    origin: str = "BOTTOMLEFT",
    layer: str = "body",
    **extra: Any,
) -> dict[str, Any]:
    return {
        "self_ref": f"#/texts/{ref}",
        "label": label,
        "text": text,
        "content_layer": layer,
        "children": [],
        "prov": [
            {
                "page_no": page,
                "bbox": {
                    "l": 72,
                    "t": top,
                    "r": 500,
                    "b": bottom if bottom is not None else top - 12,
                    "coord_origin": origin,
                },
            }
        ],
        **extra,
    }


def doc(
    texts_: list[dict[str, Any]],
    body: list[str],
    *,
    groups: list[dict[str, Any]] | None = None,
    pictures: list[dict[str, Any]] | None = None,
    tables: list[dict[str, Any]] | None = None,
    pages: int = 3,
) -> dict[str, Any]:
    return {
        "body": {"self_ref": "#/body", "children": [{"$ref": ref} for ref in body]},
        "texts": texts_,
        "groups": groups or [],
        "pictures": pictures or [],
        "tables": tables or [],
        "pages": {str(n): {"size": {"width": 612, "height": 800}} for n in range(1, pages + 1)},
    }


def test_lists_tables_inline_groups_and_code() -> None:
    items = [
        text_item(0, "Title Page", "title"),
        text_item(1, "Part", "section_header", level=1),
        text_item(2, "first", "list_item"),
        text_item(3, "second", "list_item"),
        text_item(4, "one", "list_item", enumerated=True),
        text_item(5, "Bold", formatting={"bold": True, "italic": False}),
        text_item(6, "and a link", hyperlink="https://example.org"),
        text_item(7, "x = 1", "code", orig="x  =  1"),
        text_item(8, "Table 1. Numbers", "caption"),
        text_item(9, "Sub", "section_header", level=2),
        text_item(10, "E=mc2", "formula"),
        text_item(11, "", "text"),
        text_item(12, "H", formatting={"script": "sub", "underline": True, "strikethrough": True}),
        text_item(13, "x", formatting={"script": "super"}),
        text_item(14, "lonely item", "list_item"),
    ]
    groups = [
        {
            "self_ref": "#/groups/0",
            "label": "list",
            "children": [{"$ref": "#/texts/2"}, {"$ref": "#/texts/3"}],
        },
        {"self_ref": "#/groups/1", "label": "ordered_list", "children": [{"$ref": "#/texts/4"}]},
        {
            "self_ref": "#/groups/2",
            "label": "inline",
            "children": [{"$ref": "#/texts/5"}, {"$ref": "#/texts/6"}, {"$ref": "#/texts/11"}],
        },
        {"self_ref": "#/groups/3", "label": "inline", "children": [{"$ref": "#/texts/11"}]},
        {"self_ref": "#/groups/4", "label": "section", "children": [{"$ref": "#/texts/9"}]},
        {
            "self_ref": "#/groups/5",
            "label": "inline",
            "children": [{"$ref": "#/texts/12"}, {"$ref": "#/texts/13"}],
        },
    ]
    tables = [
        {
            "self_ref": "#/tables/0",
            "label": "table",
            "captions": [{"$ref": "#/texts/8"}],
            "children": [{"$ref": "#/texts/8"}],
            "prov": [],
            "data": {
                "table_cells": [
                    {"text": "B", "start_row_offset_idx": 1, "start_col_offset_idx": 0},
                    {
                        "text": "Head",
                        "start_row_offset_idx": 0,
                        "start_col_offset_idx": 0,
                        "column_header": True,
                    },
                    {"text": "", "start_row_offset_idx": 1, "start_col_offset_idx": 1},
                    {"text": "B again", "start_row_offset_idx": 1, "start_col_offset_idx": 0},
                    "not a cell",
                ]
            },
        }
    ]
    data = doc(
        items,
        [
            "#/texts/0",
            "#/texts/1",
            "#/groups/0",
            "#/groups/1",
            "#/groups/2",
            "#/groups/3",
            "#/texts/7",
            "#/tables/0",
            "#/groups/4",
            "#/texts/10",
            "#/groups/5",
            "#/texts/14",
            "#/texts/99",
            "#/nowhere/x",
        ],
        groups=groups,
        tables=tables,
    )

    book = map_docling([data], name="synthetic").book

    assert book.title == "Title Page"
    assert [d.title for d in book.documents] == ["Title Page", "Part"]
    part = book.documents[1].blocks
    assert [(b.kind, b.locator.removeprefix("/html[1]/body[1]")) for b in part] == [
        ("heading", "/h2[1]"),
        ("list_item", "/ul[1]/li[1]"),
        ("list_item", "/ul[1]/li[2]"),
        ("list_item", "/ol[1]/li[1]"),
        ("paragraph", "/p[1]"),
        ("other", "/pre[1]"),
        ("caption", "/table[1]/caption[1]"),
        ("table_cell", "/table[1]/tr[1]/th[1]"),
        ("table_cell", "/table[1]/tr[2]/td[1]"),
        ("heading", "/h3[1]"),
        ("other", "/pre[2]"),
        ("paragraph", "/p[2]"),
        ("list_item", "/ul[2]/li[1]"),
    ]
    inline = part[4]
    assert inline.source == "⟦1⟧Bold⟦/1⟧ ⟦2⟧and a link⟦/2⟧"
    assert [(s.tag, s.attrs) for s in inline.spans] == [
        ("strong", {}),
        ("a", {"href": "https://example.org"}),
    ]
    assert part[5].source == "x = 1"
    assert part[8].source == "B"
    assert part[11].source == "⟦1⟧⟦2⟧⟦3⟧H⟦/3⟧⟦/2⟧⟦/1⟧ ⟦4⟧x⟦/4⟧"
    assert [s.tag for s in part[11].spans] == ["sub", "u", "s", "sup"]


def test_running_headers_in_the_body_and_margin_page_numbers() -> None:
    items = [
        text_item(0, "Chapter 1", "section_header", level=1, page=1, top=700),
        text_item(1, "My Book - page 1", page=1, top=790),
        text_item(2, "Body one.", page=1, top=600),
        text_item(3, "My Book - page 2", page=2, top=790),
        text_item(4, "Body two.", page=2, top=600),
        text_item(5, "My Book - page 3", page=3, top=790),
        text_item(6, "iv", page=3, top=30),
        text_item(7, "42", page=3, top=400),  # a number in the middle of a page is text
        text_item(8, "7", page=2, top=50, origin="TOPLEFT", bottom=62),  # TOPLEFT: near the top
        text_item(9, "Furniture", layer="furniture"),
        text_item(10, "Header", "page_header"),
    ]
    data = doc(items, [f"#/texts/{n}" for n in range(11)])

    book = map_docling([data], name="headers").book

    assert texts(book) == [["Chapter 1", "Body one.", "Body two.", "42"]]


def test_footnote_heuristics() -> None:
    items = [
        text_item(0, "Text with a note.1", page=1, top=600),
        text_item(1, "1 The note itself.", page=1, top=100),
        text_item(2, "2 A footnote label.", "footnote", page=1, top=90),
        text_item(3, "3 Not a note: text follows below it.", page=2, top=100),
        text_item(4, "Bottom paragraph.", page=2, top=60),
        text_item(5, "No marker at the bottom.", page=2, top=40),
    ]
    data = doc(items, [f"#/texts/{n}" for n in range(6)])

    blocks = map_docling([data], name="notes").book.documents[0].blocks

    assert [(b.source, b.locator.removeprefix("/html[1]/body[1]")) for b in blocks] == [
        ("Text with a note.1", "/p[1]"),
        ("3 Not a note: text follows below it.", "/p[2]"),
        ("Bottom paragraph.", "/p[3]"),
        ("No marker at the bottom.", "/p[4]"),
        ("1 The note itself.", "/aside[1]/p[1]"),
        ("2 A footnote label.", "/aside[1]/p[2]"),
    ]


def test_pictures_captions_and_bad_images() -> None:
    items = [
        text_item(0, "Docling caption", "caption"),
        text_item(1, "Fig. 2: after the picture"),
        text_item(2, "An unattached caption", "caption"),
        text_item(3, "Plain text after a picture"),
        text_item(4, "Label inside a chart"),
    ]
    pictures = [
        {
            "self_ref": "#/pictures/0",
            "captions": [{"$ref": "#/texts/0"}, {"$ref": "#/texts/77"}],
            "children": [{"$ref": "#/texts/0"}],
            "image": {"uri": PNG_URI},
            "prov": [{"page_no": 1, "bbox": {"t": 500, "b": 300}}],
        },
        {"self_ref": "#/pictures/1", "image": {"uri": PNG_URI}},
        {"self_ref": "#/pictures/2", "image": {"uri": "data:image/x-emf;base64,AAAA"}},
        {"self_ref": "#/pictures/3", "image": {"uri": "https://example.org/remote.png"}},
        {"self_ref": "#/pictures/4", "image": {"uri": "data:image/png;base64,@@@"}},
        {
            "self_ref": "#/pictures/5",
            "image": {"uri": PNG_URI},
            "children": [{"$ref": "#/texts/4"}],
        },
        "not a picture",
    ]
    data = doc(
        items,
        [
            "#/pictures/0",
            "#/pictures/1",
            "#/texts/1",
            "#/texts/2",
            "#/pictures/2",
            "#/pictures/3",
            "#/pictures/4",
            "#/texts/3",
            "#/pictures/5",
            "#/pictures/6",
        ],
        pictures=pictures,
    )

    content = map_docling([data], name="pictures")
    blocks = content.book.documents[0].blocks

    assert [
        (b.kind, b.locator.removeprefix("/html[1]/body[1]"), strip_placeholders(b.source))
        for b in blocks
    ] == [
        ("other", "/figure[1]#0", ""),
        ("caption", "/figure[1]/figcaption[1]", "Docling caption"),
        ("other", "/figure[2]#0", ""),
        ("caption", "/figure[2]/figcaption[1]", "Fig. 2: after the picture"),
        ("paragraph", "/p[1]", "An unattached caption"),
        ("paragraph", "/p[2]", "Plain text after a picture"),
        ("other", "/figure[3]#0", ""),
        ("paragraph", "/p[3]", "Label inside a chart"),
    ]
    assert blocks[0].spans[0].attrs["alt"] == "Docling caption"
    assert sorted(content.images) == [
        "images/image-0001.png",
        "images/image-0002.png",
        "images/image-0003.png",
    ]


def test_batches_continue_the_same_chapter() -> None:
    first = doc(
        [text_item(0, "Start", "section_header", level=1), text_item(1, "Page one.")],
        ["#/texts/0", "#/texts/1"],
    )
    second = doc(
        [text_item(0, "Page two."), text_item(1, "Next", "section_header", level=1)],
        ["#/texts/0", "#/texts/1"],
    )
    empty: dict[str, Any] = {"body": "not an object", "pages": {"x": {}}}

    book = map_docling([first, empty, second], name="batches", authors=["Ann", " "]).book

    assert texts(book) == [["Start", "Page one.", "Page two."], ["Next"]]
    assert book.authors == ["Ann"]
    assert book.title == "batches"


def test_a_book_without_headings_is_one_document() -> None:
    book = map_docling([doc([text_item(0, "Just text.")], ["#/texts/0"])], name="flat").book

    assert [d.href for d in book.documents] == ["main"]
    assert book.documents[0].title is None


# ---------------------------------------------------------------- conversion (fake docling)


def test_load_pdf_converts_in_batches_and_reports_progress(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = fake_docling.install(monkeypatch)
    source = write_fake_pdf(tmp_path / "book.pdf")
    progress: list[tuple[int, int]] = []

    content = load_pdf(source, progress=lambda done, total: progress.append((done, total)))

    assert [call[1] for call in fake.calls] == [(1, 2), (3, 4)]
    assert progress == [(2, 4), (4, 4)]
    assert content.book.title == "The Lighthouse Keeper"
    assert content.book.authors == ["Ann Keeper", "Bo Lamp"]
    assert len(content.book.documents) == 2
    options = fake.options[0]["pdf"]
    assert options.generate_picture_images is True


def test_read_pdf_through_the_registry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_docling.install(monkeypatch)
    source = write_fake_pdf(tmp_path / "scan")

    assert detect_format(source) == "pdf"
    assert read_book(source).format == "pdf"
    assert read_pdf(source).title == "The Lighthouse Keeper"


def test_convert_pdf_writes_an_untranslated_epub(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_docling.install(monkeypatch)
    out = tmp_path / "book.epub"

    convert_pdf(write_fake_pdf(tmp_path / "book.pdf"), out)

    book = read_epub(out)
    chapters = [d for d in book.documents if d.href.startswith("EPUB/text/")]
    assert [d.title for d in chapters] == ["Chapter One", "Chapter Two"]
    assert book.language is None  # "und" in the package: unknown
    with zipfile.ZipFile(out) as archive:
        assert "EPUB/images/image-0001.png" in archive.namelist()
        assert "EPUB/images/cover.jpg" not in archive.namelist()  # the fake PDF has no pages


def test_metadata_without_title(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = fake_docling.install(monkeypatch)
    fake.metadata = {}

    content = load_pdf(write_fake_pdf(tmp_path / "untitled.pdf"))

    assert content.book.title == "untitled"
    assert content.book.authors == []


@pytest.mark.parametrize(
    ("error", "expected", "match"),
    [
        (
            RuntimeError("Failed to load document (PDFium: Incorrect password error)"),
            UnsupportedBookError,
            "password",
        ),
        (
            RuntimeError("Failed to load document (PDFium: Data format error)"),
            InvalidBookError,
            "not a readable PDF",
        ),
    ],
)
def test_unreadable_pdfs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    error: Exception,
    expected: type[Exception],
    match: str,
) -> None:
    fake = fake_docling.install(monkeypatch)
    fake.open_error = error

    with pytest.raises(expected, match=match):
        load_pdf(write_fake_pdf(tmp_path / "bad.pdf"))


def test_conversion_errors_and_empty_pdfs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = fake_docling.install(monkeypatch)
    source = write_fake_pdf(tmp_path / "bad.pdf")
    fake.convert_error = ValueError("layout model exploded")

    with pytest.raises(InvalidBookError, match=r"docling could not convert bad\.pdf"):
        load_pdf(source)
    fake.pages = 0
    with pytest.raises(InvalidBookError, match="has no pages"):
        load_pdf(source)


# ---------------------------------------------------------------- choosing the reader


def test_without_docling_pdfs_go_to_the_built_in_reader(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_docling.remove(monkeypatch)
    source = build_sample_pdf(tmp_path / "book.pdf")

    book = read_book(source)

    assert pdf.pdf_reader() == "basic"
    assert pdf.pdf_support_available() is True
    assert [d.title for d in book.documents] == ["Chapter One", "Chapter Two"]


def test_the_converted_epub_has_the_first_page_as_its_cover(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_docling.remove(monkeypatch)
    out = tmp_path / "book.epub"

    convert_pdf(build_sample_pdf(tmp_path / "book.pdf"), out)

    found = inspect_epub(out)
    assert found.cover is not None
    assert found.cover.media_type == "image/jpeg"
    assert found.cover.reencoded is False  # rendered ready for e-readers
    assert found.cover_image == "EPUB/images/cover.jpg"
    assert found.cover_page is None  # no page of its own: the text of page 1 stays in place
    chapters = [d for d in read_epub(out).documents if d.href.startswith("EPUB/text/")]
    assert [d.title for d in chapters] == ["Chapter One", "Chapter Two"]


def test_forcing_docling_without_the_extra_asks_to_install_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_docling.force_docling_without_the_extra(monkeypatch)
    source = write_fake_pdf(tmp_path / "book.pdf")

    with pytest.raises(UnsupportedBookError) as info:
        read_book(source)

    assert pdf.pdf_support_available() is False
    assert isinstance(info.value, MissingExtraError)
    assert info.value.reason == "install openbooktranslation[pdf]"
    assert info.value.extra == "pdf"
    assert str(info.value).startswith("install openbooktranslation[pdf]: ")
    assert "OBT_PDF_READER=docling" in str(info.value)


@pytest.mark.parametrize(
    ("installed", "env", "reader"),
    [
        (False, None, "basic"),
        (True, None, "docling"),
        (True, "basic", "basic"),
        (True, " Basic ", "basic"),
        (False, "docling", "docling"),
        (True, "docling", "docling"),
        (False, "pymupdf", "basic"),
        (True, "pymupdf", "docling"),
    ],
)
def test_the_reader_follows_the_installed_packages_and_the_environment(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    installed: bool,
    env: str | None,
    reader: str,
) -> None:
    monkeypatch.setattr(
        pdf.importlib.util, "find_spec", lambda name: object() if installed else None
    )
    if env is not None:
        monkeypatch.setenv(pdf.PDF_READER_ENV, env)

    assert pdf.docling_available() is installed
    assert pdf.pdf_reader() == reader
    assert ("ignoring OBT_PDF_READER" in caplog.text) is (env == "pymupdf")


def test_pdf_output_is_not_supported(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedBookError, match="converted to EPUB at import"):
        write_pdf(tmp_path / "a.pdf", Book(format="pdf", title="x"), {}, tmp_path / "b.pdf", "en")


def test_the_pdf_handler_converts_to_epub() -> None:
    handler = get_format("pdf")

    assert handler.import_as == "epub"
    assert handler.converter is convert_pdf
    assert output_formats("pdf") == ("epub",)


def test_the_sample_pdf_is_a_pdf(tmp_path: Path) -> None:
    path = build_sample_pdf(tmp_path / "noext")

    assert detect_format(path) == "pdf"
    assert path.read_bytes().count(b"/Type /Page ") == 4
