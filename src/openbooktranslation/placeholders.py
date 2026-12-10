"""Inline placeholders: turn inline markup into ``⟦n⟧…⟦/n⟧`` / ``⟦n/⟧`` and back.

The LLM sees clean text where every inline element of a block (``<em>``, ``<a>``, ``<br/>``,
footnote references, ...) is replaced by a numbered placeholder. Translations are checked with
:func:`validate` and turned back into lxml nodes with :func:`decode`.

- Paired elements become ``⟦n⟧…⟦/n⟧``; empty elements and opaque content (skipped elements such
  as ``<code>``, comments) become ``⟦n/⟧``. Numbers follow document order, starting at 1.
- Literal ``⟦`` and ``⟧`` in the text are escaped by doubling them (``⟦⟦`` and ``⟧⟧``).
- Whitespace is normalized in the encoded text; the EPUB writer restores the leading and
  trailing whitespace of the original.

Invariant (property-tested): ``encode(decode(encode(x))) == encode(x)``, and ``decode``
rebuilds a structurally equal tree.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from lxml import etree
from pydantic import BaseModel, ConfigDict

from openbooktranslation.model import InlineSpan
from openbooktranslation.xmlutil import Element, normalize_ws

OPEN = "⟦"
CLOSE = "⟧"
COMMENT_TAG = "#comment"
PI_TAG = "#pi"

_TOKEN = re.compile(r"⟦(?:/(\d+)|(\d+)(/?))⟧")
_FRAGMENT_TAG = "obt-fragment"

TokenKind = Literal["text", "open", "close", "void"]
ProblemKind = Literal["missing", "duplicated", "unknown", "bad_nesting", "stray_bracket"]


class PlaceholderProblem(BaseModel):
    """One problem found in a translated text by :func:`validate`."""

    model_config = ConfigDict(frozen=True)

    kind: ProblemKind
    n: int | None = None
    message: str


class PlaceholderError(ValueError):
    """Raised by :func:`decode` / :func:`parse` when a text fails placeholder validation."""

    def __init__(self, problems: Sequence[PlaceholderProblem]) -> None:
        self.problems = list(problems)
        super().__init__("; ".join(problem.message for problem in self.problems))


@dataclass(frozen=True)
class Token:
    """A lexical token of an encoded text. ``text`` is unescaped; ``n`` is 0 for text."""

    kind: TokenKind
    n: int = 0
    text: str = ""


def escape(text: str) -> str:
    """Escape literal brackets so they cannot be mistaken for placeholders."""
    return text.replace(OPEN, OPEN + OPEN).replace(CLOSE, CLOSE + CLOSE)


def placeholder(kind: TokenKind, n: int) -> str:
    """The placeholder string for an ``open``, ``close`` or ``void`` token."""
    if kind == "open":
        return f"{OPEN}{n}{CLOSE}"
    if kind == "close":
        return f"{OPEN}/{n}{CLOSE}"
    if kind == "void":
        return f"{OPEN}{n}/{CLOSE}"
    raise ValueError(f"not a placeholder kind: {kind}")


def tokenize(text: str) -> tuple[list[Token], list[PlaceholderProblem]]:
    """Split an encoded text into tokens. Stray brackets are reported and kept as text."""
    tokens: list[Token] = []
    problems: list[PlaceholderProblem] = []
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            tokens.append(Token("text", text="".join(buffer)))
            buffer.clear()

    i = 0
    while i < len(text):
        char = text[i]
        if char in (OPEN, CLOSE):
            if text.startswith(char * 2, i):
                buffer.append(char)
                i += 2
                continue
            match = _TOKEN.match(text, i) if char == OPEN else None
            if match is not None:
                flush()
                if match.group(1) is not None:
                    tokens.append(Token("close", int(match.group(1))))
                elif match.group(3):
                    tokens.append(Token("void", int(match.group(2))))
                else:
                    tokens.append(Token("open", int(match.group(2))))
                i = match.end()
                continue
            problems.append(
                PlaceholderProblem(kind="stray_bracket", message=f"stray {char!r} at offset {i}")
            )
        buffer.append(char)
        i += 1
    flush()
    return tokens, problems


def validate(translated: str, spans: Sequence[InlineSpan]) -> list[PlaceholderProblem]:
    """Check that ``translated`` uses exactly the placeholders of ``spans``, properly nested.

    Returns an empty list when the text is valid.
    """
    tokens, problems = tokenize(translated)
    expected: set[tuple[int, TokenKind]] = set()
    for span in spans:
        if span.void:
            expected.add((span.n, "void"))
        else:
            expected.update({(span.n, "open"), (span.n, "close")})

    counts: Counter[tuple[int, TokenKind]] = Counter(
        (token.n, token.kind) for token in tokens if token.kind != "text"
    )
    for (n, kind), count in sorted(counts.items()):
        shown = placeholder(kind, n)
        if (n, kind) not in expected:
            problems.append(
                PlaceholderProblem(kind="unknown", n=n, message=f"unknown placeholder {shown}")
            )
        elif count > 1:
            problems.append(
                PlaceholderProblem(
                    kind="duplicated", n=n, message=f"placeholder {shown} appears {count} times"
                )
            )
    for n, kind in sorted(expected):
        if counts[(n, kind)] == 0:
            shown = placeholder(kind, n)
            problems.append(
                PlaceholderProblem(kind="missing", n=n, message=f"missing placeholder {shown}")
            )

    if not problems:
        stack: list[int] = []
        for token in tokens:
            if token.kind == "open":
                stack.append(token.n)
            elif token.kind == "close":
                if not stack or stack[-1] != token.n:
                    problems.append(
                        PlaceholderProblem(
                            kind="bad_nesting",
                            n=token.n,
                            message=f"{placeholder('close', token.n)} does not close the "
                            "innermost open placeholder",
                        )
                    )
                    break
                stack.pop()
    return problems


def parse(translated: str, spans: Sequence[InlineSpan]) -> list[Token]:
    """Validate and tokenize ``translated``. Raises :class:`PlaceholderError` if invalid."""
    problems = validate(translated, spans)
    if problems:
        raise PlaceholderError(problems)
    tokens, _ = tokenize(translated)
    return tokens


def strip_placeholders(text: str) -> str:
    """Plain text of an encoded string: placeholders removed, brackets unescaped."""
    tokens, _ = tokenize(text)
    return "".join(token.text for token in tokens)


def render(tokens: Iterable[Token]) -> str:
    """The encoded text of ``tokens`` (the inverse of :func:`tokenize` for a valid text)."""
    return "".join(
        escape(token.text) if token.kind == "text" else placeholder(token.kind, token.n)
        for token in tokens
    )


NestedMap = dict[int, list[int]]
"""Outer placeholder number → the numbers folded into it, outermost first."""


def collapse_nested(text: str) -> tuple[str, NestedMap]:
    """Fold pairs that wrap exactly the same content into their outer pair.

    ``⟦1⟧⟦2⟧was⟦/2⟧⟦/1⟧`` (e.g. ``<span class="emphasis"><em>was</em></span>``) becomes
    ``⟦1⟧was⟦/1⟧`` with ``{1: [2]}``, so a model has fewer placeholders to keep;
    :func:`expand_nested` puts the inner pairs back. A text with stray brackets or bad nesting
    is returned unchanged with an empty map.
    """
    tokens, problems = tokenize(text)
    if problems:
        return text, {}
    closes: dict[int, int] = {}
    stack: list[int] = []
    for index, token in enumerate(tokens):
        if token.kind == "open":
            stack.append(index)
        elif token.kind == "close":
            if not stack or tokens[stack[-1]].n != token.n:
                return text, {}
            closes[stack.pop()] = index
    if stack:
        return text, {}
    removed: set[int] = set()
    mapping: NestedMap = {}
    for start in sorted(closes):
        if start in removed:
            continue
        inner: list[int] = []
        first, last = start, closes[start]
        while closes.get(first + 1) == last - 1:
            first, last = first + 1, last - 1
            inner.append(tokens[first].n)
            removed.update((first, last))
        if inner:
            mapping[tokens[start].n] = inner
    if not mapping:
        return text, {}
    return render(token for index, token in enumerate(tokens) if index not in removed), mapping


def expand_nested(text: str, mapping: Mapping[int, Sequence[int]]) -> str:
    """Undo :func:`collapse_nested` in a translated text: ``⟦1⟧`` → ``⟦1⟧⟦2⟧`` and ``⟦/1⟧`` →
    ``⟦/2⟧⟦/1⟧``. A text with stray brackets is returned unchanged (validation rejects it)."""
    if not mapping:
        return text
    tokens, problems = tokenize(text)
    if problems:
        return text
    expanded: list[Token] = []
    for token in tokens:
        inner = mapping.get(token.n, ()) if token.kind in ("open", "close") else ()
        if token.kind == "open":
            expanded += [token, *(Token("open", n) for n in inner)]
        elif token.kind == "close":
            expanded += [*(Token("close", n) for n in reversed(inner)), token]
        else:
            expanded.append(token)
    return render(expanded)


Lifted = list[tuple[int, float]]
"""Void placeholders taken out of a text: ``(n, where)``, ``where`` being the position in the
text's plain characters as a fraction (``0.0`` at the start, ``1.0`` at the end)."""

_INVISIBLE_TAGS = frozenset({"a", "span"})


def invisible_voids(spans: Iterable[InlineSpan]) -> set[int]:
    """The void placeholders of ``spans`` that show nothing: empty anchors and spans (page
    markers such as ``<a id="Page_13"/>``, link targets), comments and processing
    instructions. Where they sit in a sentence does not matter to a reader, so they need not
    go through a model, which tends to drop them (:func:`lift_voids`). Line breaks, images and
    opaque content (``<code>``) are not among them."""
    return {
        span.n
        for span in spans
        if span.void
        and (
            span.tag in (COMMENT_TAG, PI_TAG)
            or (span.raw is None and span.tag.rpartition("}")[2] in _INVISIBLE_TAGS)
        )
    }


def lift_voids(text: str, numbers: Iterable[int]) -> tuple[str, Lifted]:
    """``text`` without the void placeholders ``numbers``, and where each one was.

    :func:`restore_voids` puts them back into a translation at about the same place. A text
    with stray brackets, or one with no other text than those placeholders, is returned
    unchanged with nothing lifted. Two spaces left side by side become one.
    """
    wanted = set(numbers)
    if not wanted:
        return text, []
    tokens, problems = tokenize(text)
    if problems:
        return text, []
    total = sum(len(token.text) for token in tokens if token.kind == "text")
    kept: list[Token] = []
    lifted: Lifted = []
    offset = 0
    for token in tokens:
        if token.kind == "void" and token.n in wanted:
            lifted.append((token.n, offset / total if total else 0.0))
            continue
        if token.kind == "text":
            offset += len(token.text)
            if kept and kept[-1].kind == "text":  # rejoin the text around a lifted placeholder
                left, right = kept[-1].text, token.text
                if left.endswith(" ") and right.startswith(" "):
                    right = right[1:]
                kept[-1] = Token("text", text=left + right)
                continue
        kept.append(token)
    if not lifted or not any(token.kind == "text" and token.text.strip() for token in kept):
        return text, []
    return render(kept), lifted


def restore_voids(text: str, lifted: Lifted) -> str:
    """Put the placeholders of :func:`lift_voids` back into ``text`` (a translation): each at
    the start of the word nearest to its relative position (at the very start or end when it
    was there), outside any pair that opens at that point. A text with stray brackets is
    returned unchanged (validation rejects it)."""
    if not lifted:
        return text
    tokens, problems = tokenize(text)
    if problems:
        return text
    plain = "".join(token.text for token in tokens if token.kind == "text")
    size = len(plain)
    starts = [0, *(i for i in range(1, size) if plain[i - 1].isspace() and not plain[i].isspace())]
    starts.append(size)
    at: dict[int, list[int]] = {}
    for n, where in lifted:
        if where <= 0:
            position = 0
        elif where >= 1:
            position = size
        else:
            target = where * size
            position = min(starts, key=lambda start: (abs(start - target), start))
        at.setdefault(position, []).append(n)
    restored: list[Token] = []
    offset = 0
    for token in tokens:
        if token.kind != "text":
            if token.kind != "close":  # never inside a pair that ends here
                restored += [Token("void", n) for n in at.pop(offset, [])]
            restored.append(token)
            continue
        end = offset + len(token.text)
        cut = offset
        for position in sorted(p for p in at if offset <= p < end):
            if position > cut:
                restored.append(Token("text", text=token.text[cut - offset : position - offset]))
                cut = position
            restored += [Token("void", n) for n in at.pop(position)]
        restored.append(Token("text", text=token.text[cut - offset :]))
        offset = end
    for position in sorted(at):
        restored += [Token("void", n) for n in at[position]]
    return render(restored)


def restore_missing_voids(text: str, source: str, spans: Iterable[InlineSpan]) -> str:
    """``text`` with the invisible void placeholders (:func:`invisible_voids`) of ``source``
    that it lacks put back where they were in ``source`` (:func:`restore_voids`)."""
    tokens, problems = tokenize(text)
    if problems:
        return text
    present = {token.n for token in tokens if token.kind == "void"}
    missing = invisible_voids(spans) - present
    if not missing:
        return text
    return restore_voids(text, lift_voids(source, missing)[1])


# ---------------------------------------------------------------- lxml encode / decode


@dataclass
class Encoded:
    source: str
    spans: list[InlineSpan] = field(default_factory=list[InlineSpan])


@dataclass
class Fragment:
    """Decoded inline content: the leading text and the inline child nodes (with tails)."""

    text: str
    children: list[Element]


def _declared_nsmap(node: Element) -> dict[str, str]:
    parent = node.getparent()
    inherited = parent.nsmap if parent is not None else {}
    return {prefix or "": uri for prefix, uri in node.nsmap.items() if inherited.get(prefix) != uri}


def encode(
    lead: str | None,
    nodes: Iterable[Element],
    *,
    opaque: Callable[[Element], bool] | None = None,
) -> Encoded:
    """Encode inline content: a leading text followed by inline nodes (whose tails count).

    ``opaque(element)`` marks elements whose content must not be translated; they become void
    placeholders holding their serialized XML. Comments and processing instructions are
    always opaque.
    """
    parts: list[str] = [escape(lead or "")]
    spans: list[InlineSpan] = []

    def visit(node: Element) -> None:
        n = len(spans) + 1
        if node.tag is etree.Comment:
            spans.append(InlineSpan(n=n, tag=COMMENT_TAG, void=True, raw=node.text or ""))
            parts.append(placeholder("void", n))
        elif node.tag is etree.PI:
            target = str(getattr(node, "target", ""))
            spans.append(
                InlineSpan(
                    n=n, tag=PI_TAG, attrs={"target": target}, void=True, raw=node.text or ""
                )
            )
            parts.append(placeholder("void", n))
        elif not isinstance(node.tag, str):
            raise TypeError(f"cannot encode node {node!r}")
        else:
            attrs = {str(key): str(value) for key, value in node.attrib.items()}
            nsmap = _declared_nsmap(node)
            if opaque is not None and opaque(node):
                raw = etree.tostring(node, encoding="unicode", with_tail=False)
                spans.append(
                    InlineSpan(n=n, tag=node.tag, attrs=attrs, void=True, nsmap=nsmap, raw=raw)
                )
                parts.append(placeholder("void", n))
            elif len(node) == 0 and not node.text:
                spans.append(InlineSpan(n=n, tag=node.tag, attrs=attrs, void=True, nsmap=nsmap))
                parts.append(placeholder("void", n))
            else:
                spans.append(InlineSpan(n=n, tag=node.tag, attrs=attrs, nsmap=nsmap))
                parts.append(placeholder("open", n))
                parts.append(escape(node.text or ""))
                for child in node:
                    visit(child)
                parts.append(placeholder("close", n))
        parts.append(escape(node.tail or ""))

    for node in nodes:
        visit(node)
    return Encoded(normalize_ws("".join(parts)), spans)


def encode_element(element: Element, *, opaque: Callable[[Element], bool] | None = None) -> Encoded:
    """Encode the whole inline content of ``element`` (its text and all its children)."""
    return encode(element.text, list(element), opaque=opaque)


def _nsmap_arg(nsmap: Mapping[str, str]) -> dict[str | None, str] | None:
    return {(prefix or None): uri for prefix, uri in nsmap.items()} or None


def _rebuild_opaque(span: InlineSpan) -> Element:
    raw = span.raw or ""
    if span.tag == COMMENT_TAG:
        return etree.Comment(raw)
    if span.tag == PI_TAG:
        return etree.PI(span.attrs.get("target", "pi"), raw or None)
    return etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True))


def decode(
    text: str,
    spans: Sequence[InlineSpan],
    *,
    nsmap: Mapping[str | None, str] | None = None,
) -> Fragment:
    """Rebuild inline lxml content from an encoded (translated) text.

    ``nsmap`` should be the in-scope namespaces of the element that will receive the content,
    so the rebuilt elements use the same prefixes. Raises :class:`PlaceholderError` when the
    text fails :func:`validate`.
    """
    tokens = parse(text, spans)
    by_n = {span.n: span for span in spans}
    root = etree.Element(_FRAGMENT_TAG, nsmap=dict(nsmap) if nsmap else None)
    stack: list[Element] = [root]

    def add_text(value: str) -> None:
        parent = stack[-1]
        if len(parent):
            last = parent[-1]
            last.tail = (last.tail or "") + value
        else:
            parent.text = (parent.text or "") + value

    for token in tokens:
        if token.kind == "text":
            add_text(token.text)
        elif token.kind == "close":
            stack.pop()
        else:
            span = by_n[token.n]
            if span.raw is not None:
                stack[-1].append(_rebuild_opaque(span))
                continue
            element = etree.SubElement(
                stack[-1], span.tag, attrib=dict(span.attrs), nsmap=_nsmap_arg(span.nsmap)
            )
            if token.kind == "open":
                stack.append(element)
    return Fragment(root.text or "", list(root))


def decode_into(element: Element, text: str, spans: Sequence[InlineSpan]) -> None:
    """Replace the inline content of ``element`` with the decoded ``text``."""
    fragment = decode(text, spans, nsmap=element.nsmap)
    for child in list(element):
        element.remove(child)
    element.text = fragment.text or None
    element.extend(fragment.children)
