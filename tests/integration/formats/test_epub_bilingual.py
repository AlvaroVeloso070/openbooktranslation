"""Bilingual EPUB writer (E07): structure, stylesheet, languages, headings, epubcheck."""

from __future__ import annotations

import zipfile
from collections import Counter
from pathlib import Path

import pytest
from lxml import etree

from openbooktranslation.formats.epub.bilingual import (
    DEFAULT_CSS,
    BilingualOptions,
    write_bilingual_epub,
)
from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.formats.errors import BookMismatchError
from openbooktranslation.model import Book
from openbooktranslation.placeholders import strip_placeholders
from openbooktranslation.xmlutil import XHTML_NS, XML_NS, Element, local_name, parse_xml
from tests.helpers.books import EPUB_TREES, build_epub, read_entry
from tests.integration.formats.test_epub_writer import run_epubcheck

TARGET = "pt-BR"
XML_LANG = f"{{{XML_NS}}}lang"
H = f"{{{XHTML_NS}}}"


def prefixed(book: Book, prefix: str = "[pt] ") -> dict[str, str]:
    return {block.id: prefix + block.source for block in book.iter_blocks()}


def write(
    tree: str,
    tmp_path: Path,
    translations: dict[str, str] | None = None,
    bilingual: BilingualOptions | None = None,
) -> tuple[Path, Book]:
    source = build_epub(tree, tmp_path / f"{tree}.epub")
    book = read_epub(source)
    out = tmp_path / "bilingual.epub"
    write_bilingual_epub(
        source,
        book,
        prefixed(book) if translations is None else translations,
        out,
        TARGET,
        bilingual=bilingual,
    )
    return out, book


def xml(epub: Path, name: str) -> Element:
    return parse_xml(read_entry(epub, name))


def text_of(element: Element) -> str:
    return "".join(element.itertext())


def translations_in(root: Element) -> list[Element]:
    return [
        node
        for node in root.iter()
        if isinstance(node.tag, str) and "obt-translation" in (node.get("class") or "").split()
    ]


# ---------------------------------------------------------------- structure


def test_each_paragraph_is_followed_by_its_translated_clone(tmp_path: Path) -> None:
    out, _ = write("public-domain-short", tmp_path)
    body = xml(out, "OEBPS/fable1.xhtml").find(f"{H}body")
    assert body is not None

    paragraphs = list(body.iter(f"{H}p"))
    originals = [p for p in paragraphs if "obt-translation" not in (p.get("class") or "")]

    assert len(paragraphs) == 2 * len(originals) == 6
    for original in originals:
        clone = original.getnext()
        assert clone is not None
        assert clone.tag == f"{H}p"
        assert clone.get("class", "").split()[-1] == "obt-translation"
        assert clone.get("lang") == clone.get(XML_LANG) == TARGET
        assert " ".join(text_of(clone).split()) == "[pt] " + " ".join(text_of(original).split())
    moral = originals[-1].getnext()
    assert moral is not None
    assert moral.get("class") == "moral obt-translation"  # the original classes are kept
    assert moral.find(f"{H}strong") is not None  # inline markup is restored


def test_the_original_text_is_untouched(tmp_path: Path) -> None:
    out, book = write("public-domain-short", tmp_path)
    root = xml(out, "OEBPS/fable2.xhtml")
    texts = [" ".join(text_of(p).split()) for p in root.iter(f"{H}p")]

    for block in book.documents[2].blocks[1:]:
        assert " ".join(strip_placeholders(block.source).split()) in texts


def test_list_items_cells_and_runs_get_an_inner_span(tmp_path: Path) -> None:
    out, _ = write("inline-heavy", tmp_path)
    root = xml(out, "EPUB/text/chapter.xhtml")

    items = list(root.iter(f"{H}li"))
    assert len(items) == 2  # no list item was added
    for item in items:
        [span] = translations_in(item)
        assert span.tag == f"{H}span"
        assert span.get("class") == "obt-translation obt-block"
        assert span.get("lang") == span.get(XML_LANG) == TARGET
    assert len(list(root.iter(f"{H}td"))) == 2  # no column was added
    cell = next(root.iter(f"{H}td"))
    assert text_of(cell) == "Alpha[pt] Alpha"

    mixed = next(n for n in root.iter(f"{H}div") if n.get("class") == "mixed")
    spans = [n for n in mixed if "obt-block" in (n.get("class") or "")]
    assert [text_of(s) for s in spans] == [
        "[pt] Intro text before a list.",
        "[pt] Closing text after the list.",
    ]
    # The first run's translation comes right after the run, before the list.
    assert mixed[0] is spans[0]
    assert local_name(mixed[1]) == "ul"


def test_inserted_nodes_have_no_ids(tmp_path: Path) -> None:
    out, _ = write("inline-heavy", tmp_path)
    root = xml(out, "EPUB/text/chapter.xhtml")

    ids = Counter(node.get("id") for node in root.iter() if node.get("id") is not None)

    assert ids
    assert max(ids.values()) == 1
    clone = next(p for p in translations_in(root) if "Page break here" in text_of(p))
    pagebreak = next(n for n in clone.iter() if n.get("role") == "doc-pagebreak")
    assert pagebreak.get("id") is None


def test_untranslated_and_unchanged_blocks_are_left_alone(tmp_path: Path) -> None:
    source = build_epub("minimal-epub3", tmp_path / "src.epub")
    book = read_epub(source)
    chapter = book.documents[0].blocks
    translations = {
        chapter[1].id: "O faroleiro acordou antes do amanhecer.",
        chapter[2].id: chapter[2].source,  # identical: nothing to add
    }
    out = tmp_path / "out.epub"

    report = write_bilingual_epub(source, book, translations, out, TARGET)

    root = xml(out, "OEBPS/text/chapter%201.xhtml".replace("%20", " "))
    assert [text_of(n) for n in translations_in(root)] == [
        "O faroleiro acordou antes do amanhecer."
    ]
    assert chapter[0].id in report.untranslated
    assert chapter[2].id not in report.untranslated
    assert report.rewritten == ["OEBPS/text/chapter 1.xhtml", "OEBPS/content.opf"]


def test_invalid_translations_are_reported_and_skipped(tmp_path: Path) -> None:
    source = build_epub("minimal-epub3", tmp_path / "src.epub")
    book = read_epub(source)
    emphasis = book.documents[0].blocks[2]  # "He climbed the ⟦1⟧...⟦/1⟧ steps to the lamp."
    out = tmp_path / "out.epub"

    report = write_bilingual_epub(source, book, {emphasis.id: "no placeholders"}, out, TARGET)

    assert report.invalid == [emphasis.id]
    assert report.rewritten == ["OEBPS/content.opf"]
    with zipfile.ZipFile(out) as archive:
        assert "OEBPS/obt-bilingual.css" not in archive.namelist()


# ---------------------------------------------------------------- headings and TOC


def test_headings_show_original_and_translation_by_default(tmp_path: Path) -> None:
    out, _ = write("inline-heavy", tmp_path)
    heading = xml(out, "EPUB/text/chapter.xhtml").find(f".//{H}h1")
    assert heading is not None

    assert text_of(heading) == "The Inline Chapter / [pt] The Inline Chapter"
    assert heading.get("id") == "title"
    [span] = translations_in(heading)
    assert span.get("class") == "obt-translation"
    assert span.get("lang") == TARGET
    assert span.find(f"{H}em") is not None


def test_navigation_labels_show_both(tmp_path: Path) -> None:
    out, _ = write("inline-heavy", tmp_path)
    nav = xml(out, "EPUB/nav.xhtml")

    labels = [text_of(a) for a in nav.iter(f"{H}a")]

    assert labels == [
        "The Inline Chapter / [pt] The Inline Chapter",
        "Notes / [pt] Notes",
    ]
    assert len(list(nav.iter(f"{H}li"))) == 2


def test_headings_can_show_the_translation_only(tmp_path: Path) -> None:
    out, _ = write("inline-heavy", tmp_path, bilingual=BilingualOptions(headings="translation"))
    root = xml(out, "EPUB/text/chapter.xhtml")
    heading = root.find(f".//{H}h1")
    assert heading is not None

    assert text_of(heading) == "[pt] The Inline Chapter"
    assert heading.get("lang") == heading.get(XML_LANG) == TARGET
    assert [text_of(a) for a in xml(out, "EPUB/nav.xhtml").iter(f"{H}a")] == [
        "[pt] The Inline Chapter",
        "[pt] Notes",
    ]
    # Paragraphs are still bilingual.
    assert any(n.tag == f"{H}p" for n in translations_in(root))


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("both", "The First Chapter / [pt] The First Chapter"),
        ("translation", "[pt] The First Chapter"),
    ],
)
def test_ncx_labels(tmp_path: Path, mode: str, expected: str) -> None:
    out, _ = write(
        "minimal-epub2-ncx",
        tmp_path,
        bilingual=BilingualOptions(headings="both" if mode == "both" else "translation"),
    )
    ncx = xml(out, "OPS/toc.ncx")

    labels = [node.text for node in ncx.iter() if local_name(node) == "text"]

    assert expected in labels
    assert "An Old-Fashioned Book" in labels  # docTitle is not a block


def test_xhtml_1_1_documents_only_get_xml_lang(tmp_path: Path) -> None:
    out, _ = write("minimal-epub2-ncx", tmp_path)
    root = xml(out, "OPS/ch01.xhtml")

    [clone, *_] = [n for n in translations_in(root) if n.tag == f"{H}p"]

    assert clone.get(XML_LANG) == TARGET
    assert clone.get("lang") is None


# ---------------------------------------------------------------- stylesheet and package


def test_the_stylesheet_is_added_listed_and_linked(tmp_path: Path) -> None:
    out, _ = write("inline-heavy", tmp_path)

    assert read_entry(out, "EPUB/obt-bilingual.css").decode() == DEFAULT_CSS
    opf = xml(out, "EPUB/package.opf")
    items = {n.get("id"): n for n in opf.iter() if local_name(n) == "item"}
    css = items["obt-bilingual-css"]
    assert (css.get("href"), css.get("media-type")) == ("obt-bilingual.css", "text/css")
    links = {
        name: [link.get("href") for link in xml(out, name).iter(f"{H}link")]
        for name in ("EPUB/text/chapter.xhtml", "EPUB/text/notes.xhtml", "EPUB/nav.xhtml")
    }
    assert links == {
        "EPUB/text/chapter.xhtml": ["../obt-bilingual.css"],
        "EPUB/text/notes.xhtml": ["../obt-bilingual.css"],
        "EPUB/nav.xhtml": ["obt-bilingual.css"],
    }


def test_the_link_is_added_after_existing_stylesheets(tmp_path: Path) -> None:
    out, _ = write("minimal-epub3", tmp_path)
    head = xml(out, "OEBPS/text/chapter 1.xhtml").find(f"{H}head")
    assert head is not None

    hrefs = [link.get("href") for link in head.iter(f"{H}link")]

    assert hrefs == ["../styles/book.css", "../obt-bilingual.css"]


def test_a_custom_stylesheet_is_used(tmp_path: Path) -> None:
    css = ".obt-translation { color: teal; }\n"
    out, _ = write("minimal-epub3", tmp_path, bilingual=BilingualOptions(css=css))

    assert read_entry(out, "OEBPS/obt-bilingual.css").decode() == css


def test_the_target_language_is_added_to_the_package(tmp_path: Path) -> None:
    out, _ = write("minimal-epub3", tmp_path)
    opf = xml(out, "OEBPS/content.opf")

    languages = [n.text for n in opf.iter("{http://purl.org/dc/elements/1.1/}language")]

    assert languages == ["en", TARGET]


def test_name_clashes_get_a_suffix(tmp_path: Path) -> None:
    source = build_epub(
        "minimal-epub3",
        tmp_path / "src.epub",
        overrides={"OEBPS/obt-bilingual.css": "/* the book's own */"},
    )
    book = read_epub(source)
    out = tmp_path / "out.epub"
    opf_text = read_entry(source, "OEBPS/content.opf").decode()
    assert "obt-bilingual-css" not in opf_text

    write_bilingual_epub(source, book, prefixed(book), out, TARGET)

    assert read_entry(out, "OEBPS/obt-bilingual.css") == b"/* the book's own */"
    assert read_entry(out, "OEBPS/obt-bilingual-2.css").decode() == DEFAULT_CSS


def test_mimetype_stays_first_and_stored(tmp_path: Path) -> None:
    out, _ = write("public-domain-short", tmp_path)

    with zipfile.ZipFile(out) as archive:
        first = archive.infolist()[0]
        assert (first.filename, first.compress_type) == ("mimetype", zipfile.ZIP_STORED)
        css = archive.getinfo("OEBPS/obt-bilingual.css")
        assert css.compress_type == zipfile.ZIP_DEFLATED


def test_not_an_epub_book(tmp_path: Path) -> None:
    source = build_epub("minimal-epub3", tmp_path / "src.epub")
    book = read_epub(source).model_copy(update={"format": "txt"})

    with pytest.raises(BookMismatchError, match="expected an EPUB"):
        write_bilingual_epub(source, book, {}, tmp_path / "o.epub", TARGET)


def test_output_is_well_formed(tmp_path: Path) -> None:
    out, _ = write("inline-heavy", tmp_path)
    with zipfile.ZipFile(out) as archive:
        for name in archive.namelist():
            if name.endswith((".xhtml", ".opf", ".ncx")):
                etree.fromstring(archive.read(name))


# ---------------------------------------------------------------- epubcheck


@pytest.mark.epubcheck
@pytest.mark.slow
@pytest.mark.parametrize("tree", EPUB_TREES)
@pytest.mark.parametrize("headings", ["both", "translation"])
def test_epubcheck_reports_no_errors(tmp_path: Path, tree: str, headings: str) -> None:
    mode = "both" if headings == "both" else "translation"
    out, _ = write(tree, tmp_path, bilingual=BilingualOptions(headings=mode))

    result = run_epubcheck(out)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "ERROR" not in output, output
    assert "FATAL" not in output, output
