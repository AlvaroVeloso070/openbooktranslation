"""EPUB writer: round-trips, translations in place, packaging rules, epubcheck."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.formats.epub.writer import write_epub
from openbooktranslation.formats.errors import BookMismatchError
from openbooktranslation.model import Book
from openbooktranslation.xmlutil import parse_document
from tests.helpers.books import BOOKS, EPUB_TREES, build_epub, read_entry

TARGET = "pt-BR"
_WS = re.compile(r"[ \t\r\n]+")


def prefixed(book: Book, prefix: str = "[pt] ") -> dict[str, str]:
    return {block.id: prefix + block.source for block in book.iter_blocks()}


def identity(book: Book) -> dict[str, str]:
    return {block.id: block.source for block in book.iter_blocks()}


def entries(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def canonical(data: bytes, *, collapse_ws: bool = False) -> bytes:
    """C14N of a document; optionally with whitespace runs collapsed in text nodes."""
    root = parse_document(data).root
    if collapse_ws:
        for node in root.iter():
            if node.text is not None:
                node.text = _WS.sub(" ", node.text)
            if node.tail is not None:
                node.tail = _WS.sub(" ", node.tail)
    return etree.tostring(root, method="c14n")


def is_markup(name: str) -> bool:
    return name.endswith((".xhtml", ".ncx", ".opf"))


@pytest.fixture(params=EPUB_TREES)
def fixture_epub(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    return build_epub(request.param, tmp_path / f"{request.param}.epub")


# ---------------------------------------------------------------- round-trip


def test_identity_roundtrip(fixture_epub: Path, tmp_path: Path) -> None:
    book = read_epub(fixture_epub)
    out = tmp_path / "out.epub"

    report = write_epub(fixture_epub, book, identity(book), out, book.language or "en")

    assert report.untranslated == []
    assert report.invalid == []
    before, after = entries(fixture_epub), entries(out)
    assert list(after) == list(before)  # same entries, same order
    for name, data in before.items():
        if name.endswith((".xhtml", ".ncx")):
            assert canonical(after[name]) == canonical(data), name
        elif not name.endswith(".opf"):
            assert after[name] == data, name  # non-markup entries are byte-identical
    assert [d.model_dump() for d in read_epub(out).documents] == [
        d.model_dump() for d in book.documents
    ]


def test_double_roundtrip_through_the_codec(fixture_epub: Path, tmp_path: Path) -> None:
    """Translate every block, then translate it back: documents come back equivalent."""
    book = read_epub(fixture_epub)
    there, back = tmp_path / "there.epub", tmp_path / "back.epub"
    write_epub(fixture_epub, book, prefixed(book), there, TARGET)
    translated = read_epub(there)
    originals = {b.id: b.source for b in book.iter_blocks()}

    report = write_epub(there, translated, originals, back, book.language or "en")

    assert report.untranslated == []
    assert report.invalid == []
    before, after = entries(fixture_epub), entries(back)
    for name in before:
        if name.endswith((".xhtml", ".ncx")):
            assert canonical(after[name], collapse_ws=True) == canonical(
                before[name], collapse_ws=True
            ), name


def test_packaging_rules(fixture_epub: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.epub"
    book = read_epub(fixture_epub)

    write_epub(fixture_epub, book, prefixed(book), out, TARGET)

    with zipfile.ZipFile(out) as archive:
        infos = archive.infolist()
        assert archive.testzip() is None
    assert infos[0].filename == "mimetype"
    assert infos[0].compress_type == zipfile.ZIP_STORED
    assert infos[0].extra == b""
    assert read_entry(out, "mimetype") == b"application/epub+zip"
    with zipfile.ZipFile(fixture_epub) as source:
        assert [i.filename for i in infos] == source.namelist()
        assert [i.compress_type for i in infos] == [i.compress_type for i in source.infolist()]


# ---------------------------------------------------------------- translations in place


def test_prefix_translations_land_at_the_right_locators(tmp_path: Path) -> None:
    source = build_epub("inline-heavy", tmp_path / "in.epub")
    book = read_epub(source)
    out = tmp_path / "out.epub"

    report = write_epub(source, book, prefixed(book), out, TARGET)

    assert report.untranslated == []
    assert report.rewritten == [
        "EPUB/text/chapter.xhtml",
        "EPUB/text/notes.xhtml",
        "EPUB/nav.xhtml",
        "EPUB/package.opf",
    ]
    again = read_epub(out)
    for old, new in zip(book.iter_blocks(), again.iter_blocks(), strict=True):
        assert (new.id, new.locator, new.kind) == (old.id, old.locator, old.kind)
        assert new.source == "[pt] " + old.source
        assert new.spans == old.spans
    chapter = read_entry(out, "EPUB/text/chapter.xhtml").decode()
    assert '<h1 id="title">[pt] The <em>Inline</em> Chapter</h1>' in chapter
    assert (
        '<p>[pt] He said <em>never <strong>ever</strong></em> to <a href="notes.xhtml#n1" '
        'epub:type="noteref"><sup>1</sup></a> anyone.</p>'
    ) in chapter
    assert "<p>[pt] Run <code>make all</code> to build;" in chapter
    assert '<span translate="no">Lorem Ipsum</span>' in chapter
    assert "<pre>preformatted text\n  is skipped</pre>" in chapter
    # leading and trailing whitespace of mixed-content runs are kept
    assert '<div class="mixed">[pt] Intro text before a list.\n      <ul>' in chapter
    assert "      [pt] Closing text after the list.\n    </div>" in chapter
    assert 'aria-label="2"></span> and literal ⟦brackets⟧ too.<!-- an editorial comment -->' in (
        chapter
    )
    assert 'lang="pt-BR" xml:lang="pt-BR"' in chapter


def test_prolog_and_whitespace_are_preserved(tmp_path: Path) -> None:
    source = build_epub("minimal-epub2-ncx", tmp_path / "in.epub")
    book = read_epub(source)
    out = tmp_path / "out.epub"

    write_epub(source, book, prefixed(book), out, TARGET)

    original = (BOOKS / "minimal-epub2-ncx" / "OPS/ch01.xhtml").read_bytes()
    written = read_entry(out, "OPS/ch01.xhtml")
    prolog = original[: original.index(b"<html")]
    assert written.startswith(prolog)
    assert written.endswith(b"</html>\n")
    assert '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="pt-BR">' in written.decode()
    assert "<h2>[pt] The First Chapter</h2>" in written.decode()


def test_dc_language_is_updated(tmp_path: Path) -> None:
    source = build_epub("minimal-epub3", tmp_path / "in.epub")
    book = read_epub(source)
    out = tmp_path / "out.epub"

    write_epub(source, book, {}, out, TARGET)

    opf = read_entry(out, "OEBPS/content.opf").decode()
    assert "<dc:language>pt-BR</dc:language>" in opf
    assert opf.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<package')
    assert read_epub(out).language == "pt-BR"


def test_dc_language_is_added_when_missing(tmp_path: Path) -> None:
    opf = (BOOKS / "minimal-epub3" / "OEBPS/content.opf").read_text(encoding="utf-8")
    source = build_epub(
        "minimal-epub3",
        tmp_path / "in.epub",
        {"OEBPS/content.opf": opf.replace("<dc:language>en</dc:language>", "")},
    )
    out = tmp_path / "out.epub"

    write_epub(source, read_epub(source), {}, out, "fr")

    assert read_epub(out).language == "fr"


def test_opf_without_metadata_is_left_alone(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    opf = (BOOKS / "minimal-epub3" / "OEBPS/content.opf").read_text(encoding="utf-8")
    opf = re.sub(r"<metadata.*</metadata>", "", opf, flags=re.DOTALL)
    source = build_epub("minimal-epub3", tmp_path / "in.epub", {"OEBPS/content.opf": opf})
    out = tmp_path / "out.epub"

    report = write_epub(source, read_epub(source), {}, out, "fr")

    assert "OEBPS/content.opf" not in report.rewritten
    assert "no metadata element" in caplog.text
    assert read_entry(out, "OEBPS/content.opf") == opf.encode()


def test_untranslated_and_invalid_blocks_keep_the_source(tmp_path: Path) -> None:
    source = build_epub("minimal-epub3", tmp_path / "in.epub")
    book = read_epub(source)
    first, second, third = book.documents[0].blocks
    translations = {
        first.id: "Capítulo Um",
        third.id: "Ele subiu os degraus.",  # drops ⟦1⟧…⟦/1⟧: invalid
    }
    out = tmp_path / "out.epub"

    report = write_epub(source, book, translations, out, TARGET)

    assert second.id in report.untranslated
    assert first.id not in report.untranslated
    assert report.invalid == [third.id]
    again = read_epub(out).documents[0].blocks
    assert [b.source for b in again] == ["Capítulo Um", second.source, third.source]


def test_document_with_only_invalid_translations_is_not_rewritten(tmp_path: Path) -> None:
    source = build_epub("minimal-epub2-ncx", tmp_path / "in.epub")
    book = read_epub(source)
    ch02, ncx = book.documents[1], book.documents[2]
    translations = {ch02.blocks[0].id: "⟦9/⟧ broken", ncx.blocks[0].id: "⟦1⟧ broken"}
    out = tmp_path / "out.epub"

    report = write_epub(source, book, translations, out, TARGET)

    assert sorted(report.invalid) == sorted(translations)
    assert report.rewritten == ["OPS/content.opf"]
    assert read_entry(out, "OPS/ch02.xhtml") == read_entry(source, "OPS/ch02.xhtml")
    assert read_entry(out, "OPS/toc.ncx") == read_entry(source, "OPS/toc.ncx")


def test_ncx_labels_are_translated(tmp_path: Path) -> None:
    source = build_epub("minimal-epub2-ncx", tmp_path / "in.epub")
    book = read_epub(source)
    ncx = book.documents[2]
    translations = {ncx.blocks[0].id: "O Primeiro Capítulo", ncx.blocks[1].id: "O ⟦⟦Segundo⟧⟧"}
    out = tmp_path / "out.epub"

    write_epub(source, book, translations, out, TARGET)

    written = read_entry(out, "OPS/toc.ncx").decode()
    assert "<text>O Primeiro Capítulo</text>" in written
    assert "<text>O ⟦Segundo⟧</text>" in written
    assert "<text>An Old-Fashioned Book</text>" in written  # docTitle is not a block
    assert written.startswith(
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE ncx PUBLIC "-//NISO//DTD ncx 2005-1//EN"'
    )
    assert [b.source for b in read_epub(out).documents[2].blocks] == [
        "O Primeiro Capítulo",
        "O ⟦⟦Segundo⟧⟧",
    ]


def test_html_fallback_document_is_rewritten_as_html(tmp_path: Path) -> None:
    chapter = (
        b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01//EN">\n'
        b'<html lang="en"><head><title>Two</title></head><body>'
        b"<h1>Chapter&nbsp;Two</h1><p>Line one<br>line two</body></html>\n"
    )
    source = build_epub(
        "minimal-epub3", tmp_path / "in.epub", {"OEBPS/text/chapter2.xhtml": chapter}
    )
    book = read_epub(source)
    out = tmp_path / "out.epub"

    write_epub(source, book, prefixed(book), out, TARGET)

    written = read_entry(out, "OEBPS/text/chapter2.xhtml")
    assert written.startswith(
        b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01//EN">\n<html lang="pt-BR">'
    )
    assert b"<p>[pt] Line one<br>line two</p>" in written


def test_missing_mimetype_is_added(tmp_path: Path) -> None:
    source = build_epub("minimal-epub3", tmp_path / "in.epub", {"mimetype": None})
    out = tmp_path / "nested" / "dir" / "out.epub"

    write_epub(source, read_epub(source), {}, out, TARGET)

    with zipfile.ZipFile(out) as archive:
        first = archive.infolist()[0]
        assert (first.filename, archive.read(first)) == ("mimetype", b"application/epub+zip")


def test_mismatched_book_is_rejected(tmp_path: Path) -> None:
    source = build_epub("minimal-epub3", tmp_path / "in.epub")
    book = read_epub(source)
    block = book.documents[0].blocks[1]
    stale = book.model_copy(deep=True)
    stale.documents[0].blocks[1] = block.model_copy(update={"source": "Something else"})

    with pytest.raises(BookMismatchError, match="does not match"):
        write_epub(source, stale, {block.id: "x"}, tmp_path / "out.epub", TARGET)

    moved = book.model_copy(deep=True)
    moved.documents[0].href = "OEBPS/text/nope.xhtml"
    with pytest.raises(BookMismatchError, match="is not in"):
        write_epub(source, moved, {block.id: "x"}, tmp_path / "out.epub", TARGET)

    with pytest.raises(BookMismatchError, match="expected an EPUB"):
        write_epub(source, book.model_copy(update={"format": "txt"}), {}, tmp_path / "o", TARGET)

    ncx_source = build_epub("minimal-epub2-ncx", tmp_path / "ncx.epub")
    ncx_book = read_epub(ncx_source)
    label = ncx_book.documents[2].blocks[0]
    ncx_book.documents[2].blocks[0] = label.model_copy(update={"locator": "/ncx[1]/x[1]"})
    with pytest.raises(BookMismatchError):
        write_epub(ncx_source, ncx_book, {label.id: "y"}, tmp_path / "o.epub", TARGET)
    assert not (tmp_path / "o.epub").exists()


# ---------------------------------------------------------------- epubcheck


def run_epubcheck(path: Path) -> subprocess.CompletedProcess[str]:
    jar = os.environ.get("EPUBCHECK_JAR")
    if jar:
        java = shutil.which("java") or "java"
        command = [java, "-jar", jar, "--locale", "en", str(path)]
    else:
        command = [shutil.which("epubcheck") or "epubcheck", "--locale", "en", str(path)]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=300)


@pytest.mark.epubcheck
@pytest.mark.slow
@pytest.mark.parametrize("variant", ["source", "identity", "prefix"])
def test_epubcheck_reports_no_errors(fixture_epub: Path, tmp_path: Path, variant: str) -> None:
    book = read_epub(fixture_epub)
    target = fixture_epub
    if variant != "source":
        target = tmp_path / f"{variant}.epub"
        translations = identity(book) if variant == "identity" else prefixed(book)
        write_epub(fixture_epub, book, translations, target, TARGET)

    result = run_epubcheck(target)

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "ERROR" not in output, output
    assert "FATAL" not in output, output
