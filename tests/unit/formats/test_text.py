"""TXT and Markdown readers and writers."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from openbooktranslation.formats.base import FormatOptions
from openbooktranslation.formats.errors import BookMismatchError
from openbooktranslation.formats.text import read_md, read_txt, write_md, write_txt
from openbooktranslation.model import Book
from tests.helpers.books import TEXTS


def prefixed(book: Book) -> dict[str, str]:
    return {block.id: "[xx] " + block.source for block in book.iter_blocks()}


def identity(book: Book) -> dict[str, str]:
    return {block.id: block.source for block in book.iter_blocks()}


# ---------------------------------------------------------------- TXT


def test_txt_chapter_splitting_and_paragraphs() -> None:
    book = read_txt(TEXTS / "chapters.txt")

    assert book.format == "txt"
    assert book.title == "chapters"
    assert [(d.href, d.title) for d in book.documents] == [
        ("main-0000", None),
        ("main-0001", "CHAPTER I"),
        ("main-0002", "Chapter II"),
    ]
    chapter = book.documents[1]
    assert [(b.kind, b.locator, b.source) for b in chapter.blocks] == [
        ("heading", "5-5", "CHAPTER I"),
        ("paragraph", "6-6", "The Departure"),
        (
            "paragraph",
            "8-10",
            "Marta packed her bag the night before, folding each shirt twice, the way her "
            "grandmother had taught her.",
        ),
        ("paragraph", "12-12", '"Take the lantern," her father said.'),
    ]
    assert [b.id for b in chapter.blocks][:2] == ["0001-00000", "0001-00001"]


def test_txt_without_headings_is_one_document() -> None:
    book = read_txt(TEXTS / "plain.txt")

    assert [d.href for d in book.documents] == ["main"]
    assert [b.source for b in book.documents[0].blocks] == [
        "A note on the kitchen table said only: back soon.",
        "Nobody knew who had written it, and nobody asked. The kettle was still warm.",
    ]


def test_txt_custom_chapter_patterns(tmp_path: Path) -> None:
    path = tmp_path / "b.txt"
    path.write_text(
        "Intro.\n\n*** PART ONE ***\nText one.\n\n*** PART TWO ***\nText two.\n", encoding="utf-8"
    )

    book = read_txt(path, FormatOptions(chapter_patterns=(r"^\*\*\* part",)))

    assert [d.title for d in book.documents] == [None, "*** PART ONE ***", "*** PART TWO ***"]


@pytest.mark.parametrize("name", ["chapters.txt", "plain.txt"])
def test_txt_identity_roundtrip(tmp_path: Path, name: str) -> None:
    book = read_txt(TEXTS / name)
    out = tmp_path / name

    report = write_txt(TEXTS / name, book, identity(book), out, "pt-BR")

    assert report.untranslated == []
    assert report.invalid == []
    assert out.read_bytes() == (TEXTS / name).read_bytes()


def test_txt_prefix_translation(tmp_path: Path) -> None:
    book = read_txt(TEXTS / "chapters.txt")
    out = tmp_path / "out.txt"

    write_txt(TEXTS / "chapters.txt", book, prefixed(book), out, "pt-BR")

    lines = out.read_text(encoding="utf-8").split("\n")
    assert lines[0].startswith("[xx] The Lantern Road A short tale")  # two lines became one
    assert lines[3] == "[xx] CHAPTER I"
    assert lines[6] == (
        "[xx] Marta packed her bag the night before, folding each shirt twice, the way her "
        "grandmother had taught her."
    )
    assert lines[7] == ""
    assert lines[8] == '    [xx] "Take the lantern," her father said.'  # indentation kept
    # "[xx] CHAPTER I" no longer matches the chapter patterns, so the output is one document
    reread = read_txt(out)
    assert [d.href for d in reread.documents] == ["main"]
    assert any(b.source.startswith("[xx] Marta") for b in reread.iter_blocks())


def test_txt_crlf_bom_brackets_and_reports(tmp_path: Path) -> None:
    source = tmp_path / "in.txt"
    source.write_bytes("﻿One ⟦a⟧.\r\n\r\nTwo.\r\n\r\nThree.\r\n".encode())
    book = read_txt(source)
    one, two, three = book.iter_blocks()
    assert one.source == "One ⟦⟦a⟧⟧."
    out = tmp_path / "out.txt"

    report = write_txt(source, book, {one.id: "Um ⟦⟦a⟧⟧.", two.id: "Dois ⟦1/⟧"}, out, "pt")

    assert report.untranslated == [three.id]
    assert report.invalid == [two.id]
    assert out.read_bytes() == "﻿Um ⟦a⟧.\r\n\r\nTwo.\r\n\r\nThree.\r\n".encode()


def test_txt_latin1_fallback(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    source = tmp_path / "old.txt"
    source.write_bytes("Café crème.\n".encode("latin-1"))

    with caplog.at_level(logging.WARNING):
        book = read_txt(source)

    assert "not valid UTF-8" in caplog.text
    assert book.documents[0].blocks[0].source == "Café crème."


def test_txt_mismatch(tmp_path: Path) -> None:
    book = read_txt(TEXTS / "plain.txt")
    changed = tmp_path / "plain.txt"
    changed.write_text("Different text.\n\nAnd more.\n", encoding="utf-8")
    shorter = tmp_path / "short.txt"
    shorter.write_text("Only one paragraph.\n", encoding="utf-8")

    with pytest.raises(BookMismatchError):
        write_txt(changed, book, {}, tmp_path / "o.txt", "pt")
    with pytest.raises(BookMismatchError):
        write_txt(shorter, book, {}, tmp_path / "o.txt", "pt")


# ---------------------------------------------------------------- Markdown


def test_md_blocks_and_documents() -> None:
    book = read_md(TEXTS / "book.md")

    assert book.format == "md"
    assert book.title == "The Garden Book"
    assert [(d.href, d.title) for d in book.documents] == [
        ("main-0000", "The Garden Book"),
        ("main-0001", "Harvest"),  # a setext "===" heading is level 1
        ("main-0002", "Appendix"),
    ]
    first = book.documents[0].blocks
    assert [(b.kind, b.source) for b in first] == [
        ("heading", "The Garden Book"),
        ("paragraph", "Written for the ⟦1⟧OpenBookTranslation⟦/1⟧ test suite (CC0 1.0)."),
        ("heading", "Planting"),
        (
            "paragraph",
            "Plant the seeds in ⟦1⟧early spring⟦/1⟧, after the last frost. "
            "Water them every ⟦2⟧morning⟦/2⟧.",
        ),
        ("list_item", "Tomatoes need ⟦1⟧full sun⟦/1⟧"),
        ("list_item", "Basil grows well in pots and likes warm nights"),
        ("paragraph", "Patience is the gardener's best tool."),
        ("paragraph", "Use the ⟦1/⟧ kit before planting.⟦2/⟧ Then rest."),
    ]
    harvest = book.documents[1].blocks
    assert [(b.kind, b.source) for b in harvest] == [
        ("heading", "Harvest"),
        ("paragraph", "Pick the fruit when it is ripe. See ⟦1/⟧ or ⟦2/⟧."),
    ]
    link = first[3].spans[1]
    assert (link.tag, link.attrs) == (
        "a",
        {"href": "https://example.com/water", "title": "Watering guide"},
    )
    assert [(s.tag, s.raw) for s in first[7].spans] == [("code", "`soil-test`"), ("html", "<br>")]
    assert [s.raw for s in harvest[1].spans] == [
        "<https://example.com/harvest>",
        "![a basket](basket.png)",
    ]
    sources = " ".join(b.source for b in book.iter_blocks())
    assert "fenced code" not in sources
    assert "Tomato | 80" not in sources
    assert [b.locator for b in first[:4]] == ["1-1", "3-3", "5-5", "7-8"]


def test_md_identity_roundtrip(tmp_path: Path) -> None:
    book = read_md(TEXTS / "book.md")
    out = tmp_path / "book.md"

    write_md(TEXTS / "book.md", book, identity(book), out, "pt-BR")

    assert out.read_bytes() == (TEXTS / "book.md").read_bytes()


def test_md_prefix_translation(tmp_path: Path) -> None:
    book = read_md(TEXTS / "book.md")
    out = tmp_path / "out.md"

    report = write_md(TEXTS / "book.md", book, prefixed(book), out, "pt-BR")

    assert report.untranslated == []
    assert report.invalid == []
    text = out.read_text(encoding="utf-8")
    assert "# \\[xx\\] The Garden Book\n" in text
    assert (
        "\\[xx\\] Plant the seeds in **early spring**, after the last frost. Water them every "
        '[morning](https://example.com/water "Watering guide").\n'
    ) in text
    assert "- \\[xx\\] Basil grows well in pots and likes warm nights\n\n" in text
    assert "> \\[xx\\] Patience is the gardener's best tool.\n\n" in text
    assert "\\[xx\\] Harvest\n=======\n" in text
    assert "1. \\[xx\\] Keep notes ~~every~~ most days.\n" in text
    # fenced code and tables are untouched
    assert '```python\n# fenced code is never translated\nprint("hello")\n```' in text
    assert "| Tomato | 80   |" in text
    again = read_md(out)
    assert [b.source for b in again.iter_blocks()] == [
        "[xx] " + b.source for b in book.iter_blocks()
    ]


def test_md_rendering_details(tmp_path: Path) -> None:
    source = tmp_path / "in.md"
    source.write_text(
        "Line one\\\nline two with `` a`b `` and `` `x` `` and [x](<a(b>).\n\n"
        "Plain paragraph.\n\n"
        "Another one.\n\n"
        "*Emphasis* and __strong__.\n",
        encoding="utf-8",
    )
    book = read_md(source)
    hard, plain, another, emphasis = book.iter_blocks()
    assert hard.source == "Line one⟦1/⟧line two with ⟦2/⟧ and ⟦3/⟧ and ⟦4⟧x⟦/4⟧."
    translations = {
        hard.id: "Linha um⟦1/⟧linha dois com ⟦2/⟧ e ⟦3/⟧ e ⟦4⟧x⟦/4⟧.",
        plain.id: "1984. Um ano",
        another.id: "- não é lista & <tag> [x] *y*",
        emphasis.id: "⟦1⟧Ênfase⟦/1⟧ e ⟦2⟧forte⟦/2⟧.",
    }
    out = tmp_path / "out.md"

    write_md(source, book, translations, out, "pt")

    assert out.read_text(encoding="utf-8") == (
        "Linha um\\\nlinha dois com ``a`b`` e `` `x` `` e [x](<a(b>).\n\n"
        "1984\\. Um ano\n\n"
        "\\- não é lista \\& \\<tag\\> \\[x\\] \\*y\\*\n\n"
        "*Ênfase* e __forte__.\n"
    )
    assert [b.source for b in read_md(out).iter_blocks()][1:3] == [
        "1984. Um ano",
        "- não é lista & <tag> [x] *y*",
    ]


def test_md_invalid_translation_and_mismatch(tmp_path: Path) -> None:
    book = read_md(TEXTS / "book.md")
    block = book.documents[0].blocks[1]
    out = tmp_path / "out.md"

    report = write_md(TEXTS / "book.md", book, {block.id: "no placeholders"}, out, "pt")

    assert report.invalid == [block.id]
    assert out.read_bytes() == (TEXTS / "book.md").read_bytes()
    with pytest.raises(BookMismatchError):
        write_md(TEXTS / "plain.txt", book, {}, out, "pt")
