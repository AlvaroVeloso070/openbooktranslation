"""DOCX reader, in-place writer and EPUB export."""

from __future__ import annotations

import copy
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

import docx
import pytest
from docx.oxml.ns import qn
from lxml import etree

from openbooktranslation.formats.base import (
    ArchiveLimits,
    FormatOptions,
    detect_format,
    output_formats,
    read_book,
    write_book,
)
from openbooktranslation.formats.docx import (
    read_docx,
    set_docx_metadata,
    write_docx,
    write_docx_as_epub,
)
from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.formats.errors import (
    BookMismatchError,
    BookTooLargeError,
    InvalidBookError,
    UnsupportedBookError,
)
from openbooktranslation.model import Book
from tests.helpers.docx import add_bookmark, add_hyperlink, body_of, build_sample_docx, oxml, png
from tests.helpers.epubcheck import assert_valid_epub

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TARGET = "pt-BR"


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    return build_sample_docx(tmp_path / "in" / "garden.docx")


def by_source(book: Book) -> dict[str, str]:
    return {b.source: b.id for b in book.iter_blocks()}


def prefixed(book: Book) -> dict[str, str]:
    return {b.id: f"[pt] {b.source}" for b in book.iter_blocks()}


def runs(path: Path) -> list[list[tuple[str, str]]]:
    """For every body paragraph: its runs as (text, serialized run properties)."""
    document = docx.Document(str(path))
    result: list[list[tuple[str, str]]] = []
    for p in body_of(document).iter(f"{W}p"):
        row: list[tuple[str, str]] = []
        for run in p.iter(f"{W}r"):
            rpr = run.find(f"{W}rPr")
            props = etree.tostring(rpr, encoding="unicode") if rpr is not None else ""
            text = "".join(t.text or "" for t in run.iter(f"{W}t"))
            row.append((text, props))
        result.append(row)
    return result


# ---------------------------------------------------------------- reading


def test_blocks_and_documents(sample: Path) -> None:
    book = read_docx(sample)

    assert book.format == "docx"
    assert (book.title, book.authors, book.language) == (
        "The Garden Notebook",
        ["A. Gardener"],
        "en-GB",
    )
    assert [(d.href, d.title) for d in book.documents] == [
        ("main-0000", "The Garden Notebook"),
        ("main-0001", "Spring"),
        ("main-0002", "Summer"),
    ]
    blocks = book.iter_blocks()
    assert [(b.kind, b.locator) for b in blocks] == [
        ("heading", "/html[1]/body[1]/h1[1]"),
        ("heading", "/html[1]/body[1]/h1[2]"),
        ("paragraph", "/html[1]/body[1]/p[1]"),
        ("paragraph", "/html[1]/body[1]/p[2]"),
        ("heading", "/html[1]/body[1]/h2[1]"),
        ("list_item", "/html[1]/body[1]/ul[1]/li[1]"),
        ("list_item", "/html[1]/body[1]/ul[1]/li[2]"),
        ("list_item", "/html[1]/body[1]/ol[1]/li[1]"),
        ("list_item", "/html[1]/body[1]/ol[1]/li[2]"),
        ("caption", "/html[1]/body[1]/p[3]"),
        ("table_cell", "/html[1]/body[1]/table[1]/tr[1]/td[1]/p[1]"),
        ("table_cell", "/html[1]/body[1]/table[1]/tr[1]/td[2]/p[1]"),
        ("table_cell", "/html[1]/body[1]/table[1]/tr[2]/td[1]/p[1]"),
        ("table_cell", "/html[1]/body[1]/table[1]/tr[2]/td[2]/p[1]"),
        ("heading", "/html[1]/body[1]/h1[3]"),
        ("paragraph", "/html[1]/body[1]/blockquote[1]/p[1]"),
        ("paragraph", "/html[1]/body[1]/p[4]"),
    ]
    assert [b.id for b in book.documents[1].blocks][:2] == ["0001-00000", "0001-00001"]


def test_runs_with_formatting_become_placeholders(sample: Path) -> None:
    book = read_docx(sample)
    blocks = {f"{b.document_href}{b.locator}": b for b in book.iter_blocks()}

    intro = blocks["main-0001/html[1]/body[1]/p[1]"]
    assert intro.source == (
        "The ⟦1⟧first⟦/1⟧ seeds go in when the ⟦2⟧soil⟦/2⟧ is warm. "
        "See ⟦3⟧the almanac⟦/3⟧ for dates."
    )
    assert [(s.tag, s.void) for s in intro.spans] == [
        ("strong", False),
        ("em", False),
        ("a", False),
    ]
    assert "<w:b/>" in intro.spans[0].attrs["rpr"]
    assert intro.spans[2].attrs["href"] == "https://example.org/almanac"
    assert "Hyperlink" in intro.spans[2].attrs["rpr"]

    tabbed = blocks["main-0001/html[1]/body[1]/p[2]"]
    assert tabbed.source == "Sow⟦1/⟧Water⟦2/⟧Wait for H⟦3⟧2⟦/3⟧O."
    assert [(s.tag, s.void) for s in tabbed.spans] == [("tab", True), ("br", True), ("sub", False)]

    field = blocks["main-0002/html[1]/body[1]/p[4]"]
    assert field.source == "This is page ⟦1/⟧ of the notebook."
    assert field.spans[0].tag == "field"
    assert field.spans[0].attrs == {"text": "7"}
    quote = blocks["main-0002/html[1]/body[1]/blockquote[1]/p[1]"]
    assert quote.source == "Water early, water deep."  # the italic base needs no placeholder


def test_detect_and_dispatch(sample: Path, tmp_path: Path) -> None:
    renamed = tmp_path / "no-extension"
    renamed.write_bytes(sample.read_bytes())

    assert detect_format(sample) == "docx"
    assert detect_format(renamed) == "docx"
    assert read_book(renamed).format == "docx"
    assert output_formats("docx") == ("docx", "epub")


def test_invalid_files(tmp_path: Path) -> None:
    not_zip = tmp_path / "bad.docx"
    not_zip.write_bytes(b"plain text")
    no_word = tmp_path / "other.docx"
    with zipfile.ZipFile(no_word, "w") as archive:
        archive.writestr("hello.txt", "hi")

    with pytest.raises(InvalidBookError, match="not a valid DOCX \\(zip\\)"):
        read_docx(not_zip)
    with pytest.raises(InvalidBookError, match="not a valid DOCX"):
        read_docx(no_word)


def test_archive_limits_apply(sample: Path) -> None:
    options = FormatOptions(limits=ArchiveLimits(max_entries=2))

    with pytest.raises(BookTooLargeError):
        read_docx(sample, options)


def test_headings_from_outline_levels_and_custom_styles(tmp_path: Path) -> None:
    document = docx.Document()
    styles = document.styles
    custom: Any = styles.add_style("Chapter Title", 1)  # paragraph style based on a heading
    custom.base_style = styles["Heading 1"]
    outlined: Any = styles.add_style("Outlined", 1)
    ppr = outlined.element.get_or_add_pPr()
    level = oxml("w:outlineLvl")
    level.set(qn("w:val"), "2")
    ppr.append(level)
    document.add_paragraph("Before any chapter")
    document.add_paragraph("A custom chapter", style="Chapter Title")
    document.add_paragraph("Deep heading", style="Outlined")
    direct = document.add_paragraph("Direct outline")
    direct_level = oxml("w:outlineLvl")
    direct_level.set(qn("w:val"), "1")
    direct._p.get_or_add_pPr().append(direct_level)  # pyright: ignore[reportPrivateUsage]
    numbered = document.add_paragraph("Numbered by hand")
    numpr = oxml("w:numPr")
    for tag, value in (("w:ilvl", "0"), ("w:numId", "0")):
        node = oxml(tag)
        node.set(qn("w:val"), value)
        numpr.append(node)
    numbered._p.get_or_add_pPr().append(numpr)  # pyright: ignore[reportPrivateUsage]
    path = tmp_path / "styles.docx"
    document.save(str(path))

    book = read_docx(path)

    assert [(b.kind, b.locator.rsplit("/", 1)[-1]) for b in book.iter_blocks()] == [
        ("paragraph", "p[1]"),
        ("heading", "h1[1]"),
        ("heading", "h3[1]"),
        ("heading", "h2[1]"),
        ("paragraph", "p[2]"),  # numId 0 means "no numbering"
    ]
    assert len(book.documents) == 2
    assert book.title == "A custom chapter"


def test_metadata_fallbacks(tmp_path: Path) -> None:
    document = docx.Document()
    document.core_properties.title = ""
    document.core_properties.author = ""
    document.core_properties.language = ""
    document.add_paragraph("Only text")
    path = tmp_path / "untitled draft.docx"
    document.save(str(path))

    book = read_docx(path)

    assert book.title == "untitled draft"
    assert book.authors == []
    assert book.documents[0].href == "main"


def test_markers_fields_and_images_inside_text(tmp_path: Path) -> None:
    document = docx.Document()
    p = document.add_paragraph("Start ")
    add_bookmark(p, "middle", at_start=False)
    p.add_run(" end").add_picture(BytesIO(png()))
    proof = oxml("w:proofErr")
    proof.set(qn("w:type"), "spellStart")
    p._p.append(proof)  # pyright: ignore[reportPrivateUsage]
    p.add_run(" after")
    simple = oxml("w:fldSimple")
    simple.set(qn("w:instr"), " DATE ")
    run = oxml("w:r")
    text = oxml("w:t")
    text.text = "today"
    run.append(text)
    simple.append(run)
    p._p.append(simple)  # pyright: ignore[reportPrivateUsage]
    p.add_run(".")
    path = tmp_path / "markers.docx"
    document.save(str(path))

    [block] = read_docx(path).iter_blocks()

    assert block.source == "Start ⟦1/⟧⟦2/⟧ end⟦3/⟧ after⟦4/⟧."
    assert [s.tag for s in block.spans] == ["marker", "marker", "img", "fldSimple"]
    assert block.spans[2].attrs["src"].startswith("word/media/")
    assert block.spans[3].attrs == {"text": "today"}


# ---------------------------------------------------------------- writing


def test_identity_roundtrip_keeps_every_run(sample: Path, tmp_path: Path) -> None:
    book = read_docx(sample)
    out = tmp_path / "identity.docx"

    report = write_docx(sample, book, {b.id: b.source for b in book.iter_blocks()}, out, TARGET)

    assert report.untranslated == []
    assert report.invalid == []
    assert runs(out) == runs(sample)
    assert [b.source for b in read_docx(out).iter_blocks()] == [
        b.source for b in book.iter_blocks()
    ]


def test_prefix_translation_appears_and_keeps_formatting(sample: Path, tmp_path: Path) -> None:
    book = read_docx(sample)
    out = tmp_path / "pt.docx"

    write_docx(sample, book, prefixed(book), out, TARGET)

    again = read_docx(out)
    assert [b.source for b in again.iter_blocks()] == [
        f"[pt] {b.source}" for b in book.iter_blocks()
    ]
    assert [[s.attrs for s in b.spans] for b in again.iter_blocks()] == [
        [s.attrs for s in b.spans] for b in book.iter_blocks()
    ]
    # Run properties per text: the formatted words keep exactly their original properties.
    before = {text: props for row in runs(sample) for text, props in row}
    after = {text: props for row in runs(out) for text, props in row}
    for word in ("first", "soil", "the almanac", "2"):
        assert after[word] == before[word], word
    assert "<w:vertAlign" in after["2"]
    document = docx.Document(str(out))
    body = body_of(document)
    assert len(list(body.iter(f"{W}drawing"))) == 1
    assert len(list(body.iter(f"{W}hyperlink"))) == 1
    assert [n.text for n in body.iter(f"{W}instrText")] == [" PAGE "]
    assert len(list(body.iter(f"{W}tab"))) == 1
    marked = body.find(f".//{W}bookmarkStart/..")
    assert marked is not None
    assert [etree.QName(c).localname for c in marked][:3] == ["bookmarkStart", "bookmarkEnd", "r"]


def test_moved_placeholders_follow_the_translation(sample: Path, tmp_path: Path) -> None:
    book = read_docx(sample)
    intro = book.documents[1].blocks[1]
    out = tmp_path / "moved.docx"
    translation = "Veja ⟦3⟧o almanaque⟦/3⟧: as ⟦1⟧primeiras⟦/1⟧ sementes, ⟦2⟧solo⟦/2⟧ quente."

    write_docx(sample, book, {intro.id: translation}, out, TARGET)

    again = read_docx(out).documents[1].blocks[1]
    # Placeholders are numbered in document order when the file is read again.
    assert again.source == (
        "Veja ⟦1⟧o almanaque⟦/1⟧: as ⟦2⟧primeiras⟦/2⟧ sementes, ⟦3⟧solo⟦/3⟧ quente."
    )
    assert [s.tag for s in again.spans] == ["a", "strong", "em"]
    texts = [text for text, _ in runs(out)[2]]
    assert texts == [
        "Veja ",
        "o almanaque",
        ": as ",
        "primeiras",
        " sementes, ",
        "solo",
        " quente.",
    ]


def test_language_is_set(sample: Path, tmp_path: Path) -> None:
    book = read_docx(sample)
    out = tmp_path / "lang.docx"

    write_docx(sample, book, {}, out, TARGET)

    document = docx.Document(str(out))
    assert document.core_properties.language == TARGET
    defaults = document.styles.element.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr/{W}lang")
    assert defaults is not None
    assert defaults.get(f"{W}val") == TARGET
    assert read_docx(out).language == TARGET


def test_language_on_runs_and_missing_defaults(tmp_path: Path) -> None:
    document = docx.Document()
    styles = document.styles.element
    for node in styles.findall(f"{W}docDefaults"):
        styles.remove(node)
    p = document.add_paragraph()
    run = p.add_run("Bonjour")
    lang = oxml("w:lang")
    lang.set(qn("w:val"), "fr-FR")
    run._r.get_or_add_rPr().append(lang)  # pyright: ignore[reportPrivateUsage]
    p.add_run(" tout le monde")
    path = tmp_path / "fr.docx"
    document.save(str(path))
    book = read_docx(path)
    [block] = book.iter_blocks()
    out = tmp_path / "out.docx"

    write_docx(path, book, {block.id: "⟦1⟧Hello⟦/1⟧ everyone"}, out, "en")

    written = docx.Document(str(out))
    langs = [n.get(f"{W}val") for n in body_of(written).iter(f"{W}lang")]
    assert langs == ["en"]
    assert written.styles.element.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr/{W}lang") is not None


def test_untranslated_invalid_and_unchanged(
    sample: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    book = read_docx(sample)
    ids = by_source(book)
    intro_id = next(b.id for b in book.iter_blocks() if b.source.startswith("The ⟦1⟧"))
    out = tmp_path / "partial.docx"

    report = write_docx(
        sample,
        book,
        {ids["Spring"]: "Primavera", ids["Tools"]: "Tools", intro_id: "⟦1⟧broken"},
        out,
        TARGET,
    )

    assert report.invalid == [intro_id]
    assert ids["Spring"] not in report.untranslated
    assert ids["Tools"] not in report.untranslated  # unchanged, not untranslated
    assert len(report.untranslated) == len(book.iter_blocks()) - 3
    sources = [b.source for b in read_docx(out).iter_blocks()]
    assert "Primavera" in sources
    assert next(s for s in sources if s.startswith("The ⟦1⟧"))
    assert "invalid translation" in caplog.text


def test_a_mismatched_book_is_rejected(sample: Path, tmp_path: Path) -> None:
    book = read_docx(sample)
    first = book.documents[0].blocks[0]
    changed = book.model_copy(deep=True)
    changed.documents[0].blocks[0] = first.model_copy(update={"source": "Other"})
    shorter = book.model_copy(deep=True)
    shorter.documents[2].blocks.pop()

    with pytest.raises(BookMismatchError, match="does not match"):
        write_docx(sample, changed, {}, tmp_path / "a.docx", TARGET)
    with pytest.raises(BookMismatchError, match="does not match"):
        write_docx(sample, shorter, {}, tmp_path / "b.docx", TARGET)


def test_hyperlink_with_mixed_formatting_and_anchor(tmp_path: Path) -> None:
    document = docx.Document()
    p = document.add_paragraph("See ")
    add_hyperlink(p, "plain", "https://example.org/a")
    add_hyperlink(p, "slanted", "https://example.org/b", italic=True)
    anchor = oxml("w:hyperlink")
    anchor.set(qn("w:anchor"), "notes")
    inner = copy.deepcopy(p._p.findall(qn("w:hyperlink"))[0][0])  # pyright: ignore[reportPrivateUsage]
    anchor.append(inner)
    second = copy.deepcopy(inner)
    second_rpr = second.find(qn("w:rPr"))
    assert second_rpr is not None
    second_rpr.append(oxml("w:b"))
    anchor.append(second)
    p._p.append(anchor)  # pyright: ignore[reportPrivateUsage]
    path = tmp_path / "links.docx"
    document.save(str(path))

    [block] = read_docx(path).iter_blocks()

    assert block.source == "See ⟦1⟧plain⟦/1⟧⟦2⟧slanted⟦/2⟧⟦3⟧plain⟦4⟧plain⟦/4⟧⟦/3⟧"
    assert [s.attrs.get("href") for s in block.spans] == [
        "https://example.org/a",
        "https://example.org/b",
        "#notes",
        None,
    ]
    out = tmp_path / "out.docx"
    book = read_docx(path)
    write_docx(path, book, {block.id: "Veja ⟦1⟧A⟦/1⟧⟦2⟧B⟦/2⟧⟦3⟧C⟦4⟧D⟦/4⟧⟦/3⟧"}, out, TARGET)
    assert read_docx(out).iter_blocks()[0].source == "Veja ⟦1⟧A⟦/1⟧⟦2⟧B⟦/2⟧⟦3⟧C⟦4⟧D⟦/4⟧⟦/3⟧"


def test_tables_content_controls_and_nested_tables(tmp_path: Path) -> None:
    document = docx.Document()
    table = document.add_table(rows=1, cols=1)
    cell = table.cell(0, 0)
    cell.text = "Outer"
    nested = cell.add_table(rows=1, cols=2)
    nested.cell(0, 0).text = "Inner A"
    nested.cell(0, 1).text = "Inner B"
    sdt = oxml("w:sdt")
    content = oxml("w:sdtContent")
    sdt.append(content)
    para = document.add_paragraph("In a content control")
    content.append(para._p)  # pyright: ignore[reportPrivateUsage]
    body_of(document).insert(len(body_of(document)) - 1, sdt)
    document.add_paragraph("A list in a table", style="List Bullet")
    path = tmp_path / "tables.docx"
    document.save(str(path))

    book = read_docx(path)

    assert [(b.kind, b.locator) for b in book.iter_blocks()] == [
        ("table_cell", "/html[1]/body[1]/table[1]/tr[1]/td[1]/p[1]"),
        ("table_cell", "/html[1]/body[1]/table[1]/tr[1]/td[1]/table[1]/tr[1]/td[1]/p[1]"),
        ("table_cell", "/html[1]/body[1]/table[1]/tr[1]/td[1]/table[1]/tr[1]/td[2]/p[1]"),
        ("paragraph", "/html[1]/body[1]/p[1]"),
        ("list_item", "/html[1]/body[1]/ul[1]/li[1]"),
    ]
    out = tmp_path / "out.docx"
    write_docx(path, book, prefixed(book), out, TARGET)
    assert [b.source for b in read_docx(out).iter_blocks()][3] == "[pt] In a content control"


# ---------------------------------------------------------------- EPUB export


def test_docx_exports_to_epub_with_images(sample: Path, tmp_path: Path) -> None:
    book = read_docx(sample)
    out = tmp_path / "garden.epub"

    report = write_book(sample, book, prefixed(book), out, TARGET, output_format="epub")

    assert report.untranslated == []
    epub = read_epub(out)
    chapters = [d for d in epub.documents if d.href.startswith("EPUB/text/")]
    assert len(chapters) == 3
    assert chapters[1].blocks[0].source == "[pt] Spring"
    with zipfile.ZipFile(out) as archive:
        images = [n for n in archive.namelist() if n.startswith("EPUB/images/")]
        chapter = archive.read("EPUB/text/chapter-0002.xhtml").decode()
    assert images == ["EPUB/images/image1.png"]
    assert '<figure><img src="../images/image1.png" alt=""/></figure>' in chapter
    assert "<strong>first</strong>" in chapter


def test_unsupported_output_format(sample: Path, tmp_path: Path) -> None:
    book = read_docx(sample)

    with pytest.raises(UnsupportedBookError, match="cannot be written as md"):
        write_book(sample, book, {}, tmp_path / "x.md", TARGET, output_format="md")


def test_epub_export_checks_the_book(sample: Path, tmp_path: Path) -> None:
    book = read_docx(sample)
    changed = book.model_copy(deep=True)
    changed.documents[0].blocks[0] = (
        changed.documents[0].blocks[0].model_copy(update={"source": "X"})
    )

    with pytest.raises(BookMismatchError):
        write_docx_as_epub(sample, changed, {}, tmp_path / "x.epub", TARGET)


@pytest.mark.epubcheck
@pytest.mark.slow
def test_docx_epub_export_is_valid(sample: Path, tmp_path: Path) -> None:
    book = read_docx(sample)
    out = tmp_path / "garden.epub"
    write_docx_as_epub(sample, book, prefixed(book), out, TARGET)

    assert_valid_epub(out)


# ---------------------------------------------------------------- translated title (E16)


def test_set_docx_metadata_round_trips(tmp_path: Path) -> None:
    path = build_sample_docx(tmp_path / "garden.docx")
    before = read_docx(path)

    set_docx_metadata(path, title="O Caderno do Jardim", authors=["Ana Jardim", "Bia Flor"])

    book = read_docx(path)
    assert (book.title, book.authors) == ("O Caderno do Jardim", ["Ana Jardim", "Bia Flor"])
    assert [b.source for b in book.iter_blocks()] == [b.source for b in before.iter_blocks()]


def test_set_docx_metadata_fits_the_core_property_limit(tmp_path: Path) -> None:
    path = build_sample_docx(tmp_path / "garden.docx")

    set_docx_metadata(path, title="T" * 400, authors=["A" * 200, "B" * 200])

    core = docx.Document(str(path)).core_properties
    assert core.title == "T" * 255
    assert core.author == ("A" * 200 + "; " + "B" * 200)[:255]


def test_set_docx_metadata_refuses_a_broken_file(tmp_path: Path) -> None:
    path = tmp_path / "broken.docx"
    path.write_bytes(b"not a zip")

    with pytest.raises(InvalidBookError):
        set_docx_metadata(path, title="T", authors=[])
