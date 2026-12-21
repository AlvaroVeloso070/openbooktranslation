"""The deterministic translation clean-up: dash and quotes, hyphen openings, markdown."""

# ruff: noqa: RUF001 (typographic quotation marks and dashes are the subject)

from __future__ import annotations

import pytest

from openbooktranslation.pipeline.config import DialogueStyle
from openbooktranslation.pipeline.postprocess import normalize_translation, quote_style
from openbooktranslation.placeholders import tokenize, validate

SPEECH = "— Король!"


def fix(source: str, text: str, dialogue: DialogueStyle | None = "dashes") -> str:
    return normalize_translation(source, text, dialogue=dialogue)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("— “Um rei!” ele disse.", "— Um rei! — ele disse."),
        ("— «Um rei!» ele disse.", "— Um rei! — ele disse."),
        ("— „Um rei!“ ele disse.", "— Um rei! — ele disse."),
        ('— "Um rei!" ele disse.', "— Um rei! — ele disse."),
        ("—“Um rei!” ele disse.", "—Um rei! — ele disse."),
        ("— “Sim”, disse ele.", "— Sim — disse ele."),
        ("— “Sim.”", "— Sim."),
        ("— “Sim”.", "— Sim."),
        ("— “Sim, senhor” ⟦1⟧disse⟦/1⟧ ele.", "— Sim, senhor — ⟦1⟧disse⟦/1⟧ ele."),
        ("— ⟦1⟧“Sim”⟦/1⟧ ele disse.", "— ⟦1⟧Sim⟦/1⟧ — ele disse."),
    ],
)
def test_dash_and_quotes_lose_the_quotes(text: str, expected: str) -> None:
    assert fix(SPEECH, text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "— “Sim.” Ele foi embora.",  # an uppercase continuation: left to the check
        "— “Sim” e “não”, disse ele.",  # more than one quoted span
        "— “Ele disse ‘sim’ ontem” e saiu.",  # nested quotation
        "— “Sim, disse ele.",  # unbalanced
        "— Sim, disse ele sobre “o rei”.",  # a quotation in the middle
        "Ele disse: — “Sim” e foi.",  # the dash is not the opening
        "— “” disse ele.",  # an empty quotation
    ],
)
def test_unclear_cases_are_left_alone(text: str) -> None:
    assert fix(SPEECH, text) == text


def test_the_rule_needs_a_dashes_book_and_a_source_that_opens_with_speech() -> None:
    text = "— “Um rei!” ele disse."
    assert fix(SPEECH, text, "quotes") == text
    assert fix(SPEECH, text, None) == text
    assert fix("Ele viu um rei.", text) == text  # a source that does not open with dialogue


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("-Para mim", "— Para mim"),
        ("- Para mim", "— Para mim"),
        ("-  Para mim", "— Para mim"),
        ("⟦1⟧-Para mim⟦/1⟧", "⟦1⟧— Para mim⟦/1⟧"),
        ("— Para mim", "— Para mim"),
        ("-5 graus", "-5 graus"),
        ("--", "--"),
        ("Para-choque", "Para-choque"),
    ],
)
def test_a_hyphen_opening_becomes_an_em_dash(text: str, expected: str) -> None:
    assert fix(SPEECH, text) == expected


def test_a_hyphen_opening_is_left_when_the_book_is_not_dashes() -> None:
    assert fix(SPEECH, "-Para mim", "quotes") == "-Para mim"
    assert fix("He left.", "-Para mim") == "-Para mim"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ele disse *não* ao rei.", "Ele disse não ao rei."),
        ("Ele disse **não** ao rei.", "Ele disse não ao rei."),
        ("Ele disse _não_ ao rei.", "Ele disse não ao rei."),
        ("*Robert* e _Maria_ saíram.", "Robert e Maria saíram."),
        ("Ele disse ⟦1⟧*não*⟦/1⟧.", "Ele disse ⟦1⟧não⟦/1⟧."),
        ("O arquivo snake_case_name fica.", "O arquivo snake_case_name fica."),
        ("Dois * três * quatro.", "Dois * três * quatro."),
        ("a*b*c", "a*b*c"),
    ],
)
def test_markdown_emphasis_markers_are_removed(text: str, expected: str) -> None:
    assert fix("He said no to the king.", text, None) == expected


def test_markdown_in_the_source_is_kept() -> None:
    assert fix("He said *no* to the king.", "Ele disse *não* ao rei.", None) == (
        "Ele disse *não* ao rei."
    )


@pytest.mark.parametrize("dialogue", ["dashes", "quotes", None])
@pytest.mark.parametrize(
    "text",
    [
        "— “Um rei!” ele disse.",
        "-Para *mim*",
        "⟦1⟧— “Sim”⟦/1⟧ ele disse ⟦2/⟧ *e* saiu.",
        "Texto simples.",
        "",
    ],
)
def test_it_is_idempotent_and_keeps_every_placeholder(
    text: str, dialogue: DialogueStyle | None
) -> None:
    once = fix(SPEECH, text, dialogue)

    assert fix(SPEECH, once, dialogue) == once
    placeholders = [(t.kind, t.n) for t in tokenize(text)[0] if t.kind != "text"]
    assert placeholders == [(t.kind, t.n) for t in tokenize(once)[0] if t.kind != "text"]


def test_a_valid_translation_stays_valid() -> None:
    from openbooktranslation.model import InlineSpan

    spans = [InlineSpan(n=1, tag="{http://www.w3.org/1999/xhtml}em", attrs={}, void=False)]
    text = "— ⟦1⟧“Sim”⟦/1⟧ ele disse."

    assert validate(text, spans) == []
    assert validate(fix(SPEECH, text), spans) == []


def quotes(text: str, target: str = "pt-BR", dialogue: DialogueStyle | None = None) -> str:
    return normalize_translation("Он подумал.", text, dialogue=dialogue, target_language=target)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("«Será que morri?», pensou ele.", "“Será que morri?”, pensou ele."),
        ("Ele leu: »Caro senhor«.", "Ele leu: “Caro senhor”."),
        ("Ele leu: „Caro senhor“.", "Ele leu: “Caro senhor”."),
        ('Ele disse "sim" e saiu.', "Ele disse “sim” e saiu."),
        ('"Sim," disse ele.', "“Sim,” disse ele."),
        ("« Será ? » pensou.", "“Será ?” pensou."),
        ("palavras: «Eu não entendo », imaginamos", "palavras: “Eu não entendo”, imaginamos"),
        ("« Será »", "“Será”"),
        ("«Ele disse „não“ ontem»", "“Ele disse ‘não’ ontem”"),
        ("«Ele disse «não» ontem»", "“Ele disse ‘não’ ontem”"),
        ("“Ele disse «não» ontem”", "“Ele disse ‘não’ ontem”"),
        ("‹Não›, disse.", "“Não”, disse."),
        ("⟦1⟧«Sim»⟦/1⟧, disse.", "⟦1⟧“Sim”⟦/1⟧, disse."),
        ("Ele leu «⟦1⟧Sim⟦/1⟧».", "Ele leu “⟦1⟧Sim⟦/1⟧”."),
        ("(«Sim»)", "(“Sim”)"),
        ("e assim terminou.»", "e assim terminou.”"),  # closes a quotation opened before
        ("«E assim começou", "“E assim começou"),  # opens one that goes on
    ],
)
def test_foreign_quotation_marks_become_the_targets(text: str, expected: str) -> None:
    assert quotes(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "“Sim”, disse ele, “e ‘talvez’.”",  # already the target's marks
        "O ’s e d’água ficam.",  # apostrophes
        "Texto simples.",
        "",
    ],
)
def test_a_paragraph_with_no_foreign_mark_is_left_alone(text: str) -> None:
    assert quotes(text) == text


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("en", "“Yes”"),
        ("en-US", "“Yes”"),
        ("pt-br", "“Yes”"),
        ("en-GB", "«Yes»"),  # British usage varies: left alone
        ("pt-PT", "«Yes»"),  # European Portuguese uses guillemets
        ("fr", "«Yes»"),
        ("de", "«Yes»"),
    ],
)
def test_only_targets_with_a_settled_usage_are_converted(target: str, expected: str) -> None:
    assert quotes("«Yes»", target) == expected


def test_without_a_target_language_the_marks_are_kept() -> None:
    assert normalize_translation("x", "«Sim»", dialogue=None) == "«Sim»"


def test_quote_style_falls_back_to_the_primary_subtag() -> None:
    assert quote_style("en-AU") == quote_style("en")
    assert quote_style("en-GB") is None
    assert quote_style("ja") is None


def test_dash_and_guillemets_lose_the_quotes_before_the_conversion() -> None:
    text = "— «Um rei!» ele disse, «com coroa»."
    expected = "— «Um rei!» ele disse, «com coroa»."  # two quoted spans: not the clear case
    assert normalize_translation(SPEECH, text, dialogue="dashes") == expected
    assert quotes(text, dialogue="dashes") == "— “Um rei!” ele disse, “com coroa”."
    clear = normalize_translation(
        SPEECH, "— «Um rei!» ele disse.", dialogue="dashes", target_language="pt-BR"
    )
    assert clear == "— Um rei! — ele disse."


@pytest.mark.parametrize(
    "text",
    [
        "«Ele disse „não“ ontem»",
        '"Sim," disse ele, "e não."',
        "⟦1⟧«Sim»⟦/1⟧ ⟦2/⟧ « Será ? »",
        "e assim terminou.»",
    ],
)
def test_the_conversion_is_idempotent_and_keeps_every_placeholder(text: str) -> None:
    once = quotes(text)

    assert quotes(once) == once
    placeholders = [(t.kind, t.n) for t in tokenize(text)[0] if t.kind != "text"]
    assert placeholders == [(t.kind, t.n) for t in tokenize(once)[0] if t.kind != "text"]


def test_json_debris_keeps_its_quotation_marks_for_the_artifacts_check() -> None:
    text = 'Foi um grande sucesso. {"text": "x"}'
    assert quotes(text) == text
