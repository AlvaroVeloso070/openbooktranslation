"""Dialogue punctuation: a paragraph of dialogue that does not follow the book's style.

With a dialogue style set (``stages.analyze.dialogue``, chosen by the analysis or by the
user), a block whose original opens with dialogue (a quotation mark or a dash, placeholders
and spaces ignored) and whose translation opens with the other style is flagged: a
``dashes`` book wants "— Juraria!", a ``quotes`` book wants "“Juraria!”". Only the opening of
a paragraph is checked: quotation marks inside one also mark titles and citations.

Two refinements: when the original itself marks speech in one style
(``stages.analyze.source_dialogue``, say dashes) a block that opens in the other (a thought
between «», a quotation) is not dialogue and is left alone; and in a ``dashes`` book a
translation that opens with a dash *and* quotation marks (``— “Um rei!” ele disse``) is
flagged, although it starts with the right character.
"""

from __future__ import annotations

from openbooktranslation.pipeline.config import DialogueStyle
from openbooktranslation.qa.base import Finding, QAContext, QAInput, plain_text

DASHES = "\u2014\u2013\u2015"
"""Em dash, en dash, horizontal bar (a hyphen counts when a space follows it)."""
QUOTES = "\"'\u201c\u201d\u201e\u00ab\u00bb\u2039\u203a\u2018\u2019\u201a\u300c\u300e"
"""Straight, curly, low-9, angle (guillemets) and CJK corner quotation marks."""
_APOSTROPHES = "'\u2019"
_OPENING_QUOTES = '"\u201c\u00ab\u201e\u2018\u2039\u300c\u300e'

_MESSAGES: dict[DialogueStyle, str] = {
    "dashes": "Dialogue in this book opens with a dash (—), not with quotation marks.",
    "quotes": "Dialogue in this book goes between quotation marks, not after a dash.",
}
_DASH_AND_QUOTES = (
    "Dialogue in this book opens with a dash (—) and has no quotation marks: "
    "write “— Um rei! — ele disse”, not “— “Um rei!” ele disse”."
)


def _has_words(text: str) -> bool:
    return any(char.isalpha() for char in text)


def dialogue_opening(text: str) -> DialogueStyle | None:
    """How ``text`` opens: a line of dialogue after a dash, a quotation, or neither. A run of
    dashes (a separator such as "————"), marks without words after them and an elision
    ("I'm" as "'m Brodeck", when a drop cap holds the "I") are neither."""
    plain = plain_text(text)
    if not plain:
        return None
    rest = plain[1:].lstrip()
    if plain[0] in DASHES or plain.startswith("- "):
        if rest[:1] in DASHES or rest.startswith("-") or not _has_words(rest):
            return None
        return "dashes"
    if plain[0] in QUOTES and _has_words(rest):
        # An apostrophe before a lowercase letter elides one ("'m", "'tis").
        if plain[0] in _APOSTROPHES and plain[1:2].islower():
            return None
        return "quotes"
    return None


def dash_and_quotes(text: str) -> bool:
    """Whether ``text`` opens with a dash immediately followed (spaces and placeholders
    ignored) by an opening quotation mark."""
    plain = plain_text(text)
    if not plain or not (plain[0] in DASHES or plain.startswith("- ")):
        return False
    rest = plain[1:].lstrip()
    return bool(rest) and rest[0] in _OPENING_QUOTES


def check_dialogue(item: QAInput, context: QAContext) -> list[Finding]:
    style = context.dialogue
    opening = dialogue_opening(item.source)
    if style is None or opening is None:
        return []
    if context.source_dialogue is not None and opening != context.source_dialogue:
        return []  # a thought or a quotation, not speech
    if style == "dashes" and dash_and_quotes(item.translation):
        return [
            Finding(
                block_id=item.block_id,
                check="dialogue",
                severity="warning",
                message=_DASH_AND_QUOTES,
                data={"expected": style, "found": "dash_and_quotes"},
            )
        ]
    found = dialogue_opening(item.translation)
    if found is None or found == style:
        return []
    return [
        Finding(
            block_id=item.block_id,
            check="dialogue",
            severity="warning",
            message=_MESSAGES[style],
            data={"expected": style, "found": found},
        )
    ]
