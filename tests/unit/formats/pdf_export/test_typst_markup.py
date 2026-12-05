"""XHTML → Typst markup (E16-7): one case per mapping, escaping, languages, images."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pypdf
import pytest
import typst
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image

from openbooktranslation.formats.pdf_export.document import PdfOptions, preamble
from openbooktranslation.formats.pdf_export.typst_markup import (
    Converter,
    ImageRef,
    TextArea,
    collapse_whitespace,
    image_call,
    text_args,
    typst_lang,
    typst_string,
)
from openbooktranslation.xmlutil import Element, local_name, parse_document, parse_xml

AREA = TextArea(300, 450)
SMALL = ImageRef("assets/img-0001.png", 16, 16)
LARGE = ImageRef("assets/img-0002.jpg", 800, 600)
IMAGES = {"dot.png": SMALL, "photo.jpg": LARGE, "art.svg": ImageRef("assets/img-0003.svg")}
HTML = (
    '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
    ' xmlns:svg="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
    "<head><title>T</title><style>p {{ color: red }}</style></head><body>{}</body></html>"
)


def body(content: str) -> Element:
    root = parse_xml(HTML.format(content).encode())
    return next(node for node in root.iter() if local_name(node) == "body")


def converter(language: str = "en") -> Converter:
    return Converter(language=language, images=IMAGES.get, area=AREA, name="ch.xhtml")


def convert(content: str, language: str = "en") -> str:
    return converter(language).convert(body(content))


# ---------------------------------------------------------------- typst_string


@pytest.mark.parametrize(
    ("text", "literal"),
    [
        ("plain", '"plain"'),
        ('say "hi"', '"say \\"hi\\""'),
        ("back\\slash", '"back\\\\slash"'),
        ("two\nlines\ttab", '"two lines tab"'),
        ("bell\x07 and nul\x00", '"bell and nul"'),
        ("line\u2028sep", '"line sep"'),
        ("emoji 😀 and ⟦x⟧", '"emoji 😀 and ⟦x⟧"'),
        ("#$*_<@[]=`~-", '"#$*_<@[]=`~-"'),
    ],
)
def test_typst_string(text: str, literal: str) -> None:
    assert typst_string(text) == literal


def test_typst_string_multiline_keeps_line_breaks() -> None:
    assert typst_string("a\r\nb\rc\td", multiline=True) == '"a\\nb\\nc\\td"'


def expected(text: str, *, multiline: bool) -> str:
    if multiline:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for char in text:
        if multiline and char in "\n\t":
            out.append(char)
        elif char in "\n\t\r\x0b\x0c\x85\u2028\u2029":
            out.append(" ")
        elif not (ord(char) < 0x20 or 0x7F <= ord(char) <= 0x9F or 0xD800 <= ord(char) <= 0xDFFF):
            out.append(char)
    return "".join(out)


@settings(max_examples=60, deadline=None)
@given(text=st.text(), multiline=st.booleans())
def test_typst_string_evaluates_to_the_text(text: str, multiline: bool) -> None:
    literal = typst_string(text, multiline=multiline)
    value = typst.Compiler(input=b"").eval(literal, format="json")

    assert json.loads(value) == expected(text, multiline=multiline)


# ---------------------------------------------------------------- languages


@pytest.mark.parametrize(
    ("tag", "result"),
    [
        ("pt-BR", ("pt", "BR")),
        ("pt_br", ("pt", "BR")),
        ("en", ("en", None)),
        ("zh-Hant-TW", ("zh", "TW")),
        ("sr-Latn", ("sr", None)),
        ("es-419", ("es", None)),
        ("fil", ("fil", None)),
        ("AR", ("ar", None)),
        ("", ("en", None)),
        (None, ("en", None)),
        ("x-klingon", ("en", None)),
        ("1234", ("en", None)),
    ],
)
def test_typst_lang(tag: str | None, result: tuple[str, str | None]) -> None:
    assert typst_lang(tag) == result


def test_text_args() -> None:
    assert text_args("pt-BR") == 'lang: "pt", region: "BR"'
    assert text_args("ja") == 'lang: "ja"'


# ---------------------------------------------------------------- mapping

MAPPING = [
    # text and paragraphs
    ("<p>Hello  \n  world </p>", '#"Hello world"'),
    ("<p>one</p><p>two</p>", '#"one"\n\n#"two"'),
    ("<div>loose text<p>para</p>tail</div>", '#"loose text"\n\n#"para"\n\n#"tail"'),
    (
        "<section><article><main><header>h</header><footer>f</footer></main></article></section>",
        '#"h"\n\n#"f"',
    ),
    ("<p>a <!-- note --> b</p>", '#"a "#" b"'),
    ("<p>   </p><p></p>", ""),
    # headings, shifted so each document's top heading is level 1
    ("<h1>Title</h1>", '#heading(level: 1)[#"Title"]'),
    ("<h2>A</h2><h3>B</h3>", '#heading(level: 1)[#"A"]\n\n#heading(level: 2)[#"B"]'),
    ("<h1>A</h1><h6>F</h6>", '#heading(level: 1)[#"A"]\n\n#heading(level: 6)[#"F"]'),
    ("<h2> </h2>", ""),
    # inline styles
    ("<p><em>x</em></p>", '#emph[#"x"]'),
    (
        "<p><i>x</i><cite>c</cite><dfn>d</dfn><var>v</var></p>",
        '#emph[#"x"]#emph[#"c"]#emph[#"d"]#emph[#"v"]',
    ),
    ("<p><strong>x</strong><b>y</b></p>", '#strong[#"x"]#strong[#"y"]'),
    ("<p><u>u</u><ins>i</ins></p>", '#underline[#"u"]#underline[#"i"]'),
    ("<p><s>s</s><del>d</del><strike>k</strike></p>", '#strike[#"s"]#strike[#"d"]#strike[#"k"]'),
    ("<p>x<sup>2</sup>H<sub>2</sub></p>", '#"x"#super[#"2"]#"H"#sub[#"2"]'),
    ("<p><small>fine print</small></p>", '#text(size: 0.85em)[#"fine print"]'),
    ("<p><em><strong>both</strong></em></p>", '#emph[#strong[#"both"]]'),
    ("<p>a<em></em>b</p>", '#"a"#"b"'),
    # spans
    ("<p>a <span>b</span> c</p>", '#"a "#"b"#" c"'),
    ('<p><span lang="fr">oui</span></p>', '#text(lang: "fr")[#"oui"]'),
    ('<p><span xml:lang="pt-PT">sim</span></p>', '#text(lang: "pt", region: "PT")[#"sim"]'),
    ('<p><span lang="en-GB">same</span></p>', '#"same"'),
    ('<p><span style="font-style: italic">it</span></p>', '#emph[#"it"]'),
    ('<p><span style="font-weight:700">bo</span></p>', '#strong[#"bo"]'),
    ('<p><span style="FONT-WEIGHT: bold; font-style:oblique">x</span></p>', '#strong[#emph[#"x"]]'),
    # links
    (
        '<p><a href="https://example.com/a?b=1">site</a></p>',
        '#link("https://example.com/a?b=1")[#"site"]',
    ),
    ('<p><a href="mailto:a@b.org">mail</a></p>', '#link("mailto:a@b.org")[#"mail"]'),
    ('<p><a href="ch2.xhtml#x">next</a></p>', '#"next"'),
    ('<p><a href="javascript:alert(1)">js</a></p>', '#"js"'),
    ('<p><a id="anchor"/>text</p>', '#"text"'),
    # line breaks and ornaments
    ("<p>a<br/>b</p>", '#"a"#linebreak()#"b"'),
    ("<p>a <br/> b</p>", '#"a "#linebreak()#"b"'),
    ("<p><br/></p>", ""),
    ("<hr/>", '#align(center)[#"*\u2003*\u2003*"]'),
    # images
    (
        '<p>a <img src="dot.png" alt="dot"/> b</p>',
        '#"a "#box(image("assets/img-0001.png", height: 1.2em, alt: "dot"))#" b"',
    ),
    ('<p><img src="photo.jpg"/></p>', '#figure(image("assets/img-0002.jpg", width: 300pt))'),
    ('<img src="dot.png"/>', '#figure(image("assets/img-0001.png", width: 12pt))'),
    (
        '<p>before <img src="photo.jpg" alt="A photo"/> after</p>',
        '#"before"\n\n'
        '#figure(image("assets/img-0002.jpg", width: 300pt, alt: "A photo"))\n\n'
        '#"after"',
    ),
    ('<p><img src="art.svg"/></p>', '#figure(image("assets/img-0003.svg", width: 100%))'),
    ('<p><img src="missing.png"/>text</p>', '#"text"'),
    ('<p><img/><img src=" "/></p>', ""),
    (
        '<figure><img src="photo.jpg" alt="p"/>'
        "<figcaption>The <em>photo</em>.</figcaption></figure>",
        '#figure(image("assets/img-0002.jpg", width: 300pt, alt: "p"), '
        'caption: [#"The "#emph[#"photo"]#"."])',
    ),
    ('<figure><img src="dot.png"/></figure>', '#figure(image("assets/img-0001.png", width: 12pt))'),
    (
        "<figure><p>A poem</p><figcaption>Anon</figcaption></figure>",
        '#"A poem"\n\n#"Anon"',
    ),
    # lists
    ("<ul><li>a</li><li>b</li></ul>", '#list([#"a"], [#"b"])'),
    ("<ol><li>a</li></ol>", '#enum([#"a"])'),
    ('<ol start="3"><li>c</li></ol>', '#enum(start: 3, [#"c"])'),
    ('<ol type="i" start="x"><li>i</li></ol>', '#enum(numbering: "i.", [#"i"])'),
    (
        "<ul><li>a<ul><li>a1</li></ul></li><li><p>b</p><p>b2</p></li></ul>",
        '#list([#"a"\n\n#list([#"a1"])], [#"b"\n\n#"b2"])',
    ),
    (
        "<ul><li>a</li><ul><li>stray</li></ul><span>s</span></ul>",
        '#list([#"a"], [#list([#"stray"])], [#"s"])',
    ),
    ("<ul> </ul>", ""),
    # quotes, code
    ("<blockquote><p>q1</p><p>q2</p></blockquote>", '#quote(block: true)[#"q1"\n\n#"q2"]'),
    ("<blockquote> </blockquote>", ""),
    ('<pre>\nline 1\n  line "2"\n</pre>', '#raw("line 1\\n  line \\"2\\"", block: true)'),
    ("<pre>  \n </pre>", ""),
    ("<p>Run <code>make  all</code> now</p>", '#"Run "#raw("make all")#" now"'),
    ("<p><kbd>Ctrl</kbd><code> </code></p>", '#raw("Ctrl")'),
    # description lists
    ("<dl><dt>T</dt><dd>D</dd></dl>", '#terms(terms.item([#"T"], [#"D"]))'),
    (
        "<dl><dt>A</dt><dt>B</dt><dd>D1</dd><dd>D2</dd><div><dt>C</dt><dd>E</dd></div></dl>",
        '#terms(terms.item([#"A"#linebreak()#"B"], [#"D1"\n\n#"D2"]), terms.item([#"C"], [#"E"]))',
    ),
    ("<dl><dd>orphan</dd></dl>", '#terms(terms.item([], [#"orphan"]))'),
    ("<dl></dl>", ""),
    # notes, page breaks, dropped elements
    ('<aside epub:type="footnote"><p>1. A note.</p></aside>', '#text(size: 0.85em)[#"1. A note."]'),
    ('<aside epub:type="footnote"> </aside>', ""),
    ("<aside><p>sidebar</p></aside>", '#"sidebar"'),
    ('<p>a<span epub:type="pagebreak" title="5">5</span>b</p>', '#"a"#"b"'),
    ('<div role="doc-pagebreak">7</div><p>x</p>', '#"x"'),
    ("<p>a<script>alert(1)</script><style>p{}</style>b</p>", '#"a"#"b"'),
    ("<p><ruby>漢<rp>(</rp><rt>kan</rt><rp>)</rp></ruby></p>", '#"漢"'),
    # unknown elements are transparent
    ("<p><abbr>NASA</abbr> <mark>m</mark></p>", '#"NASA"#" "#"m"'),
    ("<blink><p>inside</p></blink>", '#"inside"'),
]


@pytest.mark.parametrize(("content", "markup"), MAPPING)
def test_mapping(content: str, markup: str) -> None:
    assert convert(content) == markup


def test_tables() -> None:
    markup = convert(
        "<table><caption>Prices</caption>"
        "<thead><tr><th>Name</th><th>Price</th><th>Note</th></tr></thead>"
        "<tfoot><tr><td colspan='3'>Total</td></tr></tfoot>"
        "<tbody><tr><td rowspan='2'>A</td><td>1</td></tr><tr><td>2</td><td>x</td></tr>"
        "<tr><td>B</td></tr></tbody></table>"
    )

    assert markup == (
        '#"Prices"\n\n#table(columns: 3, '
        '[#strong[#"Name"]], [#strong[#"Price"]], [#strong[#"Note"]], '
        'table.cell(rowspan: 2)[#"A"], [#"1"], [], '
        '[#"2"], [#"x"], '
        '[#"B"], [], [], '
        'table.cell(colspan: 3)[#"Total"])'
    )


def test_table_spans_are_clamped() -> None:
    markup = convert(
        "<table><tr><td colspan='999' rowspan='0'>all</td></tr><tr></tr>"
        "<tr><td rowspan='x'>y</td><th></th></tr></table>"
    )

    assert markup == (
        '#table(columns: 64, table.cell(colspan: 64, rowspan: 3)[#"all"], [#"y"], [])'
    )


def test_empty_table_keeps_its_caption() -> None:
    assert convert("<table><caption>Only</caption></table>") == '#"Only"'


def test_table_ignores_what_is_not_a_cell() -> None:
    markup = convert("<table><colgroup/><tr><td>a</td><foo>x</foo></tr></table>")

    assert markup == '#table(columns: 1, [#"a"])'


def test_svg_and_math_are_left_out_with_one_warning_each() -> None:
    conv = converter()
    markup = conv.convert(
        body(
            "<p>a<svg:svg><svg:circle r='1'/></svg:svg>b</p><svg:svg><svg:image/></svg:svg>"
            "<p><math xmlns='http://www.w3.org/1998/Math/MathML'><mi>x</mi></math>c</p>"
            "<p><math xmlns='http://www.w3.org/1998/Math/MathML'/></p>"
        )
    )

    assert markup == '#"a"#"b"\n\n#"c"'
    assert conv.warnings == [
        "ch.xhtml: SVG drawings in the text are not supported and were left out",
        "ch.xhtml: MathML formulas are not supported and were left out",
    ]


def test_an_svg_wrapper_shows_its_bitmap() -> None:
    markup = convert(
        '<div><svg:svg viewBox="0 0 800 600"><svg:image xlink:href="photo.jpg"/></svg:svg></div>'
    )

    assert markup == '#figure(image("assets/img-0002.jpg", width: 300pt))'


def test_headings_are_counted() -> None:
    conv = converter()
    conv.convert(body("<h1>A</h1><p>x</p><h2>B</h2><h3> </h3>"))

    assert conv.headings == 2


def test_text_in_the_document_language_is_not_wrapped() -> None:
    assert convert('<p><span lang="pt-BR">sim</span></p>', language="pt-BR") == '#"sim"'
    assert convert('<p><span lang="pt">sim</span></p>', language="pt-BR") == '#"sim"'
    assert convert('<p><span lang="pt-PT">sim</span></p>', language="pt-BR") == (
        '#text(lang: "pt", region: "PT")[#"sim"]'
    )


def test_the_input_is_not_changed() -> None:
    node = body("<p>  a  </p>")

    converter().convert(node)

    assert node[0].text == "  a  "


def test_documents_read_with_the_html_parser() -> None:
    data = (
        b"<html><body><p>a&nbsp;b <span xml:lang='fr'>oui</span>"
        b"<span epub:type='pagebreak'>3</span></p></body></html>"
    )
    root = parse_document(data).root
    html_body = next(node for node in root.iter() if local_name(node) == "body")

    assert converter().convert(html_body) == '#"a\u00a0b "#text(lang: "fr")[#"oui"]'


def test_collapse_whitespace_keeps_pre() -> None:
    node = body("<p> a <b> b </b> c </p><pre> x\n  y </pre><p>z <img src='dot.png'/> w</p>")
    collapse_whitespace(node)

    paragraph, pre, last = node
    assert (paragraph.text, paragraph[0].text, paragraph[0].tail) == ("a ", "b ", "c ")
    assert pre.text == " x\n  y "
    assert (last.text, last[0].tail) == ("z ", " w")


@pytest.mark.parametrize(
    ("image", "call"),
    [
        (ImageRef("a.png", 100, 50), 'image("a.png", width: 75pt)'),
        (ImageRef("a.png", 1000, 50), 'image("a.png", width: 300pt)'),
        (ImageRef("a.png", 100, 2000), 'image("a.png", width: 19.12pt)'),
        (ImageRef("a.svg"), 'image("a.svg", width: 100%)'),
    ],
)
def test_image_call_fits_the_text_area(image: ImageRef, call: str) -> None:
    assert image_call(image, AREA) == call


# ---------------------------------------------------------------- compiled with Typst

INJECTIONS = [
    '"); #panic("x") //',
    '#panic("boom")',
    "$x^2$ and *bold* and _under_",
    "<label> @ref [link] ]] [[",
    "= Not a heading",
    "- not a list -- en dash --- em",
    "+ not an enum",
    "back\\slash \\u{41} \\n",
    "/* not a comment */ // nor this",
    "`raw` ~ tilde",
    "quote \" and 'single'",
    "Ελληνικά и кириллица",  # covered by the embedded fonts (emoji, CJK… need system fonts)
]


def compile_text(markup: str, tmp_path: Path, *, language: str = "en") -> list[str]:
    source = preamble(language=language, title="T", authors=[], options=PdfOptions()) + "\n\n"
    (tmp_path / "main.typ").write_text(source + markup, encoding="utf-8")
    pdf = typst.Compiler(root=str(tmp_path), ignore_system_fonts=True).compile(
        input=str(tmp_path / "main.typ"), format="pdf"
    )
    assert isinstance(pdf, bytes)
    return [page.extract_text() for page in pypdf.PdfReader(io.BytesIO(pdf)).pages]


def test_book_text_is_never_markup(tmp_path: Path) -> None:
    paragraphs = "".join(
        f"<p>{text.replace('&', '&amp;').replace('<', '&lt;')}</p>" for text in INJECTIONS
    )
    markup = convert(paragraphs)

    text = "\n".join(compile_text(markup, tmp_path))

    lines = [" ".join(line.split()) for line in text.splitlines()]
    for case in INJECTIONS:
        assert " ".join(case.split()) in lines


def test_every_mapping_compiles(tmp_path: Path) -> None:
    for name in ("img-0001.png", "img-0002.jpg"):
        image = ImageRef(f"assets/{name}")
        target = tmp_path / image.path
        target.parent.mkdir(exist_ok=True)
        Image.new("RGB", (8, 8), (10, 20, 30)).save(target)
    (tmp_path / "assets" / "img-0003.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'
    )
    markup = "\n\n".join(markup for _, markup in MAPPING if markup)

    pages = compile_text(markup, tmp_path)

    assert "Hello world" in pages[0]


def test_inline_markup_survives_in_the_pdf(tmp_path: Path) -> None:
    markup = convert(
        "<h1>Chapter <em>One</em></h1><p>He said <em>never</em> to <strong>anyone</strong>."
        '<sup>1</sup></p><p><span lang="fr">Oui</span>, <a href="https://x.org">link</a>.</p>'
    )

    text = re.sub(r"\s+", " ", " ".join(compile_text(markup, tmp_path)))

    assert "Chapter One" in text
    assert "He said never to anyone." in text
    assert "Oui, link." in text


def test_arabic_compiles(tmp_path: Path) -> None:
    markup = convert("<h1>الفصل الأول</h1><p>كان يا ما كان، في قديم الزمان.</p>", language="ar")

    pages = compile_text(markup, tmp_path, language="ar")

    assert pages
