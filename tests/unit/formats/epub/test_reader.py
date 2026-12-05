"""EPUB reader: container → OPF → spine, real-world quirks and security checks."""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path

import pytest

from openbooktranslation.formats.base import ArchiveLimits, FormatOptions
from openbooktranslation.formats.epub.reader import read_epub, resolve_href
from openbooktranslation.formats.errors import (
    BookTooLargeError,
    InvalidBookError,
    UnsafeBookError,
    UnsupportedBookError,
)
from tests.helpers.books import BOOKS, build_epub

MINIMAL_OPF = "OEBPS/content.opf"


def opf_without_nav() -> str:
    text = (BOOKS / "minimal-epub3" / MINIMAL_OPF).read_text(encoding="utf-8")
    nav = '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    return text.replace(f"    {nav}\n", "")


def test_epub3_spine_order_and_metadata(tmp_path: Path) -> None:
    book = read_epub(build_epub("minimal-epub3", tmp_path / "b.epub"))

    assert book.format == "epub"
    assert book.title == "A Minimal Book"
    assert book.authors == ["Ada Example", "Bob Example"]
    assert book.language == "en"
    # The manifest lists chapter 2 first; the spine decides. The nav (not in the spine) is last.
    assert [d.href for d in book.documents] == [
        "OEBPS/text/chapter 1.xhtml",  # href="text/chapter%201.xhtml" (URL-encoded)
        "OEBPS/text/chapter2.xhtml",
        "OEBPS/nav.xhtml",
    ]
    assert [d.index for d in book.documents] == [0, 1, 2]
    assert [d.title for d in book.documents] == ["Chapter One", "Chapter Two", "Contents"]
    first = book.documents[0].blocks
    assert [(b.id, b.kind) for b in first] == [
        ("0000-00000", "heading"),
        ("0000-00001", "paragraph"),
        ("0000-00002", "paragraph"),
    ]
    assert first[1].source == (
        "The lighthouse keeper woke before dawn, as he had done every morning for thirty years."
    )
    assert first[1].tokens > 0
    assert book.documents[2].blocks[1].kind == "toc_label"
    assert book.documents[2].blocks[1].source == "Chapter One"


def test_epub2_with_ncx(tmp_path: Path) -> None:
    book = read_epub(build_epub("minimal-epub2-ncx", tmp_path / "b.epub"))

    assert book.language == "en-GB"
    assert [d.href for d in book.documents] == ["OPS/ch01.xhtml", "OPS/ch02.xhtml", "OPS/toc.ncx"]
    # XHTML 1.1 doctype: named entities are resolved, not lost.
    assert book.documents[0].blocks[1].source.startswith("Mrs\u00a0Hargreaves")
    ncx = book.documents[2]
    assert ncx.title is None
    assert [(b.kind, b.source) for b in ncx.blocks] == [
        ("toc_label", "The First Chapter"),
        ("toc_label", "The Second Chapter"),
    ]


def test_missing_nav_is_tolerated(tmp_path: Path) -> None:
    path = build_epub(
        "minimal-epub3",
        tmp_path / "b.epub",
        {MINIMAL_OPF: opf_without_nav(), "OEBPS/nav.xhtml": None},
    )

    book = read_epub(path)

    assert [d.href for d in book.documents] == [
        "OEBPS/text/chapter 1.xhtml",
        "OEBPS/text/chapter2.xhtml",
    ]


def test_html_doctype_falls_back_to_html_parser(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    chapter = (
        b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01//EN">\n'
        b"<html><head><title>Two</title></head><body>"
        b"<h1>Chapter&nbsp;Two</h1><p>Line one<br>line two<p>Unclosed paragraph"
        b"</body></html>"
    )
    path = build_epub("minimal-epub3", tmp_path / "b.epub", {"OEBPS/text/chapter2.xhtml": chapter})

    with caplog.at_level(logging.WARNING):
        book = read_epub(path)

    assert "OEBPS/text/chapter2.xhtml is not well-formed XML" in caplog.text
    blocks = book.documents[1].blocks
    assert [(b.kind, b.source) for b in blocks] == [
        ("heading", "Chapter\u00a0Two"),
        ("paragraph", "Line one⟦1/⟧line two"),
        ("paragraph", "Unclosed paragraph"),
    ]
    assert blocks[0].locator == "/html[1]/body[1]/h1[1]"


def test_bom_is_tolerated(tmp_path: Path) -> None:
    bom = b"\xef\xbb\xbf"
    tree = BOOKS / "minimal-epub3"
    path = build_epub(
        "minimal-epub3",
        tmp_path / "b.epub",
        {
            MINIMAL_OPF: bom + (tree / MINIMAL_OPF).read_bytes(),
            "OEBPS/text/chapter2.xhtml": bom + (tree / "OEBPS/text/chapter2.xhtml").read_bytes(),
        },
    )

    book = read_epub(path)

    assert book.title == "A Minimal Book"
    assert book.documents[1].blocks[0].source == "Chapter Two"


def test_title_falls_back_to_file_name_and_skips_odd_spine_items(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    opf = (BOOKS / "minimal-epub3" / MINIMAL_OPF).read_text(encoding="utf-8")
    opf = opf.replace("<dc:title>A Minimal Book</dc:title>", "")
    opf = opf.replace(
        '<itemref idref="ch2"/>',
        '<itemref idref="ch2"/><itemref idref="ch1"/><itemref idref="css"/>'
        '<itemref idref="ghost"/><itemref idref="gone"/>',
    )
    opf = opf.replace(
        "</manifest>",
        '<item id="gone" href="text/gone.xhtml" media-type="application/xhtml+xml"/>'
        '<item href="no-id.xhtml" media-type="application/xhtml+xml"/></manifest>',
    )
    path = build_epub("minimal-epub3", tmp_path / "my-book.epub", {MINIMAL_OPF: opf})

    with caplog.at_level(logging.INFO):
        book = read_epub(path)

    assert book.title == "my-book"
    assert [d.href for d in book.documents][:2] == [
        "OEBPS/text/chapter 1.xhtml",
        "OEBPS/text/chapter2.xhtml",
    ]
    assert "spine item 'ghost' is not in the manifest" in caplog.text
    assert "OEBPS/text/gone.xhtml is missing from the archive" in caplog.text
    assert "skipping non-XHTML spine item OEBPS/styles/book.css" in caplog.text


def test_ncx_found_by_media_type_without_spine_toc(tmp_path: Path) -> None:
    opf = (BOOKS / "minimal-epub2-ncx" / "OPS/content.opf").read_text(encoding="utf-8")
    path = build_epub(
        "minimal-epub2-ncx",
        tmp_path / "b.epub",
        {"OPS/content.opf": opf.replace('<spine toc="ncx">', "<spine>")},
    )

    assert read_epub(path).documents[-1].href == "OPS/toc.ncx"


def test_resolve_href() -> None:
    assert resolve_href("OEBPS/content.opf", "text/chapter%201.xhtml#x") == (
        "OEBPS/text/chapter 1.xhtml"
    )
    assert resolve_href("OEBPS/text/a.xhtml", "../img/b.png") == "OEBPS/img/b.png"
    assert resolve_href("content.opf", "a%C3%A9.xhtml") == "aé.xhtml"
    for bad in ("../../etc/passwd", "/etc/passwd", "http://example.com/x"):
        with pytest.raises(UnsafeBookError):
            resolve_href("OEBPS/content.opf", bad)


# ---------------------------------------------------------------- invalid input


def test_not_a_zip(tmp_path: Path) -> None:
    path = tmp_path / "b.epub"
    path.write_bytes(b"definitely not a zip")

    with pytest.raises(InvalidBookError, match="not a valid EPUB"):
        read_epub(path)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"META-INF/container.xml": None}, "missing META-INF/container.xml"),
        (
            {"META-INF/container.xml": "<container><rootfiles/></container>"},
            "does not name a package document",
        ),
        ({"OEBPS/content.opf": "<package><unclosed></package>"}, "not well-formed XML"),
    ],
)
def test_broken_package(tmp_path: Path, overrides: dict[str, str | None], message: str) -> None:
    path = build_epub("minimal-epub3", tmp_path / "b.epub", overrides)

    with pytest.raises(InvalidBookError, match=message):
        read_epub(path)


def test_broken_ncx(tmp_path: Path) -> None:
    path = build_epub("minimal-epub2-ncx", tmp_path / "b.epub", {"OPS/toc.ncx": "<ncx>"})

    with pytest.raises(InvalidBookError, match=r"toc\.ncx is not well-formed"):
        read_epub(path)


# ---------------------------------------------------------------- security

ENCRYPTION = """<?xml version="1.0" encoding="UTF-8"?>
<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"
            xmlns:enc="http://www.w3.org/2001/04/xmlenc#">
  <enc:EncryptedData>
    <enc:EncryptionMethod Algorithm="{algorithm}"/>
    <enc:CipherData><enc:CipherReference URI="{uri}"/></enc:CipherData>
  </enc:EncryptedData>
</encryption>
"""


def test_encrypted_spine_item_is_rejected(tmp_path: Path) -> None:
    encryption = ENCRYPTION.format(
        algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc",
        uri="OEBPS/text/chapter%201.xhtml",
    )
    path = build_epub("minimal-epub3", tmp_path / "b.epub", {"META-INF/encryption.xml": encryption})

    with pytest.raises(UnsupportedBookError) as info:
        read_epub(path)

    assert info.value.reason == "encrypted"
    assert str(info.value).startswith("encrypted: OEBPS/text/chapter 1.xhtml is encrypted")


def test_unreadable_encryption_file_is_treated_as_encrypted(tmp_path: Path) -> None:
    path = build_epub("minimal-epub3", tmp_path / "b.epub", {"META-INF/encryption.xml": "<enc"})

    with pytest.raises(UnsupportedBookError) as info:
        read_epub(path)

    assert info.value.reason == "encrypted"


@pytest.mark.parametrize(
    ("algorithm", "uri"),
    [
        ("http://www.idpf.org/2008/embedding", "OEBPS/text/chapter2.xhtml"),
        ("http://www.w3.org/2001/04/xmlenc#aes128-cbc", "OEBPS/fonts/font.otf"),
    ],
)
def test_font_obfuscation_and_other_entries_are_accepted(
    tmp_path: Path, algorithm: str, uri: str
) -> None:
    encryption = ENCRYPTION.format(algorithm=algorithm, uri=uri)
    path = build_epub("minimal-epub3", tmp_path / "b.epub", {"META-INF/encryption.xml": encryption})

    assert len(read_epub(path).documents) == 3


@pytest.mark.parametrize("name", ["../evil.txt", "OEBPS/../../evil.txt", "/abs.txt", "C:/x.txt"])
def test_zip_slip_entries_are_rejected(tmp_path: Path, name: str) -> None:
    path = build_epub("minimal-epub3", tmp_path / "b.epub")
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr(zipfile.ZipInfo(name), b"x")

    with pytest.raises(UnsafeBookError, match="unsafe path"):
        read_epub(path)


def test_rootfile_outside_archive_is_rejected(tmp_path: Path) -> None:
    container = (
        '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
        '<rootfile full-path="../content.opf" media-type="application/oebps-package+xml"/>'
        "</rootfiles></container>"
    )
    path = build_epub("minimal-epub3", tmp_path / "b.epub", {"META-INF/container.xml": container})

    with pytest.raises(UnsafeBookError):
        read_epub(path)


@pytest.mark.parametrize(
    ("limits", "message"),
    [
        (ArchiveLimits(max_entries=3), "entries"),
        (ArchiveLimits(max_entry_bytes=100), "uncompressed"),
        (ArchiveLimits(max_total_bytes=1000), "over 1000 bytes"),
    ],
)
def test_size_limits(tmp_path: Path, limits: ArchiveLimits, message: str) -> None:
    path = build_epub("minimal-epub3", tmp_path / "b.epub")

    with pytest.raises(BookTooLargeError, match=message):
        read_epub(path, FormatOptions(limits=limits))


def test_zip_bomb_entry_is_rejected_before_reading(tmp_path: Path) -> None:
    path = build_epub(
        "minimal-epub3", tmp_path / "b.epub", {"OEBPS/bomb.txt": b"\0" * (2 * 1024 * 1024)}
    )

    with pytest.raises(BookTooLargeError, match=r"bomb\.txt"):
        read_epub(path, FormatOptions(limits=ArchiveLimits(max_entry_bytes=1024 * 1024)))
