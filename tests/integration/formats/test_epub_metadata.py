"""The translated title and authors written into an EPUB's OPF and NCX (E16)."""

from __future__ import annotations

import zipfile
from pathlib import Path

from lxml import etree

from openbooktranslation.formats.epub.metadata import set_epub_metadata
from openbooktranslation.formats.epub.reader import read_epub
from tests.helpers.books import BOOKS, build_epub

OPF_NS = "http://www.idpf.org/2007/opf"
DC = "{http://purl.org/dc/elements/1.1/}"
NCX = "{http://www.daisy.org/z3986/2005/ncx/}"
EPUB3_OPF = "OEBPS/content.opf"
EPUB2_OPF = "OPS/content.opf"


def read(path: Path, name: str) -> bytes:
    with zipfile.ZipFile(path) as archive:
        return archive.read(name)


def entries(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def opf_root(path: Path, name: str) -> etree._Element:
    return etree.fromstring(read(path, name))


def creators(root: etree._Element) -> list[str]:
    return [node.text or "" for node in root.iter(f"{DC}creator")]


def epub3_with(tmp_path: Path, metadata: str) -> Path:
    """public-domain-short with another ``<metadata>`` content."""
    opf = (BOOKS / "public-domain-short" / EPUB3_OPF).read_text(encoding="utf-8")
    start = opf.index("<metadata")
    start = opf.index(">", start) + 1
    end = opf.index("</metadata>")
    return build_epub(
        "public-domain-short",
        tmp_path / "in.epub",
        {EPUB3_OPF: opf[:start] + metadata + opf[end:]},
    )


EPUB3_METADATA = """
    <dc:identifier id="id">urn:uuid:5b0c3c56-1f8e-4a52-9d55-0e3a1a000004</dc:identifier>
    <dc:title id="sub">A Subtitle First</dc:title>
    <dc:title id="main">Three Fables of Aesop</dc:title>
    <meta refines="#main" property="title-type">main</meta>
    <meta refines="#main" property="file-as">Three Fables of Aesop</meta>
    <meta refines="#sub" property="title-type">subtitle</meta>
    <dc:creator id="author">Aesop</dc:creator>
    <meta refines="#author" property="role" scheme="marc:relators">aut</meta>
    <meta refines="#author" property="file-as">Aesop</meta>
    <meta refines="#author" property="alternate-script" xml:lang="el">Αἴσωπος</meta>
    <dc:creator id="ill">Arthur Rackham</dc:creator>
    <meta refines="#ill" property="role" scheme="marc:relators">ill</meta>
    <dc:language>en</dc:language>
    <meta name="calibre:title_sort" content="Three Fables of Aesop"/>
    <meta property="dcterms:modified">2026-01-01T00:00:00Z</meta>
    <meta name="cover" content="cover-image"/>
  """


def test_epub3_main_title_and_author_are_replaced(tmp_path: Path) -> None:
    source = epub3_with(tmp_path, EPUB3_METADATA)
    out = tmp_path / "out.epub"

    set_epub_metadata(
        source, out, title="Três Fábulas de Esopo", authors=["Esopo", "Arthur Rackham"]
    )

    root = opf_root(out, EPUB3_OPF)
    titles = {node.get("id"): node.text for node in root.iter(f"{DC}title")}
    assert titles == {"sub": "A Subtitle First", "main": "Três Fábulas de Esopo"}
    # Two names for one author: the author is replaced; the illustrator is already there.
    assert creators(root) == ["Esopo", "Arthur Rackham"]
    metas = [
        (meta.get("refines"), meta.get("property"), meta.text)
        for meta in root.iter(f"{{{OPF_NS}}}meta")
        if meta.get("refines")
    ]
    assert ("#main", "file-as", "Three Fables of Aesop") not in metas
    assert ("#main", "title-type", "main") in metas
    assert ("#ill", "role", "ill") in metas
    assert not any(refines == "#author" for refines, _, _ in metas)
    new_id = next(node.get("id") for node in root.iter(f"{DC}creator") if node.text == "Esopo")
    assert (f"#{new_id}", "role", "aut") in metas
    names = [meta.get("name") for meta in root.iter(f"{{{OPF_NS}}}meta")]
    assert "calibre:title_sort" not in names
    text = read(out, EPUB3_OPF).decode()
    assert "<meta refines=" in text  # not "<opf:meta": the default namespace is kept
    assert "opf:meta" not in text
    book = read_epub(out)
    assert book.title == "A Subtitle First"  # the reader takes the first dc:title
    assert book.authors == ["Esopo", "Arthur Rackham"]


def test_same_number_of_authors_replaces_them_in_place(tmp_path: Path) -> None:
    source = epub3_with(tmp_path, EPUB3_METADATA)
    out = tmp_path / "out.epub"

    set_epub_metadata(source, out, title="Fábulas", authors=["Esopo"])

    root = opf_root(out, EPUB3_OPF)
    assert creators(root) == ["Esopo", "Arthur Rackham"]
    author = next(root.iter(f"{DC}creator"))
    assert author.get("id") == "author"  # the same element
    metas = [
        (meta.get("refines"), meta.get("property"))
        for meta in root.iter(f"{{{OPF_NS}}}meta")
        if meta.get("refines") == "#author"
    ]
    assert metas == [("#author", "role")]  # file-as and alternate-script are gone


def test_public_domain_short_round_trip(tmp_path: Path) -> None:
    source = build_epub("public-domain-short", tmp_path / "in.epub")
    out = tmp_path / "out.epub"

    set_epub_metadata(source, out, title="Três Fábulas de Esopo", authors=["Esopo"])

    book = read_epub(out)
    assert (book.title, book.authors) == ("Três Fábulas de Esopo", ["Esopo"])
    ncx = etree.fromstring(read(out, "OEBPS/toc.ncx"))
    assert ncx.findtext(f"{NCX}docTitle/{NCX}text") == "Três Fábulas de Esopo"
    before, after = entries(source), entries(out)
    assert list(before) == list(after)
    changed = sorted(name for name in before if before[name] != after[name])
    assert changed == ["OEBPS/content.opf", "OEBPS/toc.ncx"]


def test_epub2_author_attributes_and_ncx(tmp_path: Path) -> None:
    opf = (BOOKS / "minimal-epub2-ncx" / EPUB2_OPF).read_text(encoding="utf-8")
    opf = opf.replace(
        '<dc:creator opf:role="aut">Carol Example</dc:creator>',
        '<dc:creator opf:role="aut" opf:file-as="Example, Carol">Carol Example</dc:creator>\n'
        '    <dc:creator opf:role="ill">Ivy Drawer</dc:creator>',
    )
    ncx = (BOOKS / "minimal-epub2-ncx" / "OPS" / "toc.ncx").read_text(encoding="utf-8")
    ncx = ncx.replace(
        "  </docTitle>\n",
        "  </docTitle>\n  <docAuthor>\n    <text>Carol Example</text>\n  </docAuthor>\n",
    )
    source = build_epub(
        "minimal-epub2-ncx", tmp_path / "in.epub", {EPUB2_OPF: opf, "OPS/toc.ncx": ncx}
    )
    out = tmp_path / "out.epub"

    set_epub_metadata(source, out, title="Um Livro Antiquado", authors=["Carolina Exemplo"])

    root = opf_root(out, EPUB2_OPF)
    author, illustrator = root.iter(f"{DC}creator")
    assert (author.text, author.get(f"{{{OPF_NS}}}role")) == ("Carolina Exemplo", "aut")
    assert author.get(f"{{{OPF_NS}}}file-as") is None
    assert (illustrator.text, illustrator.get(f"{{{OPF_NS}}}role")) == ("Ivy Drawer", "ill")
    toc = etree.fromstring(read(out, "OPS/toc.ncx"))
    assert toc.findtext(f"{NCX}docTitle/{NCX}text") == "Um Livro Antiquado"
    assert [n.findtext(f"{NCX}text") for n in toc.iter(f"{NCX}docAuthor")] == ["Carolina Exemplo"]
    assert read(out, "OPS/toc.ncx").startswith(b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE')
    book = read_epub(out)
    assert (book.title, book.authors) == ("Um Livro Antiquado", ["Carolina Exemplo", "Ivy Drawer"])


def test_epub2_new_authors_get_the_aut_role(tmp_path: Path) -> None:
    ncx = (BOOKS / "minimal-epub2-ncx" / "OPS" / "toc.ncx").read_text(encoding="utf-8")
    ncx = ncx.replace(
        "  </docTitle>\n",
        "  </docTitle>\n  <docAuthor>\n    <text>Carol Example</text>\n  </docAuthor>\n",
    )
    source = build_epub("minimal-epub2-ncx", tmp_path / "in.epub", {"OPS/toc.ncx": ncx})
    out = tmp_path / "out.epub"

    set_epub_metadata(source, out, title="Livro", authors=["Ana", "Bia"])

    root = opf_root(out, EPUB2_OPF)
    assert [(n.text, n.get(f"{{{OPF_NS}}}role")) for n in root.iter(f"{DC}creator")] == [
        ("Ana", "aut"),
        ("Bia", "aut"),
    ]
    text = read(out, EPUB2_OPF).decode()
    assert '<dc:creator opf:role="aut">Ana</dc:creator>\n    <dc:creator' in text
    toc = etree.fromstring(read(out, "OPS/toc.ncx"))
    assert [n.findtext(f"{NCX}text") for n in toc.iter(f"{NCX}docAuthor")] == ["Ana", "Bia"]


def test_no_authors_removes_the_author_creators(tmp_path: Path) -> None:
    source = epub3_with(tmp_path, EPUB3_METADATA)
    out = tmp_path / "out.epub"

    set_epub_metadata(source, out, title="Fábulas", authors=[])

    assert creators(opf_root(out, EPUB3_OPF)) == ["Arthur Rackham"]


def test_authors_are_added_when_the_book_has_none(tmp_path: Path) -> None:
    source = epub3_with(
        tmp_path,
        '\n    <dc:identifier id="id">x</dc:identifier>\n    <dc:language>en</dc:language>\n  ',
    )
    out = tmp_path / "out.epub"

    set_epub_metadata(source, out, title="Fábulas", authors=["Esopo"])

    root = opf_root(out, EPUB3_OPF)
    assert [node.text for node in root.iter(f"{DC}title")] == ["Fábulas"]
    assert creators(root) == ["Esopo"]
    book = read_epub(out)
    assert (book.title, book.authors) == ("Fábulas", ["Esopo"])


def test_unchanged_metadata_keeps_the_opf_bytes(tmp_path: Path) -> None:
    source = build_epub("public-domain-short", tmp_path / "in.epub")
    out = tmp_path / "out.epub"

    set_epub_metadata(source, out, title="Three Fables of Aesop", authors=["Aesop"])

    assert entries(out) == entries(source)
