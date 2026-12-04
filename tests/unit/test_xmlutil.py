"""lxml helpers: prolog preservation, tolerant parsing, whitespace."""

from __future__ import annotations

import logging

import pytest
from lxml import etree

from openbooktranslation.xmlutil import (
    close_empty_xhtml_elements,
    leading_ws,
    local_name,
    normalize_ws,
    parse_document,
    serialize_document,
    split_prolog,
    trailing_ws,
)

NBSP = chr(0xA0)
XHTML = b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>x</p></body></html>'


def test_split_prolog_keeps_declaration_doctype_comments_and_bom() -> None:
    prolog = (
        b'\xef\xbb\xbf<?xml version="1.0" encoding="utf-8"?>\n'
        b"<!-- generated -->\n"
        b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "x.dtd" [ <!ENTITY a "b"> ]>\n'
        b"<?xml-stylesheet href='a.css'?>\n"
    )
    epilog = b"\n<!-- trailing -->\n"

    assert split_prolog(prolog + XHTML + epilog) == (prolog, epilog)


def test_split_prolog_edge_cases() -> None:
    assert split_prolog(b"") == (b"", b"")
    assert split_prolog(b"<root/>\n") == (b"", b"\n")
    assert split_prolog(b"<?xml unterminated") == (b"", b"")
    assert split_prolog(b"<!-- open") == (b"", b"")
    assert split_prolog(b"<!DOCTYPE x [ <!ENTITY a 'b'>") == (b"", b"")
    assert split_prolog(b"<!DOCTYPE x") == (b"", b"")
    assert split_prolog(b"just text") == (b"", b"")


def test_parse_document_resolves_html_entities_with_xhtml_doctype() -> None:
    data = (
        b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "x.dtd">'
        b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>a&nbsp;b&hellip;'
        b"<em>c</em>&mdash;d</p></body></html>"
    )

    parsed = parse_document(data)

    assert not parsed.is_html
    paragraph = parsed.root[0][0]
    assert paragraph.text == f"a{NBSP}b…"
    assert paragraph[0].tail == "—d"


def test_parse_document_falls_back_to_html(caplog: pytest.LogCaptureFixture) -> None:
    data = (
        b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01//EN">\n<html><body><p>a<br>b</body></html>\n'
    )

    with caplog.at_level(logging.WARNING):
        parsed = parse_document(data, name="chapter.html")

    assert parsed.is_html
    assert "chapter.html is not well-formed XML" in caplog.text
    assert parsed.prolog == b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01//EN">\n'
    assert serialize_document(parsed) == (
        b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01//EN">\n'
        b"<html><body><p>a<br>b</p></body></html>\n"
    )


def test_unknown_entity_falls_back_to_html(caplog: pytest.LogCaptureFixture) -> None:
    data = (
        b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "x.dtd">'
        b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>a&bogus;b</p></body></html>'
    )

    with caplog.at_level(logging.WARNING):
        parsed = parse_document(data)

    assert parsed.is_html
    assert "unknown entity reference" in caplog.text


def test_serialize_document_keeps_prolog_and_epilog() -> None:
    data = b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n' + XHTML + b"\n"
    parsed = parse_document(data)
    parsed.root[0][0].text = "y"

    assert serialize_document(parsed) == data.replace(b"<p>x</p>", b"<p>y</p>")


def test_close_empty_xhtml_elements() -> None:
    root = etree.fromstring(
        b'<html xmlns="http://www.w3.org/1999/xhtml"><body><a id="x"/><br/><p>t</p>'
        b'<svg xmlns="http://www.w3.org/2000/svg"><g/></svg></body></html>'
    )

    close_empty_xhtml_elements(root)

    assert b'<a id="x"></a><br/>' in etree.tostring(root)
    assert b"<g/>" in etree.tostring(root)


def test_whitespace_helpers() -> None:
    assert normalize_ws(f" \n a \t b{NBSP} c \r\n") == f"a b{NBSP} c"
    assert leading_ws(None) == trailing_ws(None) == ""
    assert leading_ws("\n  x ") == "\n  "
    assert trailing_ws(" x \n") == " \n"
    assert leading_ws("   ") == "   "


def test_local_name() -> None:
    root = etree.fromstring(b'<a xmlns="urn:x"><!-- c --><B/></a>')
    html_like = etree.fromstring(b"<DIV/>")

    assert local_name(root) == "a"
    assert local_name(root[0]) == ""
    assert local_name(root[1]) == "B"
    assert local_name(html_like) == "div"
