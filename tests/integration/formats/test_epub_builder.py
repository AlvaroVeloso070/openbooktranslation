"""EPUB builder: structure, metadata, inline spans, translations, images, epubcheck."""

from __future__ import annotations

import logging
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from lxml import etree

from openbooktranslation.formats.docx import read_docx, write_docx_as_epub
from openbooktranslation.formats.epub.builder import (
    build_epub,
    docx_formatting,
    parse_locator,
    write_built_epub,
)
from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.formats.pdf import map_docling
from openbooktranslation.formats.text import read_md, read_txt
from openbooktranslation.model import Block, BlockKind, Book, Document, InlineSpan
from openbooktranslation.placeholders import PlaceholderError, strip_placeholders
from openbooktranslation.xmlutil import XHTML_NS
from tests.helpers.books import EPUB_TREES, TEXTS
from tests.helpers.books import build_epub as build_fixture_epub
from tests.helpers.docx import build_sample_docx, png
from tests.helpers.epubcheck import assert_valid_epub
from tests.helpers.fake_docling import sample_exports

MODIFIED = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
X = f"{{{XHTML_NS}}}"
NS = {
    "x": XHTML_NS,
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
}
W_RPR = '<w:rPr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">{}</w:rPr>'


def block(
    doc: int,
    seq: int,
    locator: str,
    source: str,
    kind: BlockKind = "paragraph",
    spans: list[InlineSpan] | None = None,
) -> Block:
    return Block(
        id=f"{doc:04d}-{seq:05d}",
        document_href=f"d{doc}",
        seq=seq,
        locator=locator,
        kind=kind,
        source=source,
        spans=spans or [],
        tokens=1,
    )


def body(path: str) -> str:
    return f"/html[1]/body[1]{path}"


def sample_book() -> tuple[Book, dict[str, bytes]]:
    """Two chapters covering every structure the builder knows."""
    first = [
        block(0, 0, body("/h1[1]"), "Chapter ⟦1⟧One⟦/1⟧", "heading", [InlineSpan(n=1, tag="em")]),
        block(
            0,
            1,
            body("/p[1]"),
            "Read ⟦1⟧this⟦/1⟧ and ⟦2⟧that⟦/2⟧ at ⟦3⟧the site⟦/3⟧.⟦4/⟧Next line ⟦5/⟧.",
            spans=[
                InlineSpan(n=1, tag=f"{X}strong"),
                InlineSpan(n=2, tag="i"),
                InlineSpan(
                    n=3, tag=f"{X}a", attrs={"href": "https://example.org/", "title": "Site"}
                ),
                InlineSpan(n=4, tag=f"{X}br", void=True),
                InlineSpan(
                    n=5, tag="img", attrs={"src": "media/dot.png", "alt": "a dot"}, void=True
                ),
            ],
        ),
        block(0, 2, body("/ul[1]/li[1]"), "First item", "list_item"),
        block(0, 3, body("/ul[1]/li[2]"), "Second item", "list_item"),
        block(0, 4, body("/ol[1]/li[1]"), "Step", "list_item"),
        block(0, 5, body("/table[1]/caption[1]"), "Plants", "caption"),
        block(0, 6, body("/table[1]/tr[1]/th[1]"), "Name", "table_cell"),
        block(0, 7, body("/table[1]/tr[2]/td[1]"), "Pea", "table_cell"),
        block(
            0,
            8,
            body("/figure[1]#0"),
            "⟦1/⟧",
            "other",
            [InlineSpan(n=1, tag="img", attrs={"src": "media/dot.png"}, void=True)],
        ),
        block(0, 9, body("/figure[1]/figcaption[1]"), "A dot", "caption"),
        block(0, 10, body("/blockquote[1]/p[1]"), "A quotation", "paragraph"),
        block(0, 11, body("/pre[1]"), "x = 1", "other"),
        block(0, 12, body("/aside[1]/p[1]"), "1 A footnote.", "paragraph"),
    ]
    second = [
        block(1, 0, body("/section[1]/h2[1]"), "Two", "heading"),
        block(1, 1, body("/section[1]#0"), "Loose text", "other"),
        block(1, 2, body("/section[1]/p[1]"), "Inside", "paragraph"),
        block(1, 3, "/html[1]/body[1]/nav[1]/ol[1]/li[1]/a[1]", "Toc", "toc_label"),
    ]
    nav_only = [block(2, 0, body("/nav[1]/ol[1]/li[1]/a[1]"), "One", "toc_label")]
    book = Book(
        format="docx",
        title="A Sample",
        authors=["Ann Author", "Bo Writer"],
        language="en",
        documents=[
            Document(index=0, href="d0", title="Chapter One", blocks=first),
            Document(index=1, href="d1", title=None, blocks=second),
            Document(index=2, href="nav", blocks=nav_only),
        ],
    )
    return book, {"media/dot.png": png()}


def entries(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def xml(data: bytes) -> etree._Element:  # pyright: ignore[reportPrivateUsage]
    return etree.fromstring(data)


def chapter(path: Path, number: int) -> etree._Element:  # pyright: ignore[reportPrivateUsage]
    return xml(entries(path)[f"EPUB/text/chapter-{number:04d}.xhtml"])


def text_of(node: etree._Element) -> str:  # pyright: ignore[reportPrivateUsage]
    return "".join(node.itertext())


@pytest.fixture
def built(tmp_path: Path) -> Path:
    book, resources = sample_book()
    out = tmp_path / "built.epub"
    build_epub(book, {}, out, "pt-BR", resources=resources, modified=MODIFIED)
    return out


# ---------------------------------------------------------------- package


def test_packaging_mimetype_first_and_stored(built: Path) -> None:
    with zipfile.ZipFile(built) as archive:
        first = archive.infolist()[0]
        names = archive.namelist()

    assert first.filename == "mimetype"
    assert first.compress_type == zipfile.ZIP_STORED
    assert names[1:] == [
        "META-INF/container.xml",
        "EPUB/package.opf",
        "EPUB/nav.xhtml",
        "EPUB/style.css",
        "EPUB/text/chapter-0001.xhtml",
        "EPUB/text/chapter-0002.xhtml",
        "EPUB/images/dot.png",
    ]


def test_opf_metadata_manifest_and_spine(built: Path) -> None:
    opf = xml(entries(built)["EPUB/package.opf"])

    assert opf.get("version") == "3.0"
    assert opf.xpath("//dc:title/text()", namespaces=NS) == ["A Sample"]
    assert opf.xpath("//dc:creator/text()", namespaces=NS) == ["Ann Author", "Bo Writer"]
    assert opf.xpath("//dc:language/text()", namespaces=NS) == ["pt-BR"]
    identifier = opf.xpath("//dc:identifier/text()", namespaces=NS)
    assert len(identifier) == 1
    assert str(identifier[0]).startswith("urn:uuid:")
    assert opf.xpath("//opf:meta[@property='dcterms:modified']/text()", namespaces=NS) == [
        "2026-12-04T12:00:00Z"
    ]
    items = {
        item.get("href"): (item.get("media-type"), item.get("properties"))
        for item in opf.iterfind(".//opf:item", NS)
    }
    assert items == {
        "nav.xhtml": ("application/xhtml+xml", "nav"),
        "style.css": ("text/css", None),
        "text/chapter-0001.xhtml": ("application/xhtml+xml", None),
        "text/chapter-0002.xhtml": ("application/xhtml+xml", None),
        "images/dot.png": ("image/png", None),
    }
    assert [i.get("idref") for i in opf.iterfind(".//opf:itemref", NS)] == ["c0001", "c0002"]


def test_the_identifier_is_stable(tmp_path: Path) -> None:
    book, resources = sample_book()
    one, two = tmp_path / "1.epub", tmp_path / "2.epub"
    build_epub(book, {}, one, "pt-BR", resources=resources, modified=MODIFIED)
    build_epub(book, {}, two, "pt-BR", resources=resources, modified=MODIFIED)

    assert entries(one) == entries(two)


def test_nav_lists_the_chapters_with_their_first_heading(built: Path) -> None:
    nav = xml(entries(built)["EPUB/nav.xhtml"])

    links = nav.xpath(
        "//x:nav[@epub:type='toc']//x:a", namespaces={**NS, "epub": "http://www.idpf.org/2007/ops"}
    )
    assert [(a.get("href"), text_of(a)) for a in links] == [
        ("text/chapter-0001.xhtml", "Chapter One"),
        ("text/chapter-0002.xhtml", "Two"),
    ]


def test_documents_language_title_and_stylesheet(built: Path) -> None:
    root = chapter(built, 1)

    assert root.get("lang") == "pt-BR"
    assert root.get("{http://www.w3.org/XML/1998/namespace}lang") == "pt-BR"
    assert root.xpath("/x:html/x:head/x:title/text()", namespaces=NS) == ["Chapter One"]
    assert root.xpath("//x:link/@href", namespaces=NS) == ["../style.css"]


# ---------------------------------------------------------------- structure


def test_blocks_map_to_semantic_xhtml(built: Path) -> None:
    body_node = chapter(built, 1).find(f"{X}body")
    assert body_node is not None

    assert [etree.QName(child).localname for child in body_node] == [
        "h1", "p", "ul", "ol", "table", "figure", "blockquote", "pre", "aside",
    ]  # fmt: skip
    assert [text_of(li) for li in body_node.iterfind(f"{X}ul/{X}li")] == [
        "First item",
        "Second item",
    ]
    table = body_node.find(f"{X}table")
    assert table is not None
    assert [etree.QName(c).localname for c in table] == ["caption", "tr", "tr"]
    assert text_of(table) == "PlantsNamePea"
    assert table.find(f"{X}tr/{X}th") is not None
    figure = body_node.find(f"{X}figure")
    assert figure is not None
    assert [etree.QName(c).localname for c in figure] == ["img", "figcaption"]
    assert body_node.findtext(f"{X}blockquote/{X}p") == "A quotation"
    assert body_node.findtext(f"{X}aside/{X}p") == "1 A footnote."


def test_text_runs_go_directly_into_their_container(built: Path) -> None:
    section = chapter(built, 2).find(f"{X}body/{X}section")
    assert section is not None

    assert [etree.QName(c).localname for c in section] == ["h2", "p"]
    assert section[0].tail == "Loose text"


def test_toc_labels_and_nav_only_documents_are_skipped(built: Path) -> None:
    names = entries(built)

    assert "EPUB/text/chapter-0003.xhtml" not in names
    assert b"Toc" not in names["EPUB/text/chapter-0002.xhtml"]


def test_read_back_gives_the_same_blocks(tmp_path: Path) -> None:
    book = read_docx(build_sample_docx(tmp_path / "in.docx"))
    out = tmp_path / "out.epub"
    build_epub(book, {}, out, "en")

    again = read_epub(out)

    def plain(source: str) -> str:
        return "".join(strip_placeholders(source).split())

    def rendered(source: Block) -> str:
        """The source with void spans replaced by the text they render (a field's result)."""
        spans = {span.n: span for span in source.spans}
        return plain(
            re.sub(
                r"⟦(\d+)/⟧", lambda m: spans[int(m.group(1))].attrs.get("text", ""), source.source
            )
        )

    chapters = [d for d in again.documents if d.href.startswith("EPUB/text/")]
    assert [[plain(b.source) for b in d.blocks] for d in chapters] == [
        [rendered(b) for b in d.blocks] for d in book.documents
    ]
    headings = [b.source for d in chapters for b in d.blocks if b.kind == "heading"]
    assert headings == [b.source for b in book.iter_blocks() if b.kind == "heading"]
    first = chapters[1].blocks[1]
    assert first.source == book.documents[1].blocks[1].source  # spans survive the round trip
    assert [s.tag for s in first.spans] == [f"{X}strong", f"{X}em", f"{X}a"]
    assert [d.blocks[0].source for d in again.documents if d.href == "EPUB/nav.xhtml"] == [
        "The Garden Notebook"
    ]


@pytest.mark.parametrize(
    ("locator", "expected"),
    [
        ("/html[1]/body[1]/p[3]", ((("p", 3),), False)),
        ("/html[1]/body[1]/div[1]#2", ((("div", 1),), True)),
        ("/body[1]/ul[2]/li[1]", ((("ul", 2), ("li", 1)), False)),
        ("12-15", None),
        ("main", None),
        ("/html[1]/body[1]", None),
        ("/html[1]/body[1]/p[x]", None),
    ],
)
def test_parse_locator(
    locator: str, expected: tuple[tuple[tuple[str, int], ...], bool] | None
) -> None:
    placement = parse_locator(locator)

    if expected is None:
        assert placement is None
    else:
        assert placement is not None
        assert (placement.path, placement.run) == expected


def test_misplaced_elements_are_demoted_or_wrapped(tmp_path: Path) -> None:
    blocks = [
        block(0, 0, body("/li[1]"), "orphan item", "list_item"),
        block(0, 1, body("/ul[1]/p[1]"), "paragraph in a list"),
        block(0, 2, body("/table[1]/p[1]"), "paragraph in a table"),
        block(0, 3, body("/tr[1]/td[1]"), "cell without a table", "table_cell"),
        block(0, 4, body("/p[2]/p[1]"), "paragraph in a paragraph"),
        block(0, 5, body("/custom[1]/widget[1]"), "unknown tags"),
        block(0, 6, body("/dl[1]/dt[1]"), "term"),
        block(0, 7, body("/dl[1]/p[1]"), "loose in a definition list"),
        block(0, 8, body("/table[2]/tbody[1]/tr[1]/td[1]"), "in a tbody", "table_cell"),
        block(0, 9, body("/tr[2]/p[1]"), "loose in a row"),
    ]
    book = Book(format="epub", title="T", documents=[Document(index=0, href="a", blocks=blocks)])
    out = tmp_path / "odd.epub"
    build_epub(book, {}, out, "en")
    root = chapter(out, 1)

    def tags(path: str) -> list[str]:
        return [etree.QName(n).localname for n in root.xpath(path, namespaces=NS)]

    assert tags("/x:html/x:body/*") == [
        "p",
        "ul",
        "table",
        "div",
        "div",
        "div",
        "dl",
        "table",
        "div",
    ]
    assert tags("/x:html/x:body/x:ul/*") == ["li"]
    assert tags("/x:html/x:body/x:ul/x:li/*") == ["p"]
    assert tags("/x:html/x:body/x:table[1]/x:tr/x:td/*") == ["p"]
    assert tags("/x:html/x:body/x:dl/*") == ["dt", "dd"]
    assert tags("/x:html/x:body/x:table[2]/x:tbody/x:tr/x:td") == ["td"]


def test_line_range_locators_are_laid_out_by_kind(tmp_path: Path) -> None:
    book = read_md(TEXTS / "book.md")
    out = tmp_path / "md.epub"
    build_epub(book, {}, out, "en")
    first = chapter(out, 1).find(f"{X}body")
    assert first is not None

    names = [etree.QName(c).localname for c in first]
    assert names[0] == "h1"
    assert "ul" in names
    txt = read_txt(TEXTS / "chapters.txt")
    out_txt = tmp_path / "txt.epub"
    report = write_built_epub(tmp_path / "unused.txt", txt, {}, out_txt, "en")
    assert len(report.rewritten) == len(txt.documents)


def test_an_empty_book_still_has_one_chapter(tmp_path: Path) -> None:
    out = tmp_path / "empty.epub"
    build_epub(Book(format="txt", title="Nothing"), {}, out, None)

    names = entries(out)
    assert "EPUB/text/chapter-0001.xhtml" in names
    opf = xml(names["EPUB/package.opf"])
    assert opf.xpath("//dc:language/text()", namespaces=NS) == ["und"]


# ---------------------------------------------------------------- inline content


def test_inline_spans_are_decoded(built: Path) -> None:
    paragraph = chapter(built, 1).find(f"{X}body/{X}p")
    assert paragraph is not None

    serialized = etree.tostring(paragraph, encoding="unicode")
    assert "<strong>this</strong>" in serialized
    assert "<i>that</i>" in serialized
    assert '<a href="https://example.org/" title="Site">the site</a>' in serialized
    assert "<br/>" in serialized
    assert '<img src="../images/dot.png" alt="a dot"/>' in serialized
    heading = chapter(built, 1).find(f"{X}body/{X}h1")
    assert heading is not None
    assert etree.tostring(heading, encoding="unicode").endswith("Chapter <em>One</em></h1>")


@pytest.mark.parametrize(
    ("span", "expected"),
    [
        (InlineSpan(n=1, tag="a", attrs={"href": "javascript:alert(1)"}), "<p>x</p>"),
        (InlineSpan(n=1, tag="a", attrs={"href": "chapter2.xhtml#n1"}), "<p>x</p>"),
        (
            InlineSpan(n=1, tag="a", attrs={"href": "#anchor", "title": "t"}),
            '<p><span title="t">x</span></p>',
        ),
        (
            InlineSpan(n=1, tag="a", attrs={"href": "mailto:a@b.c"}),
            '<p><a href="mailto:a@b.c">x</a></p>',
        ),
        (InlineSpan(n=1, tag="{urn:other}thing"), "<p><span>x</span></p>"),
        (InlineSpan(n=1, tag="strike"), "<p><s>x</s></p>"),
        (InlineSpan(n=1, tag="sup"), "<p><sup>x</sup></p>"),
        (
            InlineSpan(n=1, tag="strong", attrs={"rpr": W_RPR.format('<w:b/><w:i w:val="1"/>')}),
            "<p><strong><em>x</em></strong></p>",
        ),
        (
            InlineSpan(
                n=1,
                tag="sup",
                attrs={
                    "rpr": W_RPR.format('<w:vertAlign w:val="superscript"/><w:u w:val="single"/>')
                },
            ),
            "<p><sup><u>x</u></sup></p>",
        ),
        (InlineSpan(n=1, tag="span", attrs={"rpr": W_RPR.format('<w:b w:val="0"/>')}), "<p>x</p>"),
        (
            InlineSpan(
                n=1, tag="a", attrs={"href": "https://e.org", "rpr": W_RPR.format("<w:i/>")}
            ),
            '<p><a href="https://e.org"><em>x</em></a></p>',
        ),
    ],
)
def test_paired_span_mapping(tmp_path: Path, span: InlineSpan, expected: str) -> None:
    book = Book(
        format="docx",
        title="T",
        documents=[
            Document(
                index=0, href="a", blocks=[block(0, 0, body("/p[1]"), "⟦1⟧x⟦/1⟧", spans=[span])]
            )
        ],
    )
    out = tmp_path / "span.epub"
    build_epub(book, {}, out, "en")
    paragraph = chapter(out, 1).find(f"{X}body/{X}p")
    assert paragraph is not None

    serialized = etree.tostring(paragraph, encoding="unicode").replace(f' xmlns="{XHTML_NS}"', "")
    serialized = serialized.replace(' xmlns:epub="http://www.idpf.org/2007/ops"', "")
    assert serialized == expected


@pytest.mark.parametrize(
    ("span", "expected"),
    [
        (InlineSpan(n=1, tag="#comment", void=True, raw="note"), "<p>ab</p>"),
        (InlineSpan(n=1, tag="#pi", attrs={"target": "x"}, void=True, raw=""), "<p>ab</p>"),
        (
            InlineSpan(n=1, tag=f"{X}code", void=True, raw=f'<code xmlns="{XHTML_NS}">f()</code>'),
            "<p>a<code>f()</code>b</p>",
        ),
        (
            InlineSpan(
                n=1, tag=f"{X}math", void=True, raw=f'<math xmlns="{XHTML_NS}"><mi>x</mi></math>'
            ),
            "<p>axb</p>",
        ),
        (InlineSpan(n=1, tag=f"{X}span", void=True, raw="<broken"), "<p>a&lt;brokenb</p>"),
        (InlineSpan(n=1, tag="code", void=True, raw="`ls -l`"), "<p>a<code>ls -l</code>b</p>"),
        (InlineSpan(n=1, tag="img", void=True, raw="![alt](pic.png)"), "<p>a![alt](pic.png)b</p>"),
        (InlineSpan(n=1, tag="html", void=True, raw="<b>raw html</b>"), "<p>ab</p>"),
        (InlineSpan(n=1, tag="tab", attrs={"text": "\t"}, void=True), "<p>a\tb</p>"),
        (InlineSpan(n=1, tag="field", void=True), "<p>ab</p>"),
        (InlineSpan(n=1, tag="img", attrs={"src": "missing.png"}, void=True), "<p>ab</p>"),
        (InlineSpan(n=1, tag="img", attrs={"src": "media/pic.emf"}, void=True), "<p>ab</p>"),
    ],
)
def test_void_span_mapping(tmp_path: Path, span: InlineSpan, expected: str) -> None:
    book = Book(
        format="epub",
        title="T",
        documents=[
            Document(index=0, href="a", blocks=[block(0, 0, body("/p[1]"), "a⟦1/⟧b", spans=[span])])
        ],
    )
    out = tmp_path / "void.epub"
    build_epub(book, {}, out, "en", resources={"media/pic.emf": b"EMF"})
    paragraph = chapter(out, 1).find(f"{X}body/{X}p")
    assert paragraph is not None

    serialized = etree.tostring(paragraph, encoding="unicode").replace(f' xmlns="{XHTML_NS}"', "")
    assert serialized.replace(' xmlns:epub="http://www.idpf.org/2007/ops"', "") == expected
    assert "EPUB/images/pic.emf" not in entries(out)


def test_docx_formatting_reads_run_properties() -> None:
    assert docx_formatting(
        W_RPR.format('<w:vertAlign w:val="subscript"/><w:strike/><w:dstrike w:val="false"/>')
    ) == ["sub", "s"]
    assert docx_formatting(W_RPR.format('<w:b w:val="off"/><w:i w:val="0"/>')) == []
    assert docx_formatting("<not xml") == []


def test_image_names_are_unique_and_shared(tmp_path: Path) -> None:
    spans = [
        InlineSpan(n=1, tag="img", attrs={"src": "a/pic.png"}, void=True),
        InlineSpan(n=2, tag="img", attrs={"src": "b/pic.png"}, void=True),
        InlineSpan(n=3, tag="img", attrs={"src": "a/pic.png"}, void=True),
        InlineSpan(n=4, tag="img", attrs={"src": "c/???.gif", "class": "figure"}, void=True),
    ]
    book = Book(
        format="docx",
        title="T",
        documents=[
            Document(
                index=0,
                href="a",
                blocks=[block(0, 0, body("/p[1]"), "x⟦1/⟧⟦2/⟧⟦3/⟧⟦4/⟧", spans=spans)],
            )
        ],
    )
    out = tmp_path / "images.epub"
    build_epub(
        book, {}, out, "en", resources={"a/pic.png": b"1", "b/pic.png": b"2", "c/???.gif": b"3"}
    )

    names = entries(out)
    assert names["EPUB/images/pic.png"] == b"1"
    assert names["EPUB/images/pic-2.png"] == b"2"
    assert names["EPUB/images/image.gif"] == b"3"
    srcs = chapter(out, 1).xpath("//x:img/@src", namespaces=NS)
    assert srcs == [
        "../images/pic.png",
        "../images/pic-2.png",
        "../images/pic.png",
        "../images/image.gif",
    ]
    assert chapter(out, 1).xpath("//x:img[@class='figure']", namespaces=NS)


@pytest.mark.parametrize(
    ("data", "name", "media_type"),
    [
        (png(4, 6), "cover.png", "image/png"),
        (b"\xff\xd8\xff\xe0 a JPEG", "cover.jpg", "image/jpeg"),
    ],
)
def test_the_cover_is_declared_but_not_shown(
    tmp_path: Path, data: bytes, name: str, media_type: str
) -> None:
    book, resources = sample_book()
    out = tmp_path / "cover.epub"

    build_epub(book, {}, out, "en", resources=resources, cover=data, modified=MODIFIED)

    files = entries(out)
    assert files[f"EPUB/images/{name}"] == data
    opf = xml(files["EPUB/package.opf"])
    covers = opf.xpath("//opf:item[@properties='cover-image']", namespaces=NS)
    assert [(i.get("id"), i.get("href"), i.get("media-type")) for i in covers] == [
        ("cover-image", f"images/{name}", media_type)
    ]
    assert opf.xpath("//opf:meta[@name='cover']/@content", namespaces=NS) == ["cover-image"]
    assert [i.get("idref") for i in opf.iterfind(".//opf:itemref", NS)] == ["c0001", "c0002"]
    assert opf.xpath("//opf:item[@href='images/dot.png']/@id", namespaces=NS) == ["img0001"]


def test_the_cover_does_not_take_the_name_of_a_book_image(tmp_path: Path) -> None:
    span = InlineSpan(n=1, tag="img", attrs={"src": "art/cover.jpg"}, void=True)
    book = Book(
        format="pdf",
        title="T",
        documents=[
            Document(index=0, href="a", blocks=[block(0, 0, body("/p[1]"), "x⟦1/⟧", spans=[span])])
        ],
    )
    out = tmp_path / "names.epub"

    build_epub(book, {}, out, "en", resources={"art/cover.jpg": b"art"}, cover=b"\xff\xd8\xffc")

    files = entries(out)
    assert files["EPUB/images/cover.jpg"] == b"art"
    assert files["EPUB/images/cover-2.jpg"] == b"\xff\xd8\xffc"
    assert xml(files["EPUB/package.opf"]).xpath(
        "//opf:item[@properties='cover-image']/@href", namespaces=NS
    ) == ["images/cover-2.jpg"]


def test_a_cover_that_is_not_a_jpeg_or_png_is_dropped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    book, resources = sample_book()
    out = tmp_path / "gif.epub"

    with caplog.at_level(logging.WARNING):
        build_epub(book, {}, out, "en", resources=resources, cover=b"GIF89a")

    opf = xml(entries(out)["EPUB/package.opf"])
    assert not opf.xpath("//opf:item[@properties='cover-image']", namespaces=NS)
    assert not opf.xpath("//opf:meta[@name='cover']", namespaces=NS)
    assert "the cover is not a JPEG or PNG image" in caplog.text


# ---------------------------------------------------------------- translations


def test_translations_untranslated_and_invalid(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    book, resources = sample_book()
    translations = {
        "0000-00000": "Capítulo ⟦1⟧Um⟦/1⟧",
        "0000-00002": "Primeiro item",
        "0000-00003": "⟦9⟧broken",  # unknown placeholder
    }
    out = tmp_path / "pt.epub"

    with caplog.at_level(logging.WARNING):
        report = build_epub(book, translations, out, "pt-BR", resources=resources)

    root = chapter(out, 1)
    assert root.xpath("//x:h1", namespaces=NS)[0].xpath("string()") == "Capítulo Um"
    assert root.xpath("//x:ul/x:li/text()", namespaces=NS) == ["Primeiro item", "Second item"]
    assert report.invalid == ["0000-00003"]
    assert "0000-00001" in report.untranslated
    assert "0000-00000" not in report.untranslated
    assert report.rewritten == ["EPUB/text/chapter-0001.xhtml", "EPUB/text/chapter-0002.xhtml"]
    nav = xml(entries(out)["EPUB/nav.xhtml"])
    assert nav.xpath("//x:a/text()", namespaces=NS)[0] == "Capítulo Um"
    assert "invalid translation for block 0000-00003" in caplog.text


def test_a_broken_source_raises(tmp_path: Path) -> None:
    bad = block(0, 0, body("/p[1]"), "⟦1⟧unclosed", spans=[InlineSpan(n=1, tag="em")])
    book = Book(format="epub", title="T", documents=[Document(index=0, href="a", blocks=[bad])])

    with pytest.raises(PlaceholderError):
        build_epub(book, {}, tmp_path / "bad.epub", "en")


# ---------------------------------------------------------------- epubcheck


def _pdf_book(tmp_path: Path) -> tuple[Path, Book]:
    content = map_docling(sample_exports(), name="sample")
    out = tmp_path / "pdf.epub"
    build_epub(content.book, {}, out, None, resources=content.images)
    return out, content.book


@pytest.mark.epubcheck
@pytest.mark.slow
@pytest.mark.parametrize("variant", ["sample", "docx", "pdf", "md", *EPUB_TREES])
def test_epubcheck_reports_no_errors(tmp_path: Path, variant: str) -> None:
    out = tmp_path / f"{variant}.epub"
    if variant == "sample":
        book, resources = sample_book()
        translations = {b.id: f"[pt] {b.source}" for b in book.iter_blocks()}
        build_epub(book, translations, out, "pt-BR", resources=resources, cover=png(4, 6))
    elif variant == "docx":
        source = build_sample_docx(tmp_path / "in.docx")
        book = read_docx(source)
        translations = {b.id: f"[pt] {b.source}" for b in book.iter_blocks()}
        write_docx_as_epub(source, book, translations, out, "pt-BR")
    elif variant == "pdf":
        out, _ = _pdf_book(tmp_path)
    elif variant == "md":
        build_epub(read_md(TEXTS / "book.md"), {}, out, "en")
    else:
        book = read_epub(build_fixture_epub(variant, tmp_path / "src.epub"))
        build_epub(book, {b.id: f"[pt] {b.source}" for b in book.iter_blocks()}, out, "pt-BR")

    assert_valid_epub(out)
