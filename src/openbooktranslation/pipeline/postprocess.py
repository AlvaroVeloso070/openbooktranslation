# ruff: noqa: RUF001, RUF002, RUF003 (typographic quotation marks and dashes are the subject)
"""Deterministic clean-up of a translation, before it is checked and saved.

Small models make a few mechanical slips again and again; each is fixed here, by a pure,
idempotent function that works on texts with placeholders and never adds, drops or reorders
one (it only edits the characters between them):

1. In a ``dashes`` book, a paragraph that opens with speech in the original but with a dash
   *and* quotation marks in the translation loses the quotes: ``— “Um rei!” ele disse.``
   becomes ``— Um rei! — ele disse.``. Only the clear case is fixed (one quoted span right
   after the dash, followed by nothing, punctuation or a lowercase narration); anything else
   is left for the ``dialogue`` check to report.
2. In a ``dashes`` book, a speech paragraph that opens with a plain hyphen (``-Para mim``)
   opens with an em dash (``— Para mim``).
3. Literal markdown emphasis (``*word*``, ``**word**``, ``_word_``) loses its markers, unless
   the original has some itself.
4. Quotation marks the target language does not use (models carry over the original's ``« »``,
   ``» «``, ``„ “`` or type ASCII ``"``) become the target's own (:data:`TARGET_QUOTES`):
   ``«Será?»`` becomes ``“Será?”`` in Brazilian Portuguese, and a quotation inside another
   gets the inner pair (``‘ ’``). Each mark's direction comes from its neighbours (a mark after
   a space opens, one before a space or punctuation closes), the glyph deciding when they do
   not; French spaces inside guillemets go. A paragraph with no foreign mark is left as it is
   (its ``‘ ’`` are often apostrophes), and so is every target without an entry, and a
   paragraph with JSON debris, which the ``artifacts`` check must still see.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from openbooktranslation.pipeline.config import DialogueStyle
from openbooktranslation.qa.artifacts import JSON_DEBRIS, MARKDOWN_EMPHASIS
from openbooktranslation.qa.dialogue import DASHES, dialogue_opening

_PH = r"⟦/?\d+/?⟧"
_SKIP = rf"(?:\s|{_PH})*"
_OPENERS = {"“": "”", "«": "»", "„": "“", '"': '"'}
_QUOTE_CHARS = '“”«»„"「」『』'
_DASH_QUOTE = re.compile(
    rf"^(?P<head>{_SKIP}[{DASHES}]{_SKIP})(?P<open>[{re.escape(''.join(_OPENERS))}])"
)
_HYPHEN = re.compile(rf"^(?P<head>{_SKIP})-(?=[^\W\d_]|[ \t])[ \t]*")
_CLOSING_PH = re.compile(r"^(?:[ \t]*⟦/\d+⟧)+")
_LEADING_PH = re.compile(rf"^(?:\s|{_PH})*")
_ONLY_PUNCTUATION = re.compile(r"^[.,;:!?…]*$")


def _unquote_after_dash(text: str) -> str:
    match = _DASH_QUOTE.match(text)
    if match is None:
        return text
    opening = match.group("open")
    closing = _OPENERS[opening]
    start = match.end()
    end = text.find(closing, start)
    if end < 0:
        return text
    inner = text[start:end]
    if any(char in _QUOTE_CHARS + "\u2018" for char in inner) or not inner.strip():
        return text  # nested quotation: not a clear case
    head, rest = match.group("head"), text[end + 1 :]
    if any(char in _QUOTE_CHARS for char in rest):
        return text  # another quoted span: not a clear case
    remainder = _LEADING_PH.sub("", rest)
    if not remainder.strip() or _ONLY_PUNCTUATION.match(remainder.strip()):
        return head + inner + rest  # nothing but punctuation after the quote
    after = rest.lstrip(" \t")
    if after.startswith(","):
        after = after[1:].lstrip(" \t")
    closing_ph = _CLOSING_PH.match(after)
    tail_head = ""
    if closing_ph is not None:
        tail_head = closing_ph.group(0).replace(" ", "").replace("\t", "")
        after = after[closing_ph.end() :].lstrip(" \t")
    first = _LEADING_PH.sub("", after)[:1]
    if not first.islower():
        return text
    return f"{head}{inner.rstrip()}{tail_head} — {after}"


def _fix_hyphen(text: str) -> str:
    return _HYPHEN.sub(lambda m: f"{m.group('head')}— ", text, count=1)


def _strip_markdown(source: str, text: str) -> str:
    if MARKDOWN_EMPHASIS.search(source):
        return text
    return MARKDOWN_EMPHASIS.sub(
        lambda m: m.group(0)[len(m.group(1) or m.group(2)) : -len(m.group(1) or m.group(2))], text
    )


class QuoteStyle(NamedTuple):
    """The quotation marks of a language: the outer pair, then the pair for a quotation inside
    a quotation."""

    open: str
    close: str
    inner_open: str
    inner_close: str


_CURLY = QuoteStyle("“", "”", "‘", "’")

TARGET_QUOTES: dict[str, QuoteStyle | None] = {
    "en": _CURLY,
    "en-gb": None,  # British books often quote with ‘ ’ first: a publisher's choice
    "pt-br": _CURLY,
}
"""The quotation marks the normalizer converts to, by target language (BCP 47, lowercase):
the full tag first, then the primary subtag. Only the languages whose usage is settled are
listed; others (French, German, Spanish, European Portuguese, where guillemets or low marks
are usual and a house style decides) keep what the model wrote."""

_FOREIGN_MARKS = frozenset('«»„"‹›')
_DOUBLE_MARKS = frozenset('«»„"‹›“”')
_GUILLEMETS = frozenset("«»‹›")
_INNER_SPACE = " \u00a0\u202f"
_OPENS_AFTER = frozenset("([{—–-/")
_CLOSES_BEFORE = frozenset(".,;:!?…)]}—–-")
_ENDS_A_PHRASE = frozenset(".,;:!?…)]}")
_GLYPH_OPENS = {"«": True, "»": False, "„": True, "‹": True, "›": False, "“": True, "”": False}
_PLACEHOLDER = re.compile(_PH)


def quote_style(language: str) -> QuoteStyle | None:
    """The :data:`TARGET_QUOTES` entry of ``language`` (BCP 47), if any."""
    tag = language.lower()
    if tag in TARGET_QUOTES:
        return TARGET_QUOTES[tag]
    return TARGET_QUOTES.get(tag.split("-", 1)[0])


def _neighbours(text: str, index: int) -> tuple[str | None, str | None]:
    """The characters before and after ``text[index]``, placeholders skipped."""
    before = text[:index]
    while (match := re.search(rf"{_PH}$", before)) is not None:
        before = before[: match.start()]
    after = text[index + 1 :]
    while (match := _PLACEHOLDER.match(after)) is not None:
        after = after[match.end() :]
    return (before[-1] if before else None), (after[0] if after else None)


def _opens(text: str, index: int, stack: list[str]) -> bool:
    """Whether the mark at ``text[index]`` opens a quotation."""
    mark = text[index]
    before, after = _neighbours(text, index)
    open_side = before is None or before.isspace() or before in _OPENS_AFTER
    open_side = open_side or before in _DOUBLE_MARKS
    close_side = after is None or after.isspace() or after in _CLOSES_BEFORE
    close_side = close_side or after in _DOUBLE_MARKS
    opening = open_side and after is not None and not after.isspace()
    opening = opening and after not in _ENDS_A_PHRASE
    closing = close_side and before is not None and not before.isspace()
    if opening != closing:
        return opening
    if mark == '"':
        return not stack or stack[-1] != '"'
    return _GLYPH_OPENS[mark]


def _convert_quotes(text: str, style: QuoteStyle) -> str:
    if not any(char in _FOREIGN_MARKS for char in text) or JSON_DEBRIS.search(text):
        return text  # JSON debris is left for the ``artifacts`` check to see
    out: list[str] = []
    stack: list[str] = []
    skip_space = False
    for index, char in enumerate(text):
        if skip_space and char in _INNER_SPACE:
            continue
        skip_space = False
        if char not in _DOUBLE_MARKS:
            out.append(char)
            continue
        if _opens(text, index, stack):
            out.append(style.open if not stack else style.inner_open)
            stack.append(char)
            skip_space = char in _GUILLEMETS
            continue
        if stack:
            stack.pop()
        if char in _GUILLEMETS:
            while out and out[-1] in _INNER_SPACE:
                out.pop()
        out.append(style.close if not stack else style.inner_close)
    return "".join(out)


def normalize_translation(
    source: str,
    text: str,
    *,
    dialogue: DialogueStyle | None,
    target_language: str | None = None,
) -> str:
    """``text`` (the translation of ``source``, both with placeholders) with the mechanical
    slips described in the module docstring fixed; the quotation marks are converted only
    with a ``target_language``. Deterministic and idempotent."""
    if dialogue == "dashes" and dialogue_opening(source) is not None:
        text = _fix_hyphen(text)
        text = _unquote_after_dash(text)
    style = quote_style(target_language) if target_language else None
    if style is not None:
        text = _convert_quotes(text, style)
    return _strip_markdown(source, text)
