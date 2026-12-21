"""QA check: dialogue punctuated against the book's dialogue style."""

from __future__ import annotations

import pytest

from openbooktranslation.pipeline.config import DialogueStyle
from openbooktranslation.qa import QAContext, QAInput
from openbooktranslation.qa.dialogue import check_dialogue, dialogue_opening


def context(dialogue: DialogueStyle | None) -> QAContext:
    return QAContext(target_language="pt-BR", source_language="en", dialogue=dialogue)


def item(source: str, translation: str) -> QAInput:
    return QAInput(block_id="0003-00012", source=source, translation=translation)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("— Juraria!", "dashes"),
        ("\u2013Juraria!", "dashes"),
        ("- Juraria!", "dashes"),
        ("“I'd swear to it!”", "quotes"),
        ("« Je le jure ! »", "quotes"),
        ("„Ich schwöre!“", "quotes"),
        ("「誓う」", "quotes"),
        ("  ⟦1⟧“In italics,”⟦/1⟧ he said.", "quotes"),
        ("He swore to it.", None),
        # A separator, or marks without words: not dialogue.
        ("\u2014\u2014\u2014\u2014", None),
        ("\u2014 \u2014", None),
        ("-- 1 --", None),
        ("\u201c\u2026\u201d", None),
        ("\u2014", None),
        # An elision, not a quotation.
        ("\u2019m Brodeck.", None),
        ("'tis the season.", None),
        ("'Hello,' he said.", "quotes"),
        ("-5 degrees.", None),
        ("", None),
        ("⟦1/⟧", None),
    ],
)
def test_dialogue_opening(text: str, expected: str | None) -> None:
    assert dialogue_opening(text) == expected


def test_quotation_marks_in_a_dashes_book_are_flagged() -> None:
    findings = check_dialogue(
        item("“I'd swear to it!” he said.", "“Juraria!”, disse ele."),
        context("dashes"),
    )

    assert [(f.check, f.severity) for f in findings] == [("dialogue", "warning")]
    assert findings[0].message == (
        "Dialogue in this book opens with a dash (—), not with quotation marks."
    )
    assert findings[0].data == {"expected": "dashes", "found": "quotes"}


def test_a_dash_in_a_quotes_book_is_flagged() -> None:
    findings = check_dialogue(item("— Je le jure !", "— I swear it!"), context("quotes"))

    assert findings[0].message == (
        "Dialogue in this book goes between quotation marks, not after a dash."
    )
    assert findings[0].data == {"expected": "quotes", "found": "dashes"}


@pytest.mark.parametrize(
    ("source", "translation", "dialogue"),
    [
        # Follows the style.
        ("“I'd swear to it!”", "— Juraria!", "dashes"),
        ("— Je le jure !", "“Juro!”", "quotes"),
        # No style: nothing is checked.
        ("“I'd swear to it!”", "“Juraria!”", None),
        # The original does not open with dialogue (a title, a citation inside narration).
        ("He hummed “Johanni's Complaint.”", "“O lamento”, cantarolou.", "dashes"),
        # The translation opens with neither.
        ("“Yes,” he said.", "Ele disse que sim.", "dashes"),
    ],
)
def test_nothing_to_flag(source: str, translation: str, dialogue: DialogueStyle | None) -> None:
    assert check_dialogue(item(source, translation), context(dialogue)) == []


def test_a_thought_the_original_puts_between_quotes_is_not_dialogue() -> None:
    ctx = QAContext(
        target_language="pt-BR", source_language="ru", dialogue="dashes", source_dialogue="dashes"
    )

    thought = item("«Какой ужас», — подумал он.", "«Que horror», pensou ele.")
    speech = item("— Какой ужас, — сказал он.", "«Que horror», disse ele.")

    assert check_dialogue(thought, ctx) == []
    assert [f.check for f in check_dialogue(speech, ctx)] == ["dialogue"]


def test_without_a_source_style_the_block_opening_decides() -> None:
    thought = item("«Какой ужас», — подумал он.", "«Que horror», pensou ele.")

    assert [f.check for f in check_dialogue(thought, context("dashes"))] == ["dialogue"]


@pytest.mark.parametrize(
    "translation",
    ["— “Um rei!” ele disse.", "—“Um rei!” ele disse.", "— «Um rei!» ele disse.", "- “Um rei!”"],
)
def test_a_dash_followed_by_quotation_marks_is_flagged(translation: str) -> None:
    findings = check_dialogue(item("— Король! — сказал он.", translation), context("dashes"))

    assert [f.check for f in findings] == ["dialogue"]
    assert findings[0].data == {"expected": "dashes", "found": "dash_and_quotes"}
    assert "no quotation marks" in findings[0].message


def test_a_dash_followed_by_quotation_marks_is_flagged_through_placeholders() -> None:
    findings = check_dialogue(
        item("⟦1⟧— Король!⟦/1⟧", "⟦1⟧— ⟦2⟧“Um rei!”⟦/2⟧⟦/1⟧"), context("dashes")
    )

    assert findings[0].data["found"] == "dash_and_quotes"


def test_a_dash_with_a_quote_in_the_middle_is_fine() -> None:
    assert check_dialogue(item("— Король!", "— Ele leu “Rei” ontem."), context("dashes")) == []
