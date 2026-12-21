"""E-reader optimization pass (E11): pages, cover, navigation, metadata, EPUB 2 upgrade."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from lxml import etree
from PIL import Image

from openbooktranslation.formats.epub.ereader import (
    EreaderOptions,
    EreaderReport,
    inspect_epub,
    optimize_epub,
)
from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.xmlutil import EPUB_NS, XHTML_NS, XML_NS, parse_document
from tests.helpers.books import BOOKS, EPUB_TREES, build_epub, fables_with_cover, read_entry
from tests.helpers.epubcheck import assert_valid_epub

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
EPUB_TYPE = f"{{{EPUB_NS}}}type"
X = f"{{{XHTML_NS}}}"
P = f"{{{OPF_NS}}}"
N = f"{{{NCX_NS}}}"

# minimal-epub3: OEBPS/content.opf, nav.xhtml, text/chapter 1.xhtml, text/chapter2.xhtml
MIN3 = "minimal-epub3"
MIN2 = "minimal-epub2-ncx"
FABLES = "public-domain-short"


def image(
    size: tuple[int, int] = (600, 960), *, mode: str = "RGB", fmt: str = "JPEG", **save: object
) -> bytes:
    color: object = (0, 60, 90, 0) if mode == "CMYK" else (40, 90, 160)
    if mode == "RGBA":
        color = (40, 90, 160, 128)
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, format=fmt, **save)  # type: ignore[arg-type]
    return out.getvalue()


def optimize(
    source: Path,
    out: Path | None = None,
    *,
    language: str = "pt-BR",
    cover: bytes | None = None,
    bilingual: bool = False,
    **options: object,
) -> tuple[Path, EreaderReport]:
    out = out or source.with_name(source.stem + ".opt.epub")
    report = optimize_epub(
        source,
        out,
        EreaderOptions(**options),  # type: ignore[arg-type]
        language=language,
        cover=cover,
        bilingual=bilingual,
        now=NOW,
    )
    return out, report


def entries(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def xml(path: Path, name: str) -> etree._Element:
    return parse_document(read_entry(path, name)).root


def opf(path: Path, name: str) -> etree._Element:
    return xml(path, name)


def manifest(root: etree._Element) -> dict[str, etree._Element]:
    return {item.get("id") or "": item for item in root.iter(f"{P}item")}


def spine_ids(root: etree._Element) -> list[str]:
    return [ref.get("idref") or "" for ref in root.iter(f"{P}itemref")]


def markers(root: etree._Element) -> list[etree._Element]:
    return [n for n in root.iter() if (n.get("id") or "").startswith("obt-page-")]


def page_list(nav: etree._Element) -> list[tuple[str, str]]:
    navs = [n for n in nav.iter(f"{X}nav") if n.get(EPUB_TYPE) == "page-list"]
    assert len(navs) == 1
    return [(a.get("href") or "", a.text or "") for a in navs[0].iter(f"{X}a")]


def landmarks(nav: etree._Element) -> dict[str, str]:
    found = [n for n in nav.iter(f"{X}nav") if n.get(EPUB_TYPE) == "landmarks"]
    assert len(found) == 1
    return {a.get(EPUB_TYPE) or "": a.get("href") or "" for a in found[0].iter(f"{X}a")}


def paragraphs(count: int, length: int) -> str:
    """``count`` paragraphs of exactly ``length`` characters."""
    return "\n".join(f"<p>{n}{'x' * (length - len(str(n)))}</p>" for n in range(count))


def chapter(body: str, *, declaration: bool = True, body_attrs: str = "") -> str:
    prolog = '<?xml version="1.0" encoding="UTF-8"?>\n' if declaration else ""
    return (
        f"{prolog}<!DOCTYPE html>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
        ' lang="en" xml:lang="en">\n<head><title>T</title></head>\n'
        f"<body{body_attrs}>\n{body}\n</body>\n</html>\n"
    )


@pytest.fixture(params=EPUB_TREES)
def any_epub(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    return build_epub(request.param, tmp_path / f"{request.param}.epub")


# ---------------------------------------------------------------- packaging, idempotency


def test_packaging_rules_are_kept(any_epub: Path) -> None:
    out, _ = optimize(any_epub)
    with zipfile.ZipFile(out) as archive:
        first = archive.infolist()[0]
        assert first.filename == "mimetype"
        assert first.compress_type == zipfile.ZIP_STORED
        assert archive.read(first) == b"application/epub+zip"
        assert archive.testzip() is None


@pytest.mark.parametrize("with_cover", [False, True])
def test_optimizing_twice_gives_the_same_book(
    any_epub: Path, tmp_path: Path, with_cover: bool
) -> None:
    cover = image() if with_cover else None
    once, first = optimize(any_epub, tmp_path / "once.epub", cover=cover)
    twice, second = optimize(once, tmp_path / "twice.epub", cover=cover)
    assert entries(once) == entries(twice)
    # The second pass gets an EPUB 3 book: only the upgrade flag can differ.
    assert first.model_copy(update={"upgraded_from_epub2": False}) == second


def test_the_text_reads_back_unchanged(any_epub: Path) -> None:
    """Page markers sit between blocks: re-importing the book gives the same blocks."""
    out, report = optimize(any_epub, chars_per_page=500)
    assert report.pages
    before = read_epub(any_epub)
    after = read_epub(out)
    nav_like = re.compile(r"(nav|toc)\.(xhtml|ncx)$")

    def blocks(book: object) -> dict[tuple[str, str], str]:
        return {
            (doc.href, block.locator): block.source
            for doc in book.documents  # type: ignore[attr-defined]
            if not nav_like.search(doc.href)
            for block in doc.blocks
        }

    assert blocks(after) == blocks(before)


# ---------------------------------------------------------------- page numbers


def test_every_linear_document_starts_a_page(tmp_path: Path) -> None:
    out, report = optimize(build_epub(FABLES, tmp_path / "f.epub"))
    assert report.pages == 4  # title, fable1, fable2, fable3 (nav is linear="no")
    assert [m.get("id") for m in markers(xml(out, "OEBPS/title.xhtml"))] == ["obt-page-1"]
    assert [m.get("id") for m in markers(xml(out, "OEBPS/fable3.xhtml"))] == ["obt-page-4"]
    nav = xml(out, "OEBPS/nav.xhtml")
    assert page_list(nav) == [
        ("title.xhtml#obt-page-1", "1"),
        ("fable1.xhtml#obt-page-2", "2"),
        ("fable2.xhtml#obt-page-3", "3"),
        ("fable3.xhtml#obt-page-4", "4"),
    ]
    page_nav = next(n for n in nav.iter(f"{X}nav") if n.get(EPUB_TYPE) == "page-list")
    assert page_nav.get("hidden") == "hidden"


def test_pages_follow_the_amount_of_text(tmp_path: Path) -> None:
    # Ten paragraphs of 250 characters with 500 characters per page: a page every 2.
    epub = build_epub(
        MIN3, tmp_path / "long.epub", {"OEBPS/text/chapter2.xhtml": chapter(paragraphs(10, 250))}
    )
    out, report = optimize(epub, chars_per_page=500)
    root = xml(out, "OEBPS/text/chapter2.xhtml")
    found = markers(root)
    assert [m.get("aria-label") for m in found] == ["2", "3", "4", "5", "6"]
    body = root.find(f"{X}body")
    assert body is not None
    blocks = [n for n in body if n.tag == f"{X}p"]
    assert [m.getnext() for m in found] == [blocks[0], blocks[2], blocks[4], blocks[6], blocks[8]]
    assert report.pages == 6
    labels = [label for _, label in page_list(xml(out, "OEBPS/nav.xhtml"))]
    assert labels == [str(n) for n in range(1, 7)]


def test_long_blocks_carry_over_to_the_next_pages(tmp_path: Path) -> None:
    # One 2000-character block counts as four pages: the next blocks each start one.
    body = "<p>" + "x" * 2000 + "</p>\n" + paragraphs(4, 10)
    epub = build_epub(MIN3, tmp_path / "long.epub", {"OEBPS/text/chapter2.xhtml": chapter(body)})
    out, report = optimize(epub, chars_per_page=500)
    assert len(markers(xml(out, "OEBPS/text/chapter2.xhtml"))) == 5
    assert report.pages == 6


def test_the_marker_markup(tmp_path: Path) -> None:
    out, _ = optimize(build_epub(MIN3, tmp_path / "m.epub"))
    data = read_entry(out, "OEBPS/text/chapter2.xhtml")
    assert (
        b'<span id="obt-page-2" epub:type="pagebreak" role="doc-pagebreak" aria-label="2">'
        b"</span><h1>Chapter Two</h1>" in data
    )
    assert b"xmlns:ns0" not in data


def test_markers_go_inside_list_items(tmp_path: Path) -> None:
    body = "<ul>" + "".join(f"<li>{'item ' * 30}</li>" for _ in range(6)) + "</ul>"
    epub = build_epub(MIN3, tmp_path / "list.epub", {"OEBPS/text/chapter2.xhtml": chapter(body)})
    out, _ = optimize(epub, chars_per_page=500)
    for marker in markers(xml(out, "OEBPS/text/chapter2.xhtml")):
        parent = marker.getparent()
        assert parent is not None
        assert parent.tag == f"{X}li"
        assert parent.index(marker) == 0


def contents_page(items: int = 2, *, heading: bool = True) -> dict[str, bytes | str | None]:
    """Overrides that put the navigation document of ``minimal-epub3`` in the spine, as a
    contents page with ``items`` entries of about 100 characters."""
    package = (BOOKS / MIN3 / "OEBPS" / "content.opf").read_text(encoding="utf-8")
    links = "".join(
        f'<li><a href="text/chapter2.xhtml">Entry {n} {"x" * 90}</a></li>' for n in range(items)
    )
    title = "<h1>Contents</h1>" if heading else ""
    return {
        "OEBPS/content.opf": package.replace("<spine>", '<spine>\n    <itemref idref="nav"/>'),
        "OEBPS/nav.xhtml": chapter(f'<nav epub:type="toc">{title}<ol>{links}</ol></nav>'),
    }


@pytest.mark.parametrize("heading", [True, False])
def test_markers_in_a_contents_page_go_inside_its_labels(tmp_path: Path, heading: bool) -> None:
    """A ``nav`` holds only a heading and a list, and its items start with a link: a marker
    next to them makes the navigation document invalid."""
    epub = build_epub(MIN3, tmp_path / "n.epub", contents_page(12, heading=heading))
    out, report = optimize(epub, chars_per_page=500)
    root = xml(out, "OEBPS/nav.xhtml")
    found = [m for m in markers(root) if m.tag == f"{X}span"]  # not the page-list nav
    assert [m.get("id") for m in found] == ["obt-page-1", "obt-page-2", "obt-page-3"]
    parents = [m.getparent() for m in found]
    assert [p.tag for p in parents if p is not None] == [
        f"{X}h1" if heading else f"{X}a",
        f"{X}a",
        f"{X}a",
    ]
    assert all(p is not None and p.index(m) == 0 for p, m in zip(parents, found, strict=True))
    assert page_list(root)[0] == ("nav.xhtml#obt-page-1", "1")
    assert len(page_list(root)) == report.pages

    toc = next(n for n in root.iter(f"{X}nav") if n.get(EPUB_TYPE) == "toc")
    labels = ["".join(a.itertext()) for a in toc.iter(f"{X}a")]
    assert labels == [f"Entry {n} {'x' * 90}" for n in range(12)]
    again, _ = optimize(out, tmp_path / "again.epub", chars_per_page=500)
    assert entries(again) == entries(out)


def test_a_document_without_blocks_gets_its_marker_in_the_body(tmp_path: Path) -> None:
    epub = build_epub(
        MIN3, tmp_path / "e.epub", {"OEBPS/text/chapter2.xhtml": chapter("Loose text")}
    )
    out, _ = optimize(epub)
    root = xml(out, "OEBPS/text/chapter2.xhtml")
    body = root.find(f"{X}body")
    assert body is not None
    assert body[0].get("id") == "obt-page-2"
    assert "Loose text" in (body[0].tail or "")


def test_source_page_numbers_are_replaced(tmp_path: Path) -> None:
    out, report = optimize(build_epub("inline-heavy", tmp_path / "i.epub"))
    root = xml(out, "EPUB/text/chapter.xhtml")
    old = next(n for n in root.iter() if n.get("id") == "p2")
    assert old.get(EPUB_TYPE) is None
    assert old.get("role") is None
    assert [n for n in root.iter() if "pagebreak" in (n.get(EPUB_TYPE) or "")] == markers(root)
    assert report.pages == 2


def test_the_ncx_page_list_is_replaced(tmp_path: Path) -> None:
    out, report = optimize(build_epub(FABLES, tmp_path / "f.epub"))
    ncx = xml(out, "OEBPS/toc.ncx")
    lists = list(ncx.iter(f"{N}pageList"))
    assert len(lists) == 1
    targets = list(lists[0].iter(f"{N}pageTarget"))
    assert [t.get("value") for t in targets] == ["1", "2", "3", "4"]
    assert [t.find(f"{N}content").get("src") for t in targets][1] == "fable1.xhtml#obt-page-2"  # type: ignore[union-attr]
    meta = {m.get("name"): m.get("content") for m in ncx.iter(f"{N}meta")}
    assert meta["dtb:totalPageCount"] == meta["dtb:maxPageNumber"] == str(report.pages)


def test_play_order_follows_the_reading_order(tmp_path: Path) -> None:
    out, _ = optimize(build_epub(FABLES, tmp_path / "f.epub"))
    ncx = xml(out, "OEBPS/toc.ncx")
    order = {
        (n.get("id") or ""): int(n.get("playOrder") or 0)
        for n in ncx.iter(f"{N}navPoint", f"{N}pageTarget")
    }
    # navPoint for a document < its first page < the next document's navPoint.
    assert order["np-1"] < order["obt-pt-1"] < order["np-2"] < order["obt-pt-2"] < order["np-3"]
    assert sorted(set(order.values())) == list(range(1, len(set(order.values())) + 1))


def test_page_numbers_can_be_turned_off(tmp_path: Path) -> None:
    out, report = optimize(build_epub("inline-heavy", tmp_path / "i.epub"), page_numbers="off")
    assert report.pages is None
    root = xml(out, "EPUB/text/chapter.xhtml")
    assert markers(root) == []
    old = next(n for n in root.iter() if n.get("id") == "p2")
    assert old.get(EPUB_TYPE) == "pagebreak"
    nav = xml(out, "EPUB/nav.xhtml")
    assert not [n for n in nav.iter(f"{X}nav") if n.get(EPUB_TYPE) == "page-list"]


# ---------------------------------------------------------------- navigation


def test_an_ncx_is_added_to_epub3_books(tmp_path: Path) -> None:
    out, _ = optimize(build_epub(MIN3, tmp_path / "m.epub"))
    package = opf(out, "OEBPS/content.opf")
    item = manifest(package)["obt-ncx"]
    assert item.get("href") == "obt-toc.ncx"
    assert item.get("media-type") == "application/x-dtbncx+xml"
    spine = package.find(f"{P}spine")
    assert spine is not None
    assert spine.get("toc") == "obt-ncx"
    ncx = xml(out, "OEBPS/obt-toc.ncx")
    points = list(ncx.iter(f"{N}navPoint"))
    assert [p.findtext(f"{N}navLabel/{N}text") for p in points] == ["Chapter One", "Chapter Two"]
    assert [p.find(f"{N}content").get("src") for p in points] == [  # type: ignore[union-attr]
        "text/chapter%201.xhtml",
        "text/chapter2.xhtml",
    ]
    identifier = package.find(f"{P}metadata/{{{DC_NS}}}identifier")
    assert identifier is not None
    uid = next(m for m in ncx.iter(f"{N}meta") if m.get("name") == "dtb:uid")
    assert uid.get("content") == identifier.text


def test_a_nested_table_of_contents_keeps_its_levels(tmp_path: Path) -> None:
    nav = (
        '<nav epub:type="toc" id="toc"><ol><li><a href="text/chapter%201.xhtml">One</a>'
        '<ol><li><a href="text/chapter2.xhtml#ch2">Two</a></li></ol></li>'
        "<li><span>Heading</span><ol><li><a href='text/chapter2.xhtml'>Three</a></li></ol></li>"
        "</ol></nav>"
    )
    epub = build_epub(MIN3, tmp_path / "n.epub", {"OEBPS/nav.xhtml": chapter(nav)})
    out, _ = optimize(epub)
    ncx = xml(out, "OEBPS/obt-toc.ncx")
    nav_map = ncx.find(f"{N}navMap")
    assert nav_map is not None
    top = [p.findtext(f"{N}navLabel/{N}text") for p in nav_map.findall(f"{N}navPoint")]
    assert top == ["One", "Three"]
    nested = nav_map.find(f"{N}navPoint/{N}navPoint")
    assert nested is not None
    assert nested.findtext(f"{N}navLabel/{N}text") == "Two"
    assert nested.find(f"{N}content").get("src") == "text/chapter2.xhtml#ch2"  # type: ignore[union-attr]
    depth = next(m for m in ncx.iter(f"{N}meta") if m.get("name") == "dtb:depth")
    assert depth.get("content") == "2"


def test_landmarks_and_guide_point_to_the_text(tmp_path: Path) -> None:
    out, _ = optimize(build_epub(MIN3, tmp_path / "m.epub"))
    nav = xml(out, "OEBPS/nav.xhtml")
    assert landmarks(nav) == {"bodymatter": "text/chapter%201.xhtml"}
    label = next(a for a in nav.iter(f"{X}a") if a.get(EPUB_TYPE) == "bodymatter")
    assert label.text == "Chapter One"  # from the book, so in its language
    guide = opf(out, "OEBPS/content.opf").find(f"{P}guide")
    assert guide is not None
    references = [(r.get("type"), r.get("href")) for r in guide]
    assert references == [("text", "text/chapter%201.xhtml")]


def test_existing_landmarks_are_kept(tmp_path: Path) -> None:
    out, _ = optimize(build_epub(FABLES, tmp_path / "f.epub"))
    assert landmarks(xml(out, "OEBPS/nav.xhtml")) == {"bodymatter": "fable1.xhtml"}


def test_front_matter_is_not_the_start_of_the_text(tmp_path: Path) -> None:
    title = chapter('<section epub:type="titlepage"><h1>A Book</h1></section>')
    epub = build_epub(MIN3, tmp_path / "t.epub", {"OEBPS/text/chapter 1.xhtml": title})
    out, _ = optimize(epub)
    assert landmarks(xml(out, "OEBPS/nav.xhtml")) == {"bodymatter": "text/chapter2.xhtml"}


# ---------------------------------------------------------------- metadata and hygiene


def test_the_book_gets_its_own_stable_identifier(tmp_path: Path) -> None:
    epub = build_epub(MIN3, tmp_path / "m.epub")
    out, _ = optimize(epub)
    package = opf(out, "OEBPS/content.opf")
    identifier = package.find(f"{P}metadata/{{{DC_NS}}}identifier")
    source = package.find(f"{P}metadata/{{{DC_NS}}}source")
    assert identifier is not None
    assert source is not None
    assert source.text == "urn:uuid:5b0c3c56-1f8e-4a52-9d55-0e3a1a000001"
    assert source.get("id") == "obt-source"
    assert identifier.text is not None
    assert identifier.text.startswith("urn:uuid:")
    assert identifier.text != source.text
    again, _ = optimize(epub, tmp_path / "again.epub")
    other, _ = optimize(epub, tmp_path / "de.epub", language="de")
    both, _ = optimize(epub, tmp_path / "bi.epub", bilingual=True)

    def ident(path: Path) -> str | None:
        return opf(path, "OEBPS/content.opf").findtext(f"{P}metadata/{{{DC_NS}}}identifier")

    assert ident(again) == identifier.text
    assert len({ident(out), ident(other), ident(both)}) == 3


def test_identifier_type_refinements_are_dropped(tmp_path: Path) -> None:
    package = (BOOKS / MIN3 / "OEBPS/content.opf").read_text(encoding="utf-8")
    package = package.replace(
        '<meta property="dcterms:modified">',
        '<meta refines="#uid" property="identifier-type" scheme="onix:codelist5">15</meta>\n'
        '    <meta property="dcterms:modified">',
    )
    epub = build_epub(MIN3, tmp_path / "m.epub", {"OEBPS/content.opf": package})
    out, _ = optimize(epub)
    assert b"identifier-type" not in read_entry(out, "OEBPS/content.opf")


def test_a_book_without_identifier_gets_one(tmp_path: Path) -> None:
    package = (BOOKS / MIN3 / "OEBPS/content.opf").read_text(encoding="utf-8")
    package = re.sub(r"<dc:identifier[^<]*</dc:identifier>", "", package)
    epub = build_epub(MIN3, tmp_path / "m.epub", {"OEBPS/content.opf": package})
    out, _ = optimize(epub)
    root = opf(out, "OEBPS/content.opf")
    identifier = root.find(f"{P}metadata/{{{DC_NS}}}identifier")
    assert identifier is not None
    assert root.get("unique-identifier") == identifier.get("id")
    assert (identifier.text or "").startswith("urn:uuid:")


def test_modified_date_and_language(tmp_path: Path) -> None:
    out, _ = optimize(build_epub(MIN3, tmp_path / "m.epub"))
    root = opf(out, "OEBPS/content.opf")
    assert root.get(f"{{{XML_NS}}}lang") == "pt-BR"
    modified = [m.text for m in root.iter(f"{P}meta") if m.get("property") == "dcterms:modified"]
    assert modified == ["2026-12-04T12:00:00Z"]
    for name in ("OEBPS/nav.xhtml", "OEBPS/text/chapter 1.xhtml", "OEBPS/text/chapter2.xhtml"):
        html = xml(out, name)
        assert html.get(f"{{{XML_NS}}}lang") == html.get("lang") == "pt-BR"


def test_documents_without_language_get_one(tmp_path: Path) -> None:
    page = chapter("<p>Hi</p>").replace(' lang="en" xml:lang="en"', "")
    epub = build_epub(MIN3, tmp_path / "m.epub", {"OEBPS/text/chapter2.xhtml": page})
    out, _ = optimize(epub)
    html = xml(out, "OEBPS/text/chapter2.xhtml")
    assert html.get(f"{{{XML_NS}}}lang") == html.get("lang") == "pt-BR"


def test_bilingual_books_keep_the_language_of_their_documents(tmp_path: Path) -> None:
    out, _ = optimize(build_epub(MIN3, tmp_path / "m.epub"), bilingual=True)
    assert xml(out, "OEBPS/text/chapter2.xhtml").get("lang") == "en"
    assert opf(out, "OEBPS/content.opf").get(f"{{{XML_NS}}}lang") == "en"


def test_documents_get_an_xml_declaration(tmp_path: Path) -> None:
    page = chapter("<p>Olá</p>", declaration=False)
    epub = build_epub(MIN3, tmp_path / "m.epub", {"OEBPS/text/chapter2.xhtml": page})
    out, _ = optimize(epub)
    data = read_entry(out, "OEBPS/text/chapter2.xhtml")
    assert data.startswith(b'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>')
    assert "Olá".encode() in data


def test_images_without_source_are_removed(tmp_path: Path) -> None:
    page = chapter('<p>Before <img alt="x"/> after <img src="" alt="y"/>.</p>')
    epub = build_epub(MIN3, tmp_path / "m.epub", {"OEBPS/text/chapter2.xhtml": page})
    out, _ = optimize(epub)
    root = xml(out, "OEBPS/text/chapter2.xhtml")
    assert list(root.iter(f"{X}img")) == []
    paragraph = next(root.iter(f"{X}p"))
    assert "".join(paragraph.itertext()) == "Before  after ."


def test_links_to_a_body_id_point_to_the_file(tmp_path: Path) -> None:
    target = chapter("<p>Target</p>", body_attrs=' id="b2"')
    source = chapter(
        '<p><a href="chapter2.xhtml#b2">there</a> <a href="#top">top</a>'
        ' <a href="https://example.com/#b2">web</a></p>',
        body_attrs=' id="top"',
    )
    epub = build_epub(
        MIN3,
        tmp_path / "m.epub",
        {"OEBPS/text/chapter2.xhtml": target, "OEBPS/text/chapter 1.xhtml": source},
    )
    out, _ = optimize(epub)
    links = [a.get("href") for a in xml(out, "OEBPS/text/chapter 1.xhtml").iter(f"{X}a")]
    assert links == ["chapter2.xhtml", "chapter%201.xhtml", "https://example.com/#b2"]


def test_html_documents_that_are_not_xml_are_paginated(tmp_path: Path) -> None:
    page = chapter("<p>One<br>two</p><p>Three &nbsp-ish</p>")
    epub = build_epub(MIN3, tmp_path / "m.epub", {"OEBPS/text/chapter2.xhtml": page})
    out, report = optimize(epub)
    data = read_entry(out, "OEBPS/text/chapter2.xhtml")
    assert b'id="obt-page-2"' in data
    assert b'role="doc-pagebreak"' in data
    assert report.pages == 2


def test_an_unreadable_ncx_is_left_alone(tmp_path: Path) -> None:
    epub = build_epub(FABLES, tmp_path / "f.epub", {"OEBPS/toc.ncx": "<ncx><broken"})
    out, report = optimize(epub)
    assert read_entry(out, "OEBPS/toc.ncx") == b"<ncx><broken"
    assert any("toc.ncx is not well-formed" in w for w in report.warnings)


# ---------------------------------------------------------------- EPUB 2


def test_epub2_books_become_epub3(tmp_path: Path) -> None:
    out, report = optimize(build_epub(MIN2, tmp_path / "e2.epub"))
    assert report.upgraded_from_epub2
    package = opf(out, "OPS/content.opf")
    assert package.get("version") == "3.0"
    data = read_entry(out, "OPS/content.opf")
    assert b"opf:role" not in data
    assert b"opf:scheme" not in data
    assert b"<opf:meta" not in data
    creator = package.find(f"{P}metadata/{{{DC_NS}}}creator")
    assert creator is not None
    role = next(m for m in package.iter(f"{P}meta") if m.get("property") == "role")
    assert role.get("refines") == f"#{creator.get('id')}"
    assert (role.get("scheme"), role.text) == ("marc:relators", "aut")
    item = manifest(package)["obt-nav"]
    assert item.get("properties") == "nav"
    assert "obt-nav" not in spine_ids(package)
    nav = xml(out, "OPS/obt-nav.xhtml")
    toc = next(n for n in nav.iter(f"{X}nav") if n.get(EPUB_TYPE) == "toc")
    assert [(a.get("href"), a.text) for a in toc.iter(f"{X}a")] == [
        ("ch01.xhtml", "The First Chapter"),
        ("ch02.xhtml", "The Second Chapter"),
    ]
    assert page_list(nav) == [("ch01.xhtml#obt-page-1", "1"), ("ch02.xhtml#obt-page-2", "2")]
    chapter_one = read_entry(out, "OPS/ch01.xhtml")
    assert b"<!DOCTYPE html>" in chapter_one
    assert b"XHTML 1.1" not in chapter_one
    assert b'lang="pt-BR"' in chapter_one


def test_file_as_becomes_a_refinement(tmp_path: Path) -> None:
    package = (BOOKS / MIN2 / "OPS/content.opf").read_text(encoding="utf-8")
    package = package.replace(
        '<dc:creator opf:role="aut">',
        '<dc:creator opf:role="aut" opf:file-as="Example, Carol" id="author">',
    ).replace("<dc:title>", '<dc:date opf:event="publication">1901</dc:date>\n    <dc:title>')
    epub = build_epub(MIN2, tmp_path / "e2.epub", {"OPS/content.opf": package})
    out, _ = optimize(epub)
    root = opf(out, "OPS/content.opf")
    refines = {
        m.get("property"): (m.get("refines"), m.text)
        for m in root.iter(f"{P}meta")
        if m.get("refines")
    }
    assert refines == {"role": ("#author", "aut"), "file-as": ("#author", "Example, Carol")}
    assert b"opf:event" not in read_entry(out, "OPS/content.opf")


def test_named_anchors_become_ids(tmp_path: Path) -> None:
    page = (BOOKS / MIN2 / "OPS/ch01.xhtml").read_text(encoding="utf-8")
    page = page.replace("<h2>", '<h2><a name="start"></a><a name="taken" id="other"></a>')
    epub = build_epub(MIN2, tmp_path / "e2.epub", {"OPS/ch01.xhtml": page})
    out, _ = optimize(epub)
    anchors = list(xml(out, "OPS/ch01.xhtml").iter(f"{X}a"))
    assert [(a.get("id"), a.get("name")) for a in anchors] == [
        ("start", None),
        ("other", "taken"),
    ]


def old_markup() -> dict[str, bytes | str | None]:
    """minimal-epub2-ncx with the XHTML 1.1 and HTML 4 markup real EPUB 2 books carry."""
    page = (BOOKS / MIN2 / "OPS/ch01.xhtml").read_text(encoding="utf-8")
    page = (
        page.replace(
            "<head>",
            '<head><meta http-equiv="Content-Type" content="application/xhtml+xml; charset=UTF-8"/>'
            '<meta name="Adept.resource" value="urn:x"/>',
        )
        .replace("<title>The First Chapter</title>", "<title></title>")
        .replace(
            "</body>",
            '<p><a href="ch02.xhtml" type="note">1</a></p>'
            '<table border="0" cellpadding="2" cellspacing="3" align="center" width="80%"'
            ' summary="x">'
            '<tr valign="top"><td align="right" nowrap="nowrap" bgcolor="#eee">a</td></tr></table>'
            '<center><font color="red" size="2">b</font><big>c</big></center>'
            '<p align="center">d<br clear="all"/></p></body>',
        )
    )
    package = (BOOKS / MIN2 / "OPS/content.opf").read_text(encoding="utf-8")
    package = package.replace(
        "<dc:language>",
        '<dc:date opf:event="creation">2014-01-01</dc:date>'
        '<dc:date opf:event="publication">2015-02-03</dc:date>'
        '<dc:language xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
        ' xsi:type="dcterms:RFC4646">',
    )
    return {"OPS/ch01.xhtml": page, "OPS/content.opf": package}


def test_the_upgrade_fixes_markup_html5_rejects(tmp_path: Path) -> None:
    epub = build_epub(MIN2, tmp_path / "old.epub", old_markup())
    out, _ = optimize(epub)
    root = xml(out, "OPS/ch01.xhtml")
    metas = [
        (m.get("http-equiv") or m.get("name"), m.get("content"), m.get("value"))
        for m in root.iter(f"{X}meta")
    ]
    assert ("Content-Type", "text/html; charset=utf-8", None) in metas
    assert ("Adept.resource", "urn:x", None) in metas
    assert root.findtext(f"{X}head/{X}title") == "The First Chapter"
    assert list(root.iter(f"{X}a"))[-1].get("type") is None
    data = read_entry(out, "OPS/ch01.xhtml")
    assert (
        b'<table style="margin-left: auto; margin-right: auto; width: 80%; border-spacing: 3px;">'
        in data
    )
    assert (
        b'<tr style="vertical-align: top;"><td style="text-align: right; background-color: #eee;'
        b' white-space: nowrap;">a</td></tr>' in data
    )
    assert (
        b'<div style="text-align: center;"><span style="color: red;">b</span>'
        b'<span style="font-size: larger;">c</span></div>' in data
    )
    assert b'<p style="text-align: center;">d<br style="clear: both;"/></p>' in data
    package = opf(out, "OPS/content.opf")
    assert [d.text for d in package.iter(f"{{{DC_NS}}}date")] == ["2015-02-03"]
    assert b"xsi:type" not in read_entry(out, "OPS/content.opf")


def test_xhtml_declared_as_html_gets_the_xhtml_media_type(tmp_path: Path) -> None:
    package = (BOOKS / MIN3 / "OEBPS/content.opf").read_text(encoding="utf-8")
    package = package.replace(
        'href="text/chapter2.xhtml" media-type="application/xhtml+xml"',
        'href="text/chapter2.xhtml" media-type="text/html"',
    )
    epub = build_epub(MIN3, tmp_path / "h.epub", {"OEBPS/content.opf": package})
    out, _ = optimize(epub)
    assert (
        manifest(opf(out, "OEBPS/content.opf"))["ch2"].get("media-type") == "application/xhtml+xml"
    )


def test_an_epub2_book_without_ncx_gets_both_tables_of_contents(tmp_path: Path) -> None:
    package = (BOOKS / MIN2 / "OPS/content.opf").read_text(encoding="utf-8")
    package = package.replace(
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>', ""
    ).replace('<spine toc="ncx">', "<spine>")
    epub = build_epub(MIN2, tmp_path / "e2.epub", {"OPS/content.opf": package, "OPS/toc.ncx": None})
    out, _ = optimize(epub)
    nav = xml(out, "OPS/obt-nav.xhtml")
    toc = next(n for n in nav.iter(f"{X}nav") if n.get(EPUB_TYPE) == "toc")
    assert [a.text for a in toc.iter(f"{X}a")] == ["The First Chapter", "The Second Chapter"]
    ncx = xml(out, "OPS/obt-toc.ncx")
    labels = [t.text for t in ncx.iter(f"{N}text")]
    assert labels[1:3] == ["The First Chapter", "The Second Chapter"]


def test_epub2_books_can_stay_epub2(tmp_path: Path) -> None:
    out, report = optimize(build_epub(MIN2, tmp_path / "e2.epub"), upgrade_epub2=False)
    assert not report.upgraded_from_epub2
    package = opf(out, "OPS/content.opf")
    assert package.get("version") == "2.0"
    assert "obt-nav" not in manifest(package)
    identifier = package.find(f"{P}metadata/{{{DC_NS}}}identifier")
    assert identifier is not None
    assert identifier.get(f"{{{OPF_NS}}}scheme") == "UUID"
    data = read_entry(out, "OPS/ch01.xhtml")
    assert b'<span id="obt-page-1" title="1"></span>' in data
    assert b"epub:type" not in data
    assert b"XHTML 1.1" in data
    ncx = xml(out, "OPS/toc.ncx")
    assert [t.get("value") for t in ncx.iter(f"{N}pageTarget")] == ["1", "2"]
    assert not [m for m in package.iter(f"{P}meta") if m.get("property") == "dcterms:modified"]


# ---------------------------------------------------------------- cover


def with_cover_page(cover: bytes, name: str = "cover.jpg") -> dict[str, bytes | str | None]:
    """public-domain-short with a raster cover image and an image-only cover page."""
    package = (BOOKS / FABLES / "OEBPS/content.opf").read_text(encoding="utf-8")
    media = "image/png" if name.endswith(".png") else "image/jpeg"
    package = package.replace(
        '<item id="cover-image" href="cover.svg" media-type="image/svg+xml"'
        ' properties="cover-image"/>',
        f'<item id="cover-image" href="{name}" media-type="{media}" properties="cover-image"/>\n'
        '    <item id="art" href="cover.svg" media-type="image/svg+xml"/>\n'
        '    <item id="coverpage" href="cover.xhtml" media-type="application/xhtml+xml"/>',
    ).replace(
        '<itemref idref="title"/>', '<itemref idref="coverpage"/>\n    <itemref idref="title"/>'
    )
    page = chapter(f'<div><img src="{name}" alt="Cover"/></div>')
    return {"OEBPS/content.opf": package, f"OEBPS/{name}": cover, "OEBPS/cover.xhtml": page}


def cover_svg(page: etree._Element) -> tuple[str | None, str | None]:
    svg = next(page.iter(f"{{{SVG_NS}}}svg"))
    picture = next(svg.iter(f"{{{SVG_NS}}}image"))
    return svg.get("viewBox"), picture.get(f"{{{XLINK_NS}}}href")


def test_a_cover_page_is_turned_into_a_full_screen_page(tmp_path: Path) -> None:
    cover = image((600, 960), mode="CMYK", progressive=True)
    epub = build_epub(FABLES, tmp_path / "c.epub", with_cover_page(cover))
    out, report = optimize(epub)
    assert report.cover == "found"
    files = entries(out)
    normalized = Image.open(io.BytesIO(files["OEBPS/cover.jpg"]))
    assert normalized.mode == "RGB"
    assert not normalized.info.get("progressive")
    assert cover_svg(xml(out, "OEBPS/cover.xhtml")) == ("0 0 600 960", "cover.jpg")
    package = opf(out, "OEBPS/content.opf")
    items = manifest(package)
    assert items["cover-image"].get("properties") == "cover-image"
    assert items["coverpage"].get("properties") == "svg"
    assert spine_ids(package)[0] == "coverpage"
    covers = [m.get("content") for m in package.iter(f"{P}meta") if m.get("name") == "cover"]
    assert covers == ["cover-image"]
    assert landmarks(xml(out, "OEBPS/nav.xhtml"))["cover"] == "cover.xhtml"
    guide = package.find(f"{P}guide")
    assert guide is not None
    assert ("cover", "cover.xhtml") in [(r.get("type"), r.get("href")) for r in guide]
    assert report.pages == 5  # the cover page is page 1


def test_a_clean_cover_is_not_re_encoded(tmp_path: Path) -> None:
    cover = image()
    epub = build_epub(FABLES, tmp_path / "c.epub", with_cover_page(cover))
    out, _ = optimize(epub)
    assert entries(out)["OEBPS/cover.jpg"] == cover


def test_without_normalization_the_cover_bytes_are_kept(tmp_path: Path) -> None:
    cover = image(mode="CMYK")
    epub = build_epub(FABLES, tmp_path / "c.epub", with_cover_page(cover))
    out, _ = optimize(epub, normalize_cover=False)
    assert entries(out)["OEBPS/cover.jpg"] == cover


def test_a_cover_in_another_format_becomes_a_new_jpeg(tmp_path: Path) -> None:
    cover = image(mode="RGBA", fmt="PNG")
    epub = build_epub(FABLES, tmp_path / "c.epub", with_cover_page(cover, "cover.png"))
    out, _ = optimize(epub)
    files = entries(out)
    assert files["OEBPS/cover.png"] == cover  # still there, the cover is a new file
    assert Image.open(io.BytesIO(files["OEBPS/obt-cover.jpg"])).format == "JPEG"
    items = manifest(opf(out, "OEBPS/content.opf"))
    assert items["obt-cover-image"].get("properties") == "cover-image"
    assert items["obt-cover-image"].get("media-type") == "image/jpeg"
    assert items["cover-image"].get("properties") is None
    assert cover_svg(xml(out, "OEBPS/cover.xhtml"))[1] == "obt-cover.jpg"


def test_a_cover_page_is_created_when_the_book_has_none(tmp_path: Path) -> None:
    package = (BOOKS / MIN2 / "OPS/content.opf").read_text(encoding="utf-8")
    package = package.replace(
        "</metadata>", '<meta name="cover" content="art"/>\n  </metadata>'
    ).replace(
        "</manifest>",
        '<item id="art" href="images/art.jpg" media-type="image/jpeg"/>\n  </manifest>',
    )
    epub = build_epub(
        MIN2, tmp_path / "e2.epub", {"OPS/content.opf": package, "OPS/images/art.jpg": image()}
    )
    out, report = optimize(epub)
    assert report.cover == "found"
    package_root = opf(out, "OPS/content.opf")
    assert spine_ids(package_root)[0] == "obt-cover"
    items = manifest(package_root)
    assert items["obt-cover"].get("href") == "obt-cover.xhtml"
    assert items["obt-cover"].get("properties") == "svg"
    assert items["art"].get("properties") == "cover-image"
    assert cover_svg(xml(out, "OPS/obt-cover.xhtml")) == ("0 0 600 960", "images/art.jpg")
    assert landmarks(xml(out, "OPS/obt-nav.xhtml")) == {
        "cover": "obt-cover.xhtml",
        "bodymatter": "ch01.xhtml",
    }


def test_the_cover_can_be_found_from_the_guide(tmp_path: Path) -> None:
    files = with_cover_page(image())
    package = str(files["OEBPS/content.opf"])
    package = package.replace(' properties="cover-image"', "").replace(
        '<meta name="cover" content="cover-image"/>', ""
    )
    package = package.replace(
        "</package>",
        '<guide><reference type="cover" href="cover.xhtml" title="Cover"/></guide>\n</package>',
    )
    files["OEBPS/content.opf"] = package
    out, report = optimize(build_epub(FABLES, tmp_path / "g.epub", files))
    assert report.cover == "found"
    items = manifest(opf(out, "OEBPS/content.opf"))
    assert items["cover-image"].get("properties") == "cover-image"
    assert cover_svg(xml(out, "OEBPS/cover.xhtml"))[1] == "cover.jpg"


def test_the_cover_can_be_found_from_its_name(tmp_path: Path) -> None:
    package = (BOOKS / MIN3 / "OEBPS/content.opf").read_text(encoding="utf-8")
    package = package.replace(
        "</manifest>",
        '<item id="img1" href="images/Cover.jpg" media-type="image/jpeg"/>\n  </manifest>',
    )
    epub = build_epub(
        MIN3,
        tmp_path / "n.epub",
        {"OEBPS/content.opf": package, "OEBPS/images/Cover.jpg": image()},
    )
    out, report = optimize(epub)
    assert report.cover == "found"
    assert manifest(opf(out, "OEBPS/content.opf"))["img1"].get("properties") == "cover-image"
    assert spine_ids(opf(out, "OEBPS/content.opf"))[0] == "obt-cover"


def test_the_cover_can_be_the_first_page_image(tmp_path: Path) -> None:
    package = (BOOKS / MIN3 / "OEBPS/content.opf").read_text(encoding="utf-8")
    package = package.replace(
        "</manifest>",
        '<item id="pic" href="images/front.png" media-type="image/png"/>\n  </manifest>',
    )
    page = chapter('<p><img src="../images/front.png" alt=""/></p>')
    epub = build_epub(
        MIN3,
        tmp_path / "p.epub",
        {
            "OEBPS/content.opf": package,
            "OEBPS/images/front.png": image(fmt="PNG"),
            "OEBPS/text/chapter 1.xhtml": page,
        },
    )
    out, report = optimize(epub)
    assert report.cover == "found"
    package_root = opf(out, "OEBPS/content.opf")
    assert manifest(package_root)["pic"].get("properties") == "cover-image"
    assert spine_ids(package_root)[0] == "ch1"  # the page itself becomes the cover page
    assert cover_svg(xml(out, "OEBPS/text/chapter 1.xhtml"))[1] == "../images/front.png"


def test_a_text_page_that_shows_the_cover_is_left_alone(tmp_path: Path) -> None:
    files = with_cover_page(image())
    page = chapter('<h1>Title</h1><p><img src="cover.jpg" alt="Cover"/></p>')
    files["OEBPS/cover.xhtml"] = page
    out, _ = optimize(build_epub(FABLES, tmp_path / "t.epub", files))
    package = opf(out, "OEBPS/content.opf")
    assert "obt-cover" not in manifest(package)
    assert spine_ids(package)[0] == "coverpage"
    assert b"<h1>Title</h1>" in read_entry(out, "OEBPS/cover.xhtml")


def test_a_chosen_cover_replaces_the_book_cover(tmp_path: Path) -> None:
    epub = build_epub(FABLES, tmp_path / "c.epub", with_cover_page(image()))
    chosen = image((800, 1200), fmt="PNG")
    out, report = optimize(epub, cover=chosen)
    assert report.cover == "custom"
    files = entries(out)
    assert files["OEBPS/obt-cover.png"] == chosen
    items = manifest(opf(out, "OEBPS/content.opf"))
    assert items["obt-cover-image"].get("properties") == "cover-image"
    assert items["cover-image"].get("properties") is None
    assert cover_svg(xml(out, "OEBPS/cover.xhtml")) == ("0 0 800 1200", "obt-cover.png")


def test_a_chosen_cover_is_added_to_a_book_without_cover(tmp_path: Path) -> None:
    out, report = optimize(build_epub(MIN3, tmp_path / "m.epub"), cover=image(mode="CMYK"))
    assert report.cover == "custom"
    package = opf(out, "OEBPS/content.opf")
    assert spine_ids(package)[0] == "obt-cover"
    covers = [m.get("content") for m in package.iter(f"{P}meta") if m.get("name") == "cover"]
    assert covers == ["obt-cover-image"]
    assert Image.open(io.BytesIO(entries(out)["OEBPS/obt-cover.jpg"])).mode == "RGB"


def test_an_unusable_chosen_cover_is_reported(tmp_path: Path) -> None:
    epub = build_epub(FABLES, tmp_path / "c.epub", with_cover_page(image()))
    out, report = optimize(epub, cover=b"not an image")
    assert report.cover == "found"
    assert any("chosen cover cannot be used" in w for w in report.warnings)
    assert "OEBPS/obt-cover.jpg" not in entries(out)


def test_an_unreadable_cover_image_is_reported(tmp_path: Path) -> None:
    epub = build_epub(FABLES, tmp_path / "c.epub", with_cover_page(b"\xff\xd8broken"))
    out, report = optimize(epub)
    assert any("cannot be used" in w for w in report.warnings)
    assert entries(out)["OEBPS/cover.jpg"] == b"\xff\xd8broken"


def test_svg_covers_are_kept_with_a_warning(tmp_path: Path) -> None:
    out, report = optimize(build_epub(FABLES, tmp_path / "f.epub"))
    assert report.cover == "found"
    assert report.warnings == [
        "the cover is an SVG image, which Kindle does not show as a cover;"
        " choose a JPEG or PNG cover"
    ]
    package = opf(out, "OEBPS/content.opf")
    assert "obt-cover" not in manifest(package)
    assert manifest(package)["cover-image"].get("properties") == "cover-image"


def test_books_without_cover(tmp_path: Path) -> None:
    out, report = optimize(build_epub(MIN3, tmp_path / "m.epub"))
    assert report.cover == "none"
    assert b'name="cover"' not in read_entry(out, "OEBPS/content.opf")


# ---------------------------------------------------------------- epubcheck


EPUBCHECK_CASES = [
    *[(tree, {}, {}) for tree in EPUB_TREES],
    (MIN2, {}, {"upgrade_epub2": False}),
    (FABLES, "cover-page", {}),
    (MIN3, "chosen", {}),
    (MIN2, "chosen", {"upgrade_epub2": False}),
    (MIN3, "contents-page", {}),
    (MIN3, "contents-page-without-heading", {}),
    (MIN2, "old-markup", {}),
]


@pytest.mark.epubcheck
@pytest.mark.slow
@pytest.mark.parametrize(("tree", "variant", "options"), EPUBCHECK_CASES)
def test_epubcheck_accepts_the_optimized_books(
    tmp_path: Path, tree: str, variant: object, options: dict[str, Any]
) -> None:
    overrides: dict[str, bytes | str | None] = {}
    if variant == "cover-page":
        overrides = with_cover_page(image(mode="CMYK"))
    elif variant in ("contents-page", "contents-page-without-heading"):
        overrides = contents_page(12, heading=variant == "contents-page")
    elif variant == "old-markup":
        overrides = old_markup()
    epub = build_epub(tree, tmp_path / "in.epub", overrides)
    cover = image(fmt="PNG") if variant == "chosen" else None
    out, _ = optimize(epub, cover=cover, chars_per_page=500, **options)
    assert_valid_epub(out, allowed=("PKG-010",))  # minimal-epub3 has a space in a file name


# ---------------------------------------------------------------- inspection (E12)


def test_inspect_finds_the_cover_and_the_linear_spine(tmp_path: Path) -> None:
    cover = image((400, 640), fmt="PNG")
    epub = build_epub(FABLES, tmp_path / "c.epub", fables_with_cover(cover))

    found = inspect_epub(epub)

    assert found.cover is not None
    assert (found.cover.media_type, found.cover.width, found.cover.height) == (
        "image/png",
        400,
        640,
    )
    assert found.cover.data == cover  # a clean PNG is kept as it is
    assert found.cover_image == "OEBPS/cover.png"
    assert found.linear == [  # nav.xhtml is linear="no"
        "OEBPS/title.xhtml",
        "OEBPS/fable1.xhtml",
        "OEBPS/fable2.xhtml",
        "OEBPS/fable3.xhtml",
    ]
    assert found.cover_page is None  # title.xhtml shows the cover with text


def test_inspect_normalizes_the_cover_like_an_export(tmp_path: Path) -> None:
    cover = image((600, 960), mode="CMYK", progressive=True)
    epub = build_epub(FABLES, tmp_path / "c.epub", with_cover_page(cover))

    found = inspect_epub(epub)

    assert found.cover is not None
    assert found.cover.reencoded
    assert Image.open(io.BytesIO(found.cover.data)).mode == "RGB"
    assert found.linear[0] == "OEBPS/cover.xhtml"
    assert found.cover_page == "OEBPS/cover.xhtml"


def test_inspect_finds_the_cover_page_of_an_unusable_cover(tmp_path: Path) -> None:
    epub = build_epub(FABLES, tmp_path / "c.epub", with_cover_page(b"not an image"))

    found = inspect_epub(epub)

    assert found.cover is None
    assert found.cover_page == "OEBPS/cover.xhtml"
    assert found.cover_image == "OEBPS/cover.jpg"


def test_inspect_ignores_svg_and_unreadable_covers(tmp_path: Path) -> None:
    svg = build_epub(FABLES, tmp_path / "svg.epub")
    broken = build_epub(FABLES, tmp_path / "b.epub", fables_with_cover(b"not an image"))
    none = build_epub(MIN3, tmp_path / "none.epub")

    assert inspect_epub(svg).cover is None
    assert inspect_epub(broken).cover is None
    assert inspect_epub(none).cover is None
    assert inspect_epub(none).linear
    # the path is reported all the same: the PDF export shows SVG covers
    assert inspect_epub(svg).cover_image == "OEBPS/cover.svg"
    assert inspect_epub(svg).cover_page is None  # the title page shows text, too
    assert inspect_epub(none).cover_image is None
