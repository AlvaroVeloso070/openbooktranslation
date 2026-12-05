"""QA check: placeholder integrity."""

from __future__ import annotations

from openbooktranslation.model import InlineSpan
from openbooktranslation.qa import QAContext, QAInput
from openbooktranslation.qa.placeholders import check_placeholders

EM = InlineSpan(n=1, tag="em")
BR = InlineSpan(n=2, tag="br", void=True)
CONTEXT = QAContext(target_language="pt-BR", source_language="en")


def item(translation: str) -> QAInput:
    return QAInput(
        block_id="0001-00000",
        source="He said ⟦1⟧never⟦/1⟧⟦2/⟧ again.",
        translation=translation,
        spans=(EM, BR),
    )


def test_valid_placeholders_give_no_finding() -> None:
    assert check_placeholders(item("Ele disse ⟦1⟧nunca⟦/1⟧⟦2/⟧ mais."), CONTEXT) == []


def test_reordered_placeholders_are_fine() -> None:
    assert check_placeholders(item("⟦2/⟧Ele disse ⟦1⟧nunca⟦/1⟧ mais."), CONTEXT) == []


def test_missing_placeholder_is_an_error() -> None:
    [finding] = check_placeholders(item("Ele disse nunca⟦2/⟧ mais."), CONTEXT)

    assert finding.check == "placeholders"
    assert finding.severity == "error"
    assert finding.block_id == "0001-00000"
    assert finding.message == (
        "The translation lost 2 formatting marks of the original (italics, links, notes...)."
    )
    assert finding.data == {"missing": ["⟦1⟧", "⟦/1⟧"], "extra": []}


def test_unknown_and_duplicated_placeholders_are_reported_together() -> None:
    [finding] = check_placeholders(item("⟦1⟧a⟦/1⟧ ⟦2/⟧⟦2/⟧ ⟦9/⟧"), CONTEXT)

    assert finding.message == "The translation has 2 formatting marks that the original does not."
    assert finding.data == {"missing": [], "extra": ["⟦2/⟧", "⟦9/⟧"]}


def test_missing_and_extra_together() -> None:
    [finding] = check_placeholders(item("⟦1⟧a⟦/1⟧ ⟦3/⟧"), CONTEXT)

    assert finding.message == (
        "The translation lost 1 formatting mark of the original (italics, links, notes...)."
        " It has 1 formatting mark that the original does not."
    )
    assert finding.data == {"missing": ["⟦2/⟧"], "extra": ["⟦3/⟧"]}


def test_bad_nesting_is_reported() -> None:
    spans = (InlineSpan(n=1, tag="em"), InlineSpan(n=2, tag="b"))
    bad = QAInput("b", "⟦1⟧a ⟦2⟧b⟦/2⟧⟦/1⟧", "⟦1⟧a ⟦2⟧b⟦/1⟧⟦/2⟧", spans)

    [finding] = check_placeholders(bad, CONTEXT)

    assert finding.message == "The formatting marks of the translation are out of order."
    assert finding.data == {"missing": [], "extra": []}


def test_a_stray_bracket_is_reported() -> None:
    [finding] = check_placeholders(item("Ele disse ⟦1⟧nunca⟦/1⟧⟦2/⟧ mais ⟦."), CONTEXT)

    assert finding.message == "The translation has a stray ⟦ or ⟧ bracket."


def test_block_without_spans_and_text_without_placeholders() -> None:
    assert check_placeholders(QAInput("b", "Hello there", "Olá"), CONTEXT) == []
