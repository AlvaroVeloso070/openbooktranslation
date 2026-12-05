"""EPUB → Typst document (E16-7): preamble, images, spine order, cover, snapshot.

The snapshot lives in ``snapshots/``. After an intentional change, regenerate it with
``OBT_UPDATE_SNAPSHOTS=1 uv run pytest tests/unit/formats/pdf_export/test_document.py`` and
review the diff.
"""

from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from openbooktranslation.formats.pdf_export import document
from openbooktranslation.formats.pdf_export.document import (
    PAPERS,
    ImageStore,
    PdfOptions,
    cover_page,
    epub_to_typst,
    preamble,
    prepare_image,
    title_page,
)
from openbooktranslation.formats.pdf_export.typst_markup import ImageRef
from tests.helpers.books import BOOKS, build_epub, fables_with_cover

SNAPSHOTS = Path(__file__).parent / "snapshots"
FABLES = "public-domain-short"


def assert_snapshot(name: str, text: str) -> None:
    path = SNAPSHOTS / name
    if os.environ.get("OBT_UPDATE_SNAPSHOTS") == "1":
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.is_file(), f"missing snapshot {path}; run with OBT_UPDATE_SNAPSHOTS=1"
    assert text == path.read_text(encoding="utf-8")


def image(size: tuple[int, int] = (40, 30), *, mode: str = "RGB", fmt: str = "PNG") -> bytes:
    color: object = (0, 60, 90, 0) if mode == "CMYK" else (40, 90, 160)
    if mode in ("RGBA", "LA"):
        color = (40, 90, 160, 128) if mode == "RGBA" else (40, 128)
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, format=fmt)  # type: ignore[arg-type]
    return out.getvalue()


def with_cover_page(cover: bytes, name: str = "cover.png") -> dict[str, bytes | str | None]:
    """public-domain-short with a raster cover and an image-only cover page first."""
    opf = (BOOKS / FABLES / "OEBPS/content.opf").read_text(encoding="utf-8")
    opf = opf.replace(
        '<item id="cover-image" href="cover.svg" media-type="image/svg+xml"'
        ' properties="cover-image"/>',
        f'<item id="cover-image" href="{name}" media-type="image/png" properties="cover-image"/>'
        '\n    <item id="coverpage" href="cover.xhtml" media-type="application/xhtml+xml"/>',
    ).replace('<itemref idref="title"/>', '<itemref idref="coverpage"/><itemref idref="title"/>')
    page = (
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Cover</title></head>'
        f'<body><div><img src="{name}" alt="Cover"/></div></body></html>'
    )
    return {"OEBPS/content.opf": opf, f"OEBPS/{name}": cover, "OEBPS/cover.xhtml": page}


def to_typst(epub: Path, tmp_path: Path, **kwargs: object) -> tuple[str, document.PdfReport]:
    args: dict[str, object] = {
        "language": "pt-BR",
        "title": "Três Fábulas",
        "authors": ["Esopo"],
        "cover": None,
        "options": PdfOptions(),
    }
    args.update(kwargs)
    return epub_to_typst(epub, tmp_path / "assets", **args)  # type: ignore[arg-type]


# ---------------------------------------------------------------- preamble and pages


@pytest.mark.parametrize("page_size", sorted(PAPERS))
def test_preamble_per_page_size(page_size: document.PageSize) -> None:
    text = preamble(
        language="pt-BR",
        title='O "Livro" \\ #1',
        authors=["Ana", "Bia"],
        options=PdfOptions(page_size=page_size),
    )

    assert '#set document(title: "O \\"Livro\\" \\\\ #1", author: ("Ana", "Bia", ))' in text
    assert f"#set page({PAPERS[page_size].size}, margin:" in text
    assert 'lang: "pt", region: "BR"' in text
    assert '"Libertinus Serif"' in text


def test_preamble_without_authors() -> None:
    text = preamble(language="xx-invalid!", title="T", authors=[], options=PdfOptions())

    assert '#set document(title: "T", author: ())' in text
    assert 'lang: "xx"' in text


def test_text_areas_fit_inside_the_paper() -> None:
    for paper in PAPERS.values():
        area = paper.area
        assert 0 < area.width < paper.width * document.MM_TO_PT
        assert 0 < area.height < paper.height * document.MM_TO_PT


def test_title_page_and_cover_page() -> None:
    assert title_page("T", ["A", "B"]) == (
        '#page(numbering: none)[#align(center + horizon)[#text(size: 2em, weight: "bold")[#"T"]'
        '\n\n#v(2em)\n#text(size: 1.2em)[#"A, B"]]]'
    )
    assert title_page("", []) == "#page(numbering: none)[#align(center + horizon)[]]"
    assert cover_page(ImageRef("assets/img-0001.png", 10, 10)) == (
        "#page(margin: 0pt, numbering: none)[#align(center + horizon, "
        'image("assets/img-0001.png", width: 100%, height: 100%, fit: "contain"))]'
    )


# ---------------------------------------------------------------- images


def test_png_jpeg_and_gif_are_kept() -> None:
    for fmt, extension in (("PNG", ".png"), ("JPEG", ".jpg"), ("GIF", ".gif")):
        data = image(fmt=fmt)
        assert prepare_image(data) == (data, extension, 40, 30)


@pytest.mark.parametrize(
    ("mode", "fmt", "extension", "out_mode"),
    [
        ("RGB", "WEBP", ".png", "RGB"),
        ("RGBA", "WEBP", ".png", "RGBA"),
        ("RGB", "BMP", ".png", "RGB"),
        ("LA", "PNG", ".png", "LA"),
    ],
)
def test_other_formats_become_png(mode: str, fmt: str, extension: str, out_mode: str) -> None:
    data, ext, width, height = prepare_image(image(mode=mode, fmt=fmt))

    assert (ext, width, height) == (extension, 40, 30)
    converted = Image.open(io.BytesIO(data))
    assert converted.format == "PNG"
    assert converted.mode in (out_mode, "RGBA")


def test_large_images_are_scaled_down(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(document, "MAX_IMAGE_SIDE", 20)

    jpeg, ext, width, height = prepare_image(image((40, 30), fmt="JPEG"))
    cmyk, cmyk_ext, _, _ = prepare_image(image((40, 30), mode="CMYK", fmt="JPEG"))
    png, png_ext, _, _ = prepare_image(image((40, 30), mode="RGBA"))

    assert (ext, width, height) == (".jpg", 20, 15)
    assert Image.open(io.BytesIO(jpeg)).size == (20, 15)
    assert (cmyk_ext, Image.open(io.BytesIO(cmyk)).mode) == (".jpg", "RGB")
    assert (png_ext, Image.open(io.BytesIO(png)).mode) == (".png", "RGBA")


def test_too_many_pixels_and_garbage_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="not a readable image"):
        prepare_image(b"GIF89a broken")
    monkeypatch.setattr(document, "MAX_PIXELS", 100)
    with pytest.raises(ValueError, match="too large"):
        prepare_image(image((40, 30)))


@pytest.mark.parametrize(
    ("svg", "size"),
    [
        ('<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80"/>', (120, 80)),
        ('<svg xmlns="http://www.w3.org/2000/svg" width="1in" height="72pt"/>', (96, 96)),
        ('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="1cm"/>', (38, 38)),
        ('<svg xmlns="http://www.w3.org/2000/svg" width="2pc" height="10px"/>', (32, 10)),
        ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0,0,300,200"/>', (300, 200)),
        ('<svg xmlns="http://www.w3.org/2000/svg" width="100%" viewBox="0 0 30 20"/>', (30, 20)),
        ('<svg xmlns="http://www.w3.org/2000/svg" width="5em" height="5em"/>', (None, None)),
        ('<svg xmlns="http://www.w3.org/2000/svg" width="-1" height="x"/>', (None, None)),
        ('<svg xmlns="http://www.w3.org/2000/svg" width="1.2.3" height="4"/>', (None, None)),
        ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 0 10"/>', (None, None)),
        ('﻿<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg"/>', (None, None)),
    ],
)
def test_svg_is_kept_with_its_size(svg: str, size: tuple[int | None, int | None]) -> None:
    data = svg.encode()

    assert prepare_image(data) == (data, ".svg", *size)


def test_broken_svg_is_rejected() -> None:
    with pytest.raises(ValueError, match="not a valid SVG"):
        prepare_image(b"<svg><unclosed></svg>")
    with pytest.raises(ValueError, match="not an image"):
        prepare_image(b"<html/>")


SVG_OPEN = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
    ' width="40" height="30">'
)


def test_svg_links_to_other_files_are_removed() -> None:
    kept = [
        '<use href="#dot"/>',
        '<use xlink:href=" #dot"/>',
        '<image href="data:image/png;base64,AAAA"/>',
        '<image xlink:href="DATA:image/JPEG,xyz"/>',
    ]
    removed = [
        '<image href="../../outside.png"/>',
        '<image xlink:href="img-0002.png"/>',  # another asset in the compilation root
        '<image href="/etc/passwd"/>',
        '<image href="file:///etc/passwd"/>',
        '<feImage href="https://example.com/a.png"/>',
        '<image href="data:image/svg+xml;base64,AAAA"/>',  # Typst does not draw nested SVG
        '<use href="other.svg#dot"/>',
        '<a href=""/>',
    ]
    svg = f"{SVG_OPEN}<!-- note --><g id='dot'/>{''.join(kept + removed)}</svg>".encode()
    notes: list[str] = []

    data, extension, width, height = prepare_image(svg, notes)

    assert (extension, width, height) == (".svg", 40, 30)
    assert notes == ["8 link(s) to other files were removed from the SVG image"]
    assert data.startswith(b"<?xml version='1.0' encoding='utf-8'?>")
    text = data.decode()
    for href in ('"#dot"', '" #dot"', "data:image/png;base64,AAAA", "DATA:image/JPEG,xyz"):
        assert href in text
    for href in ("outside.png", "img-0002", "passwd", "example.com", "svg+xml", "other.svg"):
        assert href not in text
    assert text.count("<image") == 7  # the elements stay, without their links


def test_an_svg_without_links_is_kept_byte_for_byte() -> None:
    svg = (BOOKS / FABLES / "OEBPS/cover.svg").read_bytes()
    notes: list[str] = []

    assert prepare_image(svg, notes) == (svg, ".svg", 60, 80)
    assert notes == []


def test_svg_with_external_entities_or_too_large_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entity = (
        b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        b'<svg xmlns="http://www.w3.org/2000/svg"><text>&x;</text></svg>'
    )
    internal = (
        b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY ns "http://www.w3.org/2000/svg">]>'
        b'<svg xmlns="&ns;" width="2" height="2"/>'
    )
    with pytest.raises(ValueError, match="external entities"):
        prepare_image(entity)
    assert prepare_image(internal) == (internal, ".svg", 2, 2)  # Typst reads internal ones

    monkeypatch.setattr(document, "MAX_SVG_BYTES", len(internal) - 1)
    with pytest.raises(ValueError, match=f"too large \\({len(internal)} bytes\\)"):
        prepare_image(internal)


def test_image_store(tmp_path: Path) -> None:
    epub = tmp_path / "b.epub"
    with zipfile.ZipFile(epub, "w") as archive:
        archive.writestr("OEBPS/img/a.png", image())
        archive.writestr("OEBPS/img/bad.png", b"nope")
    with zipfile.ZipFile(epub) as archive:
        store = ImageStore(archive, tmp_path / "assets", set(archive.namelist()))
        first = store.resolve("OEBPS/text/ch.xhtml", "../img/a.png")
        again = store.resolve("OEBPS/text/other.xhtml", "../img/a.png#frag")
        assert store.resolve("OEBPS/text/ch.xhtml", "../img/bad.png") is None
        assert store.resolve("OEBPS/text/ch.xhtml", "../img/none.png") is None
        assert store.resolve("OEBPS/text/ch.xhtml", "../../../etc/passwd") is None
        assert store.resolve("OEBPS/text/ch.xhtml", "https://example.com/a.png") is None
        assert store.resolve("OEBPS/text/ch.xhtml", "data:image/png;base64,AAAA") is None

    assert first == again == ImageRef("assets/img-0001.png", 40, 30)
    assert (tmp_path / "assets" / "img-0001.png").read_bytes() == image()
    assert sorted(p.name for p in (tmp_path / "assets").iterdir()) == ["img-0001.png"]
    assert len(store.warnings) == 5
    assert store.warnings[0].startswith("the image OEBPS/img/bad.png was left out: ")
    assert (
        store.warnings[1]
        == "OEBPS/text/ch.xhtml: the image OEBPS/img/none.png is missing; left out"
    )
    assert "is not in the book" in store.warnings[2]
    assert "is not in the book" in store.warnings[3]
    assert "embedded (data:) image" in store.warnings[4]


# ---------------------------------------------------------------- the document


def test_snapshot_of_a_small_book(tmp_path: Path) -> None:
    epub = build_epub("inline-heavy", tmp_path / "b.epub")

    markup, report = to_typst(epub, tmp_path, options=PdfOptions(page_size="6x9in"))

    assert_snapshot("inline-heavy.typ", markup)
    assert report.cover == "none"
    assert report.warnings == [
        "EPUB/text/chapter.xhtml: MathML formulas are not supported and were left out"
    ]


def test_spine_order_skips_the_navigation(tmp_path: Path) -> None:
    epub = build_epub(FABLES, tmp_path / "b.epub")
    opf = (BOOKS / FABLES / "OEBPS/content.opf").read_text(encoding="utf-8")
    nonlinear = build_epub(
        FABLES,
        tmp_path / "n.epub",
        {
            "OEBPS/content.opf": opf.replace('<itemref idref="fable1"/>', "").replace(
                '<itemref idref="nav" linear="no"/>',
                '<itemref idref="nav" linear="no"/><itemref idref="fable1" linear="no"/>',
            )
        },
    )

    markup, _ = to_typst(epub, tmp_path)
    reordered, _ = to_typst(nonlinear, tmp_path / "n")

    assert (
        markup.index("Three Fables of Aesop")
        < markup.index("I. The Fox")
        < markup.index("II. The Tortoise")
    )
    assert reordered.index("III. The Boy") < reordered.index("I. The Fox")
    assert '#heading(level: 1)[#"Contents"]' not in markup  # nav.xhtml is not printed
    assert "#outline(depth: 2)" in markup


def test_no_table_of_contents_when_asked_or_too_few_headings(tmp_path: Path) -> None:
    fables = build_epub(FABLES, tmp_path / "b.epub")
    one_heading = build_epub(
        "minimal-epub3",
        tmp_path / "m.epub",
        {
            "OEBPS/content.opf": (BOOKS / "minimal-epub3/OEBPS/content.opf")
            .read_text()
            .replace('<itemref idref="ch2"/>', "")
        },
    )

    assert "#outline" not in to_typst(fables, tmp_path / "a", options=PdfOptions(toc=False))[0]
    markup = to_typst(one_heading, tmp_path / "b")[0]
    assert markup.count("#heading(") == 1
    assert "#outline" not in markup


def test_a_found_cover_replaces_the_cover_page(tmp_path: Path) -> None:
    epub = build_epub(FABLES, tmp_path / "b.epub", with_cover_page(image((60, 90))))

    markup, report = to_typst(epub, tmp_path)

    assert report.cover == "found"
    page = (
        '#page(margin: 0pt, numbering: none)[#align(center + horizon, image("assets/img-0001.png"'
    )
    assert markup.count(page) == 1
    assert 'alt: "Cover"' not in markup  # the book's own cover page is left out
    assert (tmp_path / "assets" / "img-0001.png").is_file()


def test_a_chosen_cover_wins_and_a_bad_one_falls_back(tmp_path: Path) -> None:
    epub = build_epub(FABLES, tmp_path / "b.epub", fables_with_cover(image((60, 90))))

    _, custom = to_typst(epub, tmp_path / "a", cover=image((30, 30), fmt="JPEG"))
    markup, fallback = to_typst(epub, tmp_path / "b", cover=b"not an image")

    assert custom.cover == "custom"
    assert sorted(p.name for p in (tmp_path / "a" / "assets").iterdir())[0] == "img-0001.jpg"
    assert fallback.cover == "found"
    assert fallback.warnings[0].startswith("the chosen cover was left out: ")
    assert "#page(margin: 0pt" in markup


def test_an_svg_cover_is_the_cover_page(tmp_path: Path) -> None:
    """public-domain-short's own cover is SVG: e-readers cannot use it, Typst can."""
    epub = build_epub(FABLES, tmp_path / "b.epub")

    markup, report = to_typst(epub, tmp_path)

    assert report.cover == "found"
    assert report.warnings == []
    cover = (
        '#page(margin: 0pt, numbering: none)[#align(center + horizon, image("assets/img-0001.svg"'
    )
    assert markup.count(cover) == 1
    # the title page shows the same image, stored once; it is not a cover page (it has text)
    assert markup.count('"assets/img-0001.svg"') == 2
    assert "Three Fables of Aesop" in markup
    svg = (BOOKS / FABLES / "OEBPS/cover.svg").read_bytes()
    assert sorted(p.name for p in (tmp_path / "assets").iterdir()) == ["img-0001.svg"]
    assert (tmp_path / "assets" / "img-0001.svg").read_bytes() == svg


def test_an_svg_cover_page_is_left_out_and_its_links_removed(tmp_path: Path) -> None:
    opf = (BOOKS / FABLES / "OEBPS/content.opf").read_text(encoding="utf-8")
    svg = f'{SVG_OPEN}<image href="../../../etc/hostname" width="4" height="4"/></svg>'
    page = (
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Cover</title></head>'
        '<body><div><img src="cover.svg" alt="Cover"/></div></body></html>'
    )
    epub = build_epub(
        FABLES,
        tmp_path / "b.epub",
        {
            "OEBPS/content.opf": opf.replace(
                '<item id="ncx"',
                '<item id="coverpage" href="cover.xhtml" media-type="application/xhtml+xml"/>'
                '\n    <item id="ncx"',
            ).replace(
                '<itemref idref="title"/>', '<itemref idref="coverpage"/><itemref idref="title"/>'
            ),
            "OEBPS/cover.svg": svg,
            "OEBPS/cover.xhtml": page,
        },
    )

    markup, report = to_typst(epub, tmp_path)

    assert report.cover == "found"
    assert 'alt: "Cover"' not in markup  # the book's own cover page is left out
    assert report.warnings == [
        "the image OEBPS/cover.svg: 1 link(s) to other files were removed from the SVG image"
    ]
    assert b"hostname" not in (tmp_path / "assets" / "img-0001.svg").read_bytes()


def test_an_unusable_svg_cover_is_none(tmp_path: Path) -> None:
    epub = build_epub(FABLES, tmp_path / "b.epub", {"OEBPS/cover.svg": b"<svg"})

    markup, report = to_typst(epub, tmp_path)

    assert report.cover == "none"
    assert "#page(margin: 0pt" not in markup
    assert report.warnings[0].startswith("the image OEBPS/cover.svg was left out: not a valid SVG")


def test_without_a_cover_the_cover_page_stays(tmp_path: Path) -> None:
    epub = build_epub(FABLES, tmp_path / "b.epub", with_cover_page(b"not an image"))

    markup, report = to_typst(epub, tmp_path)

    assert report.cover == "none"
    assert "#page(margin: 0pt" not in markup
    assert "the image OEBPS/cover.png was left out" in report.warnings[0]


def test_documents_without_a_body_are_skipped(tmp_path: Path) -> None:
    epub = build_epub(
        "minimal-epub2-ncx",
        tmp_path / "b.epub",
        {"OPS/ch02.xhtml": '<html xmlns="http://www.w3.org/1999/xhtml"><head/></html>'},
    )

    markup, _ = to_typst(epub, tmp_path)

    assert "The First Chapter" in markup
    assert "The Second Chapter" not in markup
    assert "#pagebreak(weak: true)" not in markup
