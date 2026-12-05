"""Segmenter: segmentation rules from architecture §3."""

from __future__ import annotations

from pathlib import Path

import pytest

from openbooktranslation.formats.base import FormatOptions, SegmentOptions
from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.formats.epub.segmenter import (
    InvalidSelectorError,
    document_title,
    segment,
)
from openbooktranslation.model import Block
from openbooktranslation.xmlutil import parse_document
from tests.helpers.books import build_epub

HEAD = (
    '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
    "<head><title>Doc title</title></head><body>"
)


def blocks(body: str, options: SegmentOptions | None = None) -> list[Block]:
    parsed = parse_document(f"{HEAD}{body}</body></html>".encode())
    return [t.block for t in segment(parsed.root, doc_index=7, href="x.xhtml", options=options)]


def summary(body: str, options: SegmentOptions | None = None) -> list[tuple[str, str]]:
    return [(b.kind, b.source) for b in blocks(body, options)]


INLINE_HEAVY_GOLDEN = [
    ("heading", "The ⟦1⟧Inline⟦/1⟧ Chapter"),
    ("paragraph", "He said ⟦1⟧never ⟦2⟧ever⟦/2⟧⟦/1⟧ to ⟦3⟧⟦4⟧1⟦/4⟧⟦/3⟧ anyone."),
    ("paragraph", "First line⟦1/⟧second line with an image ⟦2/⟧ inside."),
    ("paragraph", "Run ⟦1/⟧ to build; ⟦2/⟧ stays."),
    ("paragraph", "Text directly in a div."),
    ("other", "Intro text before a list."),
    ("list_item", "First item"),
    ("list_item", "Second ⟦1⟧link⟦/1⟧ item"),
    ("other", "Closing text after the list."),
    ("paragraph", "A quoted paragraph."),
    ("caption", "A small table"),
    ("table_cell", "Name"),
    ("table_cell", "Value"),
    ("table_cell", "Alpha"),
    ("table_cell", "1"),
    ("paragraph", "Gallia est omnis divisa in partes tres."),
    ("paragraph", "Page break here⟦1/⟧ and literal ⟦⟦brackets⟧⟧ too.⟦2/⟧"),
    ("caption", "Figure 1: a dot."),
    ("list_item", "Term"),
    ("list_item", "Definition of the term."),
    ("paragraph", "An aside paragraph."),
    ("paragraph", "⟦1/⟧ is a variable."),
]


def test_golden_inline_heavy(tmp_path: Path) -> None:
    book = read_epub(build_epub("inline-heavy", tmp_path / "b.epub"))
    chapter = book.documents[0]

    assert chapter.href == "EPUB/text/chapter.xhtml"
    assert chapter.title == "The Inline Chapter"
    assert len(chapter.blocks) == 22
    assert [(b.kind, b.source) for b in chapter.blocks] == INLINE_HEAVY_GOLDEN
    assert [b.seq for b in chapter.blocks] == list(range(22))
    by_seq = chapter.blocks
    assert by_seq[0].locator == "/html[1]/body[1]/section[1]/h1[1]"
    assert by_seq[5].locator == "/html[1]/body[1]/section[1]/div[2]#0"
    assert by_seq[8].locator == "/html[1]/body[1]/section[1]/div[2]#1"
    assert by_seq[13].locator == "/html[1]/body[1]/section[1]/table[1]/tr[2]/td[1]"
    code, no_translate = by_seq[3].spans
    assert code.raw is not None
    assert "make all" in code.raw
    assert no_translate.raw is not None
    assert "Lorem Ipsum" in no_translate.raw
    # the pagebreak span and the comment are opaque void placeholders
    assert [s.tag for s in by_seq[16].spans] == ["{http://www.w3.org/1999/xhtml}span", "#comment"]


def test_custom_skip_selectors(tmp_path: Path) -> None:
    options = FormatOptions(
        segmentation=SegmentOptions(skip_selectors=("p.latin", "a[href^=https]"))
    )

    book = read_epub(build_epub("inline-heavy", tmp_path / "b.epub"), options)
    sources = [b.source for b in book.documents[0].blocks]

    assert len(sources) == 21
    assert "Gallia est omnis divisa in partes tres." not in sources
    assert "Second ⟦1/⟧ item" in sources  # the external link became opaque


def test_skip_rules() -> None:
    body = (
        "<pre>skipped pre</pre>"
        "<p translate='no'>Do not translate</p>"
        "<div translate='no'><p>nested in translate=no</p></div>"
        "<script>var x = 1;</script><style>p {}</style>"
        "<p>Keep <code>x()</code> and <math xmlns='http://www.w3.org/1998/Math/MathML'><mi>y</mi></math>"
        " and <svg xmlns='http://www.w3.org/2000/svg'><text>z</text></svg>.</p>"
        "<p><span epub:type='pagebreak' title='3'>3</span></p>"
        "<p>   <!-- only a comment -->  </p>"
        "<p><img src='a.png' alt='only an image'/></p>"
    )

    assert summary(body) == [("paragraph", "Keep ⟦1/⟧ and ⟦2/⟧ and ⟦3/⟧.")]


def test_page_lists_are_not_translated() -> None:
    body = (
        '<nav epub:type="toc"><ol><li><a href="c.xhtml">Chapter</a></li></ol></nav>'
        '<nav epub:type="page-list" hidden="hidden"><ol><li><a href="c.xhtml#p1">1</a></li>'
        '<li><a href="c.xhtml#p2">ii</a></li></ol></nav>'
    )

    assert summary(body) == [("toc_label", "Chapter")]


def test_custom_skip_tags() -> None:
    options = SegmentOptions(skip_tags=("aside",))

    assert summary("<aside><p>a</p></aside><p>b</p>", options) == [("paragraph", "b")]


def test_invalid_selector() -> None:
    with pytest.raises(InvalidSelectorError, match="invalid skip selector"):
        blocks("<p>x</p>", SegmentOptions(skip_selectors=("p[",)))


def test_mixed_content_runs() -> None:
    body = "<li>Item text <em>here</em><ul><li>Nested</li></ul>tail run<!-- c --><p>para</p>  </li>"

    result = blocks(body)

    assert [(b.kind, b.source, b.locator) for b in result] == [
        ("other", "Item text ⟦1⟧here⟦/1⟧", "/html[1]/body[1]/li[1]#0"),
        ("list_item", "Nested", "/html[1]/body[1]/li[1]/ul[1]/li[1]"),
        ("other", "tail run⟦1/⟧", "/html[1]/body[1]/li[1]#1"),
        ("paragraph", "para", "/html[1]/body[1]/li[1]/p[1]"),
    ]


def test_deepest_block_and_inline_container() -> None:
    body = (
        "<blockquote><div><p>Deep</p></div></blockquote>"
        "<a href='#x'><div>Block inside a link</div></a>"
        "<section>Direct section text</section>"
        "<span>Text directly in body</span>"
    )

    assert summary(body) == [
        ("paragraph", "Deep"),
        ("paragraph", "Block inside a link"),
        ("other", "Direct section text"),
        ("other", "⟦1⟧Text directly in body⟦/1⟧"),
    ]


def test_ids_and_metadata() -> None:
    result = blocks("<h2>Title</h2><p>Body text here.</p>")

    assert [b.id for b in result] == ["0007-00000", "0007-00001"]
    assert {b.document_href for b in result} == {"x.xhtml"}
    assert [b.tokens for b in result] == [2, 4]


def test_nav_labels_are_blocks() -> None:
    body = (
        "<nav epub:type='toc'><ol>"
        "<li><a href='a.xhtml'>One <em>A</em></a><ol><li><span>Sub</span></li></ol></li>"
        "</ol></nav>"
        "<ol><li><a href='b.xhtml'>Not in a nav</a></li></ol>"
    )

    assert summary(body) == [
        ("toc_label", "One ⟦1⟧A⟦/1⟧"),
        ("toc_label", "Sub"),
        ("list_item", "⟦1⟧Not in a nav⟦/1⟧"),
    ]


def test_document_title() -> None:
    def title(body: str, head: str = "<title>Doc title</title>") -> str | None:
        data = (
            f'<html xmlns="http://www.w3.org/1999/xhtml"><head>{head}</head>'
            f"<body>{body}</body></html>"
        )
        parsed = parse_document(data.encode())
        found = [t.block for t in segment(parsed.root, doc_index=0, href="x")]
        return document_title(parsed.root, found)

    assert title("<p>x</p><h2>The <em>real</em> title</h2>") == "The real title"
    assert title("<p>x</p>") == "Doc title"
    assert title("<p>x</p>", head="<title> </title>") is None
    assert title("<p>x</p>", head="") is None


def test_document_without_body() -> None:
    parsed = parse_document(b'<root xmlns="urn:x"><p>Loose text</p></root>')

    found = segment(parsed.root, doc_index=0, href="x")

    assert [(t.block.kind, t.block.locator) for t in found] == [("paragraph", "/root[1]/p[1]")]
