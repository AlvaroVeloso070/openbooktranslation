"""Placeholder codec: encode / decode / validate (unit and property-based tests)."""

from __future__ import annotations

import re
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from lxml import etree

from openbooktranslation.model import InlineSpan
from openbooktranslation.placeholders import (
    Fragment,
    PlaceholderError,
    Token,
    collapse_nested,
    decode,
    decode_into,
    encode,
    encode_element,
    escape,
    expand_nested,
    invisible_voids,
    lift_voids,
    parse,
    placeholder,
    restore_missing_voids,
    restore_voids,
    strip_placeholders,
    tokenize,
    validate,
)
from openbooktranslation.xmlutil import XHTML_NS, Element, local_name

EPUB = "http://www.idpf.org/2007/ops"
NBSP = chr(0xA0)
CONTAINER = f'<p xmlns="{XHTML_NS}" xmlns:epub="{EPUB}">'


def para(inner: str) -> Element:
    return etree.fromstring(f"{CONTAINER}{inner}</p>")


def is_code(node: Element) -> bool:
    return local_name(node) == "code"


def roundtrip(element: Element) -> Element:
    """Encode the element's content, decode it into an empty clone and return the clone."""
    encoded = encode_element(element, opaque=is_code)
    clone = etree.fromstring(f"{CONTAINER}</p>")
    decode_into(clone, encoded.source, encoded.spans)
    return clone


def xml(element: Element) -> str:
    return etree.tostring(element, encoding="unicode")


# ---------------------------------------------------------------- unit: encode


def test_nested_inline_elements() -> None:
    element = para(
        'He said <em>never <strong>ever</strong></em> to <a href="n1.xhtml#f1"><sup>1</sup></a>.'
    )

    encoded = encode_element(element)

    assert encoded.source == "He said ⟦1⟧never ⟦2⟧ever⟦/2⟧⟦/1⟧ to ⟦3⟧⟦4⟧1⟦/4⟧⟦/3⟧."
    assert [(span.n, local_name_of(span.tag), span.void) for span in encoded.spans] == [
        (1, "em", False),
        (2, "strong", False),
        (3, "a", False),
        (4, "sup", False),
    ]
    assert encoded.spans[2].attrs == {"href": "n1.xhtml#f1"}
    assert xml(roundtrip(element)) == xml(element)


def local_name_of(tag: str) -> str:
    return etree.QName(tag).localname


def test_void_elements() -> None:
    element = para('one<br/>two <img src="a.png" alt="A"/> three')

    encoded = encode_element(element)

    assert encoded.source == "one⟦1/⟧two ⟦2/⟧ three"
    assert all(span.void for span in encoded.spans)
    assert encoded.spans[1].attrs == {"src": "a.png", "alt": "A"}
    assert xml(roundtrip(element)) == xml(element)


def test_empty_element_with_attributes_is_void() -> None:
    element = para('<a id="page7"></a>Text <span class="x"></span>')

    encoded = encode_element(element)

    assert encoded.source == "⟦1/⟧Text ⟦2/⟧"
    assert xml(roundtrip(element)) == xml(element)


def test_attributes_and_namespaces_preserved() -> None:
    element = para(
        'See <a epub:type="noteref" href="#n1" class="fn">note</a> and '
        '<m:term xmlns:m="urn:example:m" m:ref="t1">term</m:term>.'
    )

    encoded = encode_element(element)

    note, term = encoded.spans
    assert note.attrs == {f"{{{EPUB}}}type": "noteref", "href": "#n1", "class": "fn"}
    assert note.nsmap == {}  # inherited from the container, not declared on the element
    assert term.tag == "{urn:example:m}term"
    assert term.nsmap == {"m": "urn:example:m"}
    rebuilt = roundtrip(element)
    assert xml(rebuilt) == xml(element)
    assert rebuilt[1].prefix == "m"


def test_literal_brackets_are_escaped() -> None:
    element = para("a ⟦b⟧ <em>c ⟧</em>")

    encoded = encode_element(element)

    assert encoded.source == "a ⟦⟦b⟧⟧ ⟦1⟧c ⟧⟧⟦/1⟧"
    assert validate(encoded.source, encoded.spans) == []
    assert strip_placeholders(encoded.source) == "a ⟦b⟧ c ⟧"
    assert xml(roundtrip(element)) == xml(element)


def test_whitespace_is_normalized_but_nbsp_kept() -> None:
    element = para(f"\n   Hello,\n\t <em>dear{NBSP} friend</em>  \n")

    encoded = encode_element(element)

    assert encoded.source == f"Hello, ⟦1⟧dear{NBSP} friend⟦/1⟧"


def test_opaque_elements_comments_and_pis() -> None:
    element = para('Call <code class="c">f(<b>x</b>)</code> now<!-- note --> <?pi data?>end')

    encoded = encode_element(element, opaque=is_code)

    assert encoded.source == "Call ⟦1/⟧ now⟦2/⟧ ⟦3/⟧end"
    code, comment, pi = encoded.spans
    assert code.void
    assert code.raw is not None
    assert "f(<b>x</b>)" in code.raw
    assert (comment.tag, comment.raw) == ("#comment", " note ")
    assert (pi.tag, pi.attrs, pi.raw) == ("#pi", {"target": "pi"}, "data")
    assert xml(roundtrip(element)) == xml(element)


def test_encode_run_with_lead_and_nodes() -> None:
    element = para("lead <em>x</em> tail<span>y</span>")

    encoded = encode("  lead ", list(element), opaque=None)

    assert encoded.source == "lead ⟦1⟧x⟦/1⟧ tail⟦2⟧y⟦/2⟧"


def test_encode_rejects_unknown_nodes() -> None:
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    doc = etree.fromstring(
        b'<!DOCTYPE p PUBLIC "-//W3C//DTD XHTML 1.1//EN" "x.dtd"><p>a&nbsp;b</p>', parser
    )

    with pytest.raises(TypeError):
        encode(doc.text, list(doc))


# ---------------------------------------------------------------- unit: decode


def test_decode_moves_placeholders_like_a_translation() -> None:
    element = para("He said <em>never</em> to <strong>me</strong>.")
    encoded = encode_element(element)

    fragment = decode("A ⟦2⟧mim⟦/2⟧ ele disse ⟦1⟧nunca⟦/1⟧.", encoded.spans, nsmap=element.nsmap)

    assert fragment.text == "A "
    assert [local_name(child) for child in fragment.children] == ["strong", "em"]
    assert [child.text for child in fragment.children] == ["mim", "nunca"]
    assert [child.tail for child in fragment.children] == [" ele disse ", "."]


def test_decode_without_placeholders() -> None:
    assert decode("plain ⟦⟦x⟧⟧", []) == Fragment("plain ⟦x⟧", [])


def test_decode_rejects_invalid_text() -> None:
    spans = [InlineSpan(n=1, tag="em")]

    with pytest.raises(PlaceholderError) as info:
        decode("no placeholders", spans)

    assert [problem.kind for problem in info.value.problems] == ["missing", "missing"]
    assert "missing placeholder ⟦1⟧" in str(info.value)


def test_decode_into_replaces_content() -> None:
    element = para("old <em>content</em>")
    spans = [InlineSpan(n=1, tag=f"{{{XHTML_NS}}}strong")]

    decode_into(element, "new ⟦1⟧stuff⟦/1⟧!", spans)

    assert xml(element) == f"{CONTAINER}new <strong>stuff</strong>!</p>"


# ---------------------------------------------------------------- unit: validate / tokenize

SPANS = [
    InlineSpan(n=1, tag="em"),
    InlineSpan(n=2, tag="br", void=True),
    InlineSpan(n=3, tag="a"),
]


def kinds(text: str) -> list[tuple[str, int | None]]:
    return [(problem.kind, problem.n) for problem in validate(text, SPANS)]


def test_validate_accepts_valid_and_reordered_text() -> None:
    assert kinds("⟦1⟧a⟦/1⟧ ⟦2/⟧ ⟦3⟧b⟦/3⟧") == []
    assert kinds("⟦3⟧b ⟦1⟧a⟦/1⟧⟦/3⟧⟦2/⟧") == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("⟦1⟧a ⟦2/⟧ ⟦3⟧b⟦/3⟧", [("missing", 1)]),
        ("⟦1⟧a⟦/1⟧ ⟦2/⟧⟦2/⟧ ⟦3⟧b⟦/3⟧", [("duplicated", 2)]),
        ("⟦1⟧a⟦/1⟧ ⟦2/⟧ ⟦3⟧b⟦/3⟧ ⟦4/⟧", [("unknown", 4)]),
        ("⟦1/⟧ ⟦2/⟧ ⟦3⟧b⟦/3⟧", [("unknown", 1), ("missing", 1), ("missing", 1)]),
        ("⟦1⟧a⟦3⟧⟦/1⟧ ⟦2/⟧ b⟦/3⟧", [("bad_nesting", 1)]),
        ("⟦/1⟧a⟦1⟧ ⟦2/⟧ ⟦3⟧b⟦/3⟧", [("bad_nesting", 1)]),
        ("⟦1⟧a⟦/1⟧ ⟦2/⟧ ⟦3⟧b⟦/3⟧ ⟦ x ⟧", [("stray_bracket", None), ("stray_bracket", None)]),
    ],
)
def test_validate_problems(text: str, expected: list[tuple[str, int | None]]) -> None:
    assert kinds(text) == expected


def test_tokenize_escapes_and_tokens() -> None:
    tokens, problems = tokenize("⟦⟦⟦1⟧x⟦/1⟧⟧⟧⟦2/⟧")

    assert problems == []
    assert tokens == [
        Token("text", text="⟦"),
        Token("open", 1),
        Token("text", text="x"),
        Token("close", 1),
        Token("text", text="⟧"),
        Token("void", 2),
    ]


def test_parse_returns_tokens_or_raises() -> None:
    assert parse("⟦2/⟧", [InlineSpan(n=2, tag="br", void=True)]) == [Token("void", 2)]
    with pytest.raises(PlaceholderError):
        parse("⟦2/⟧", [])


def test_placeholder_rejects_text_kind() -> None:
    assert placeholder("void", 3) == "⟦3/⟧"
    with pytest.raises(ValueError, match="not a placeholder kind"):
        placeholder("text", 1)


def test_escape() -> None:
    assert escape("⟦a⟧") == "⟦⟦a⟧⟧"


# ---------------------------------------------------------------- property: decode(encode(x))

TEXT = st.text(alphabet=st.sampled_from(list(f"ab ⟦⟧{NBSP}é中\n\t")), max_size=5)
PAIRED = ["em", "strong", "sup", "span", "a", "foreign"]
VOID = ["br", "img"]

Spec = dict[str, Any]
WS = re.compile(r"[ \t\r\n]+")


def spec_strategy() -> st.SearchStrategy[list[Spec]]:
    leaf = st.one_of(
        st.builds(
            lambda tag, tail: {"kind": "void", "tag": tag, "tail": tail},
            st.sampled_from(VOID),
            TEXT,
        ),
        st.builds(lambda text, tail: {"kind": "code", "text": text, "tail": tail}, TEXT, TEXT),
        st.builds(lambda text, tail: {"kind": "comment", "text": text, "tail": tail}, TEXT, TEXT),
    )

    def extend(children: st.SearchStrategy[list[Spec]]) -> st.SearchStrategy[list[Spec]]:
        paired = st.builds(
            lambda tag, text, kids, tail: {
                "kind": "paired",
                "tag": tag,
                "text": text,
                "children": kids,
                "tail": tail,
            },
            st.sampled_from(PAIRED),
            TEXT,
            children,
            TEXT,
        )
        return st.lists(st.one_of(leaf, paired), max_size=3)

    return st.recursive(st.lists(leaf, max_size=2), extend, max_leaves=10)


def build(parent: Element, specs: list[Spec]) -> None:
    for spec in specs:
        kind = spec["kind"]
        if kind == "comment":
            node: Element = etree.Comment(spec["text"].replace("-", "") or "c")
            parent.append(node)
        elif kind == "code":
            node = etree.SubElement(parent, f"{{{XHTML_NS}}}code")
            node.text = spec["text"] or None  # parsed XML never has ""
        elif kind == "void":
            attrs = {"src": "i.png", "alt": "x"} if spec["tag"] == "img" else {}
            node = etree.SubElement(parent, f"{{{XHTML_NS}}}{spec['tag']}", attrib=attrs)
        elif spec["tag"] == "foreign":
            node = etree.SubElement(
                parent,
                "{urn:example:m}term",
                attrib={"{urn:example:m}ref": "t"},
                nsmap={"m": "urn:example:m"},
            )
            node.text = spec["text"]
            build(node, spec["children"])
        else:
            attrs = {f"{{{EPUB}}}type": "noteref", "href": "#n"} if spec["tag"] == "a" else {}
            node = etree.SubElement(parent, f"{{{XHTML_NS}}}{spec['tag']}", attrib=attrs)
            node.text = spec["text"]
            build(node, spec["children"])
        node.tail = spec["tail"]


def flatten(element: Element) -> list[tuple[Any, ...]]:
    """Structural view of an element's inline content; opaque nodes are compared verbatim."""
    out: list[tuple[Any, ...]] = [("text", element.text or "")]

    def visit(node: Element) -> None:
        if not isinstance(node.tag, str) or local_name(node) == "code":
            out.append(("opaque", str(node.tag), node.text or ""))
        else:
            out.append(("start", node.tag, dict(node.attrib), dict(node.nsmap)))
            out.append(("text", node.text or ""))
            for child in node:
                visit(child)
            out.append(("end", node.tag))
        out.append(("text", node.tail or ""))

    for child in element:
        visit(child)
    return out


def normalized(items: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    """Apply the codec's whitespace normalization to a flattened structure."""
    result = [("text", WS.sub(" ", item[1])) if item[0] == "text" else item for item in items]
    if result and result[0][0] == "text":
        result[0] = ("text", result[0][1].lstrip(" "))
    if result and result[-1][0] == "text":
        result[-1] = ("text", result[-1][1].rstrip(" "))
    return [item for item in result if item != ("text", "")]


@given(lead=TEXT, specs=spec_strategy())
def test_property_decode_encode_roundtrip(lead: str, specs: list[Spec]) -> None:
    element = etree.fromstring(f"{CONTAINER}</p>")
    element.text = lead
    build(element, specs)

    encoded = encode_element(element, opaque=is_code)
    assert validate(encoded.source, encoded.spans) == []
    rebuilt = roundtrip(element)

    assert normalized(flatten(rebuilt)) == normalized(flatten(element))
    again = encode_element(rebuilt, opaque=is_code)
    assert again.source == encoded.source
    assert again.spans == encoded.spans


# ---------------------------------------------------------------- property: validate

Forest = list[tuple[bool, Any]]


def forest_strategy() -> st.SearchStrategy[Forest]:
    return st.recursive(
        st.just([]),
        lambda kids: st.lists(st.tuples(st.booleans(), kids), max_size=3),
        max_leaves=8,
    )


def number(forest: Forest, spans: list[InlineSpan]) -> list[tuple[int, bool, Any]]:
    numbered: list[tuple[int, bool, Any]] = []
    for void, children in forest:
        n = len(spans) + 1
        spans.append(InlineSpan(n=n, tag="x", void=void))
        numbered.append((n, void, [] if void else number(children, spans)))
    return numbered


def render(nodes: list[tuple[int, bool, Any]], draw: Any) -> str:
    order = draw(st.permutations(nodes)) if nodes else []
    parts: list[str] = [escape(draw(TEXT))]
    for n, void, children in order:
        if void:
            parts.append(placeholder("void", n))
        else:
            parts += [placeholder("open", n), render(children, draw), placeholder("close", n)]
        parts.append(escape(draw(TEXT)))
    return "".join(parts)


@given(forest=forest_strategy(), data=st.data())
def test_property_validate_accepts_nesting_preserving_permutations(
    forest: Forest, data: st.DataObject
) -> None:
    spans: list[InlineSpan] = []
    nodes = number(forest, spans)

    text = render(nodes, data.draw)

    assert validate(text, spans) == []


@given(forest=forest_strategy().filter(bool), data=st.data())
def test_property_validate_rejects_drops_and_duplicates(
    forest: Forest, data: st.DataObject
) -> None:
    spans: list[InlineSpan] = []
    text = render(number(forest, spans), data.draw)
    tokens, _ = tokenize(text)
    positions = [i for i, token in enumerate(tokens) if token.kind != "text"]
    index = data.draw(st.sampled_from(positions))

    def rebuild(selected: list[Token]) -> str:
        return "".join(
            escape(token.text) if token.kind == "text" else placeholder(token.kind, token.n)
            for token in selected
        )

    dropped = rebuild(tokens[:index] + tokens[index + 1 :])
    duplicated = rebuild(tokens[: index + 1] + tokens[index:])

    assert "missing" in {problem.kind for problem in validate(dropped, spans)}
    assert "duplicated" in {problem.kind for problem in validate(duplicated, spans)}


# ---------------------------------------------------------------- collapse / expand nested


@pytest.mark.parametrize(
    ("text", "collapsed", "mapping"),
    [
        ("It ⟦1⟧⟦2⟧was⟦/2⟧⟦/1⟧ rough", "It ⟦1⟧was⟦/1⟧ rough", {1: [2]}),
        ("⟦1⟧⟦2⟧⟦3⟧x⟦/3⟧⟦/2⟧⟦/1⟧", "⟦1⟧x⟦/1⟧", {1: [2, 3]}),
        ("⟦1⟧⟦2⟧a⟦/2⟧⟦/1⟧ and ⟦3⟧⟦4⟧b⟦/4⟧⟦/3⟧", "⟦1⟧a⟦/1⟧ and ⟦3⟧b⟦/3⟧", {1: [2], 3: [4]}),
        # Only the part that wraps the same content folds.
        ("⟦1⟧x ⟦2⟧⟦3⟧y⟦/3⟧⟦/2⟧⟦/1⟧", "⟦1⟧x ⟦2⟧y⟦/2⟧⟦/1⟧", {2: [3]}),
        ("⟦1⟧⟦⟦⟦2⟧y⟦/2⟧⟧⟧⟦/1⟧", "⟦1⟧⟦⟦⟦2⟧y⟦/2⟧⟧⟧⟦/1⟧", {}),  # escaped brackets in between
    ],
)
def test_collapse_nested_folds_pairs_around_the_same_content(
    text: str, collapsed: str, mapping: dict[int, list[int]]
) -> None:
    assert collapse_nested(text) == (collapsed, mapping)
    assert expand_nested(collapsed, mapping) == text


@pytest.mark.parametrize(
    "text",
    [
        "plain ⟦⟦text⟧⟧",
        "⟦1⟧a ⟦2⟧b⟦/2⟧⟦/1⟧",  # text between the opens
        "⟦1⟧⟦2⟧b⟦/2⟧ a⟦/1⟧",  # text between the closes
        "⟦1⟧⟦2⟧a⟦/2⟧⟦3⟧b⟦/3⟧⟦/1⟧",  # two children
        "⟦1⟧⟦2/⟧⟦/1⟧",  # a void inside
        "⟦1⟧⟦2⟧a⟦/1⟧⟦/2⟧",  # bad nesting
        "⟦1⟧⟦2⟧a⟦/2⟧",  # unclosed
        "⟦/1⟧ a",  # close without open
        "⟦1⟧⟦2⟧a⟦/2⟧⟦/1⟧ ⟦",  # stray bracket
    ],
)
def test_collapse_nested_leaves_other_texts_alone(text: str) -> None:
    assert collapse_nested(text) == (text, {})


def test_expand_nested_unfolds_a_moved_translation() -> None:
    _, mapping = collapse_nested("It ⟦1⟧⟦2⟧was⟦/2⟧⟦/1⟧ rough, ⟦3/⟧")
    assert expand_nested("⟦3/⟧ Foi ⟦1⟧mesmo⟦/1⟧ rude", mapping) == (
        "⟦3/⟧ Foi ⟦1⟧⟦2⟧mesmo⟦/2⟧⟦/1⟧ rude"
    )


def test_expand_nested_leaves_unparsable_or_unmapped_text_alone() -> None:
    assert expand_nested("⟦1⟧x⟦/1⟧ ⟦", {1: [2]}) == "⟦1⟧x⟦/1⟧ ⟦"
    assert expand_nested("⟦1⟧x⟦/1⟧", {}) == "⟦1⟧x⟦/1⟧"
    assert expand_nested("⟦5⟧x⟦/5⟧ ⟦⟦", {1: [2]}) == "⟦5⟧x⟦/5⟧ ⟦⟦"


@given(forest=forest_strategy(), data=st.data())
def test_property_collapse_then_expand_is_the_identity(forest: Forest, data: st.DataObject) -> None:
    spans: list[InlineSpan] = []
    text = render(number(forest, spans), data.draw)

    collapsed, mapping = collapse_nested(text)

    assert expand_nested(collapsed, mapping) == text
    folded = {n for inner in mapping.values() for n in inner}
    assert validate(collapsed, [span for span in spans if span.n not in folded]) == []


# ---------------------------------------------------------------- invisible void placeholders

PAGE = InlineSpan(n=1, tag=f"{{{XHTML_NS}}}a", attrs={"id": "Page_13"}, void=True)
EM = InlineSpan(n=2, tag=f"{{{XHTML_NS}}}em")
BREAK = InlineSpan(n=3, tag=f"{{{XHTML_NS}}}br", void=True)
TARGET = InlineSpan(n=4, tag=f"{{{XHTML_NS}}}span", attrs={"id": "n4"}, void=True)
NOTE = InlineSpan(n=5, tag="#comment", void=True, raw="<!-- x -->")
CODE = InlineSpan(n=6, tag=f"{{{XHTML_NS}}}span", void=True, raw="<span>x</span>")


def test_invisible_voids_are_empty_anchors_spans_and_comments() -> None:
    assert invisible_voids([PAGE, EM, BREAK, TARGET, NOTE, CODE]) == {1, 4, 5}


@pytest.mark.parametrize(
    ("text", "numbers", "lifted", "positions"),
    [
        ("Er fiel ⟦1/⟧ aus dem Bett.", {1}, "Er fiel aus dem Bett.", [(1, 8 / 22)]),
        ("⟦1/⟧Er fiel.", {1}, "Er fiel.", [(1, 0.0)]),
        ("Er fiel.⟦1/⟧", {1}, "Er fiel.", [(1, 1.0)]),
        ("A ⟦2⟧b⟦/2⟧⟦1/⟧ c⟦4/⟧", {1, 4}, "A ⟦2⟧b⟦/2⟧ c", [(1, 3 / 5), (4, 1.0)]),
        ("Line⟦3/⟧break", {1}, "Line⟦3/⟧break", []),  # nothing to lift
        ("⟦1/⟧ ", {1}, "⟦1/⟧ ", []),  # nothing would be left to translate
        ("a ⟦1/⟧ ⟦", {1}, "a ⟦1/⟧ ⟦", []),  # stray bracket
        ("Er fiel ⟦1/⟧ aus.", set(), "Er fiel ⟦1/⟧ aus.", []),
    ],
)
def test_lift_voids(text: str, numbers: set[int], lifted: str, positions: list[Any]) -> None:
    assert lift_voids(text, numbers) == (lifted, positions)


@pytest.mark.parametrize(
    ("text", "lifted", "expected"),
    [
        # At the start of the nearest word, never before punctuation.
        ("He fell out of bed.", [(1, 8 / 22)], "He fell ⟦1/⟧out of bed."),
        ("He fell, then rose.", [(1, 0.4)], "He fell, ⟦1/⟧then rose."),
        ("He fell.", [(1, 0.0)], "⟦1/⟧He fell."),
        ("He fell.", [(1, 1.0)], "He fell.⟦1/⟧"),
        # Outside a pair that opens or closes at that point.
        ("A ⟦2⟧b⟦/2⟧ c", [(1, 0.4)], "A ⟦1/⟧⟦2⟧b⟦/2⟧ c"),
        ("⟦2⟧He fell.⟦/2⟧", [(1, 1.0)], "⟦2⟧He fell.⟦/2⟧⟦1/⟧"),
        ("⟦2⟧He fell.⟦/2⟧", [(1, 0.0)], "⟦1/⟧⟦2⟧He fell.⟦/2⟧"),
        # Several, in order.
        ("One two three", [(1, 0.3), (4, 0.3)], "One ⟦1/⟧⟦4/⟧two three"),
        ("x ⟦", [(1, 0.5)], "x ⟦"),  # stray bracket: unchanged
        ("Text.", [], "Text."),
    ],
)
def test_restore_voids(text: str, lifted: list[Any], expected: str) -> None:
    assert restore_voids(text, lifted) == expected


def test_restore_missing_voids_puts_back_only_the_invisible_ones_missing() -> None:
    source = "Er ⟦1/⟧fiel ⟦2⟧tief⟦/2⟧.⟦3/⟧"
    spans = [PAGE, EM, BREAK]

    assert restore_missing_voids("He fell ⟦2⟧deep⟦/2⟧.⟦3/⟧", source, spans) == (
        "He ⟦1/⟧fell ⟦2⟧deep⟦/2⟧.⟦3/⟧"
    )
    assert restore_missing_voids("He ⟦1/⟧fell ⟦2⟧deep⟦/2⟧.", source, spans) == (
        "He ⟦1/⟧fell ⟦2⟧deep⟦/2⟧."  # the line break is not invisible: validation decides
    )
    assert restore_missing_voids("x ⟦", source, spans) == "x ⟦"


@given(forest=forest_strategy(), data=st.data())
def test_property_lifted_voids_restore_to_a_valid_text(forest: Forest, data: st.DataObject) -> None:
    spans: list[InlineSpan] = []
    text = render(number(forest, spans), data.draw)
    voids = {span.n for span in spans if span.void}

    lifted, moved = lift_voids(text, voids)

    assert validate(lifted, [s for s in spans if s.n not in {n for n, _ in moved}]) == []
    assert validate(restore_voids(lifted, moved), spans) == []
    assert all(0.0 <= where <= 1.0 for _, where in moved)
