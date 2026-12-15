"""Span edits (E18-3): applying them, the guards, and lenient parsing."""

from __future__ import annotations

from typing import Any

import pytest

from openbooktranslation.model import InlineSpan
from openbooktranslation.pipeline.edits import (
    EditGuard,
    SpanEdit,
    apply_edits,
    count_occurrences,
    parse_edits,
    source_words_brought_back,
    words,
)
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.qa import QAContext


def edit(quote: str, fix: str, category: str = "grammar", **extra: Any) -> SpanEdit:
    return SpanEdit.model_validate({"quote": quote, "fix": fix, "category": category, **extra})


# ---------------------------------------------------------------- apply_edits


def test_no_edits_leave_the_text_alone() -> None:
    assert apply_edits("O gato dorme.", []) == ("O gato dorme.", [], [])


def test_a_quote_that_occurs_once_is_replaced() -> None:
    fix = edit("dorme", "dormia")

    text, applied, rejected = apply_edits("O gato dorme.", [fix])

    assert (text, applied, rejected) == ("O gato dormia.", [fix], [])


def test_a_quote_that_occurs_nowhere_is_refused() -> None:
    missing = edit("cão", "gato")

    assert apply_edits("O gato dorme.", [missing]) == (
        "O gato dorme.",
        [],
        [(missing, "not_found")],
    )


def test_a_quote_that_occurs_twice_is_refused() -> None:
    twice = edit("o", "um")

    text, applied, rejected = apply_edits("o gato e o rato", [twice])

    assert (text, applied, rejected) == ("o gato e o rato", [], [(twice, "ambiguous")])


def test_overlapping_occurrences_count_as_two() -> None:
    assert count_occurrences("aaa", "aa") == 2
    assert count_occurrences("abc", "b") == 1
    assert count_occurrences("abc", "x") == 0
    assert apply_edits("aaa", [edit("aa", "b")]).rejected[0][1] == "ambiguous"


def test_edits_apply_in_order_on_the_text_left_by_the_ones_before() -> None:
    first = edit("gato", "cão")
    # Quotes the text as the first edit left it: found.
    second = edit("cão dorme", "cão late")
    # Quotes the original text, which the first edit changed: no longer there.
    stale = edit("gato dorme", "gato ronca")

    text, applied, rejected = apply_edits("O gato dorme.", [first, second, stale])

    assert text == "O cão late."
    assert applied == [first, second]
    assert rejected == [(stale, "not_found")]


def test_the_order_decides_which_of_two_edits_of_one_span_applies() -> None:
    a, b = edit("gato", "cão"), edit("gato", "rato")

    assert apply_edits("O gato.", [a, b]) == ("O cão.", [a], [(b, "not_found")])
    assert apply_edits("O gato.", [b, a]) == ("O rato.", [b], [(a, "not_found")])


def test_an_edit_that_would_make_an_ambiguous_quote_unique_works_in_order() -> None:
    # "o" is ambiguous at first; once the first "o gato" became "um gato", it occurs once.
    text, applied, _ = apply_edits(
        "o gato e o rato", [edit("o gato", "um gato"), edit(" o ", " um ")]
    )

    assert text == "um gato e um rato"
    assert len(applied) == 2


@pytest.mark.parametrize("quote", ["dorme", "  dorme ", ""])
def test_a_fix_equal_to_its_quote_changes_nothing(quote: str) -> None:
    same = edit(quote, quote)

    expected = "no_quote" if not quote.strip() else "no_change"
    assert apply_edits("O gato dorme.", [same]).rejected == [(same, expected)]


def test_an_empty_quote_is_refused() -> None:
    request = edit("", "O gato dorme.", category="omission")

    assert apply_edits("", [request]).rejected == [(request, "no_quote")]
    assert apply_edits("O gato.", [edit("   ", "x")]).rejected[0][1] == "no_quote"


def test_only_whitespace_at_the_ends_of_a_quote_is_tolerated() -> None:
    # The exact quote is tried first: its spaces are part of the span.
    assert apply_edits("O gato  dorme.", [edit(" dorme", "")]).text == "O gato ."
    # Not found as is: tried without the surrounding whitespace (the fix too).
    assert apply_edits("O gato dorme.", [edit(" gato\n", " cão ")]).text == "O cão dorme."
    # Nothing fuzzier: case, inner spaces and punctuation must match.
    assert apply_edits("O gato dorme.", [edit("Gato", "cão")]).rejected[0][1] == "not_found"
    assert apply_edits("O gato dorme.", [edit("gato  dorme", "x")]).rejected[0][1] == "not_found"
    assert apply_edits("O gato, dorme.", [edit("gato dorme", "x")]).rejected[0][1] == "not_found"


def test_a_guard_refuses_an_edit_on_its_own() -> None:
    calls: list[tuple[str, str]] = []

    def guard(before: str, after: str, change: SpanEdit) -> Any:
        calls.append((before, after))
        return "new_finding" if "!" in after else None

    loud, quiet = edit("dorme", "dorme!"), edit("gato", "cão")
    text, applied, rejected = apply_edits("O gato dorme.", [loud, quiet], guard)

    assert text == "O cão dorme."
    assert (applied, rejected) == ([quiet], [(loud, "new_finding")])
    # Each edit is checked against the text as it stands before it.
    assert calls == [("O gato dorme.", "O gato dorme!."), ("O gato dorme.", "O cão dorme.")]


# ---------------------------------------------------------------- words of the original


def test_words_are_letters_only_at_least_four_and_case_folded() -> None:
    assert words("O Sucesso, ⟦1⟧grande⟦/1⟧ de 2024 e cão!") == {"sucesso", "grande"}


def test_a_word_of_the_original_the_translation_did_not_have_is_brought_back() -> None:
    source = "Fue un gran suceso."
    assert source_words_brought_back("Foi um grande sucesso.", edit("sucesso", "suceso"), source)
    # Already in the translation before the edit: not brought back.
    assert not source_words_brought_back(
        "O suceso foi um sucesso.", edit("sucesso", "suceso"), source
    )
    # Part of the quote: the edit only moves it.
    assert not source_words_brought_back(
        "Foi um grande suceso.", edit("grande suceso", "suceso grande"), source
    )
    # Allowed: a word of a glossary rendering.
    assert not source_words_brought_back(
        "Foi um grande sucesso.", edit("sucesso", "suceso"), source, {"suceso"}
    )
    # Short words and another script never count.
    assert not source_words_brought_back("Foi um ato.", edit("ato", "un ato"), source)
    assert not source_words_brought_back("Это успех.", edit("успех", "успех большой"), source)


# ---------------------------------------------------------------- EditGuard


CONTEXT = QAContext(target_language="pt-BR", source_language="es")
BOLD = [InlineSpan(n=1, tag="b")]


def guard(source: str, spans: list[InlineSpan] | None = None, **kwargs: Any) -> EditGuard:
    return EditGuard(
        source=source, spans=spans or [], context=kwargs.pop("context", CONTEXT), **kwargs
    )


def test_the_guard_refuses_broken_placeholders() -> None:
    check = guard("Un ⟦1⟧gran⟦/1⟧ suceso.", BOLD)
    drop = edit("⟦1⟧grande⟦/1⟧ sucesso", "grande sucesso")
    keep = edit("⟦1⟧grande⟦/1⟧", "⟦1⟧enorme⟦/1⟧")

    result = apply_edits("Um ⟦1⟧grande⟦/1⟧ sucesso.", [drop, keep], check)

    assert result.text == "Um ⟦1⟧enorme⟦/1⟧ sucesso."
    assert result.rejected == [(drop, "placeholders")]


def test_the_guard_puts_back_an_invisible_page_marker_before_checking() -> None:
    marker = InlineSpan(n=1, tag="a", void=True)
    check = guard("Un gran ⟦1/⟧suceso.", [marker])
    fix = edit("grande ⟦1/⟧sucesso", "enorme sucesso")

    result = apply_edits("Um grande ⟦1/⟧sucesso.", [fix], check)

    assert result.applied == [fix]
    assert "⟦1/⟧" in check.finish(result.text)


def test_the_guard_refuses_a_word_of_the_original_brought_back() -> None:
    check = guard("Fue un gran suceso.")
    back = edit("sucesso", "suceso")

    assert apply_edits("Foi um grande sucesso.", [back], check).rejected == [(back, "source_word")]


def test_the_guard_allows_the_words_of_the_blocks_glossary_renderings() -> None:
    entries = [GlossaryEntry(term="Suceso", translation="Suceso")]
    check = guard("Fue un gran Suceso.", allowed_words=frozenset(words(entries[0].translation)))
    name = edit("sucesso", "Suceso")

    assert apply_edits("Foi um grande sucesso.", [name], check).applied == [name]


def test_the_guard_refuses_an_edit_that_adds_a_finding() -> None:
    check = guard("It was a great success.", context=QAContext(target_language="pt-BR"))
    debris = edit("sucesso.", 'sucesso. {"text": "x"}')
    fine = edit("grande", "enorme")

    result = apply_edits("Foi um grande sucesso.", [debris, fine], check)

    assert result.rejected == [(debris, "new_finding")]
    assert result.applied == [fine]


def test_a_finding_already_there_does_not_refuse_an_edit() -> None:
    check = guard("It was a great success.", context=QAContext(target_language="pt-BR"))
    text = 'Foi um grande sucesso. {"text": "x"}'
    assert "artifacts" in check.checks(text)

    assert apply_edits(text, [edit("grande", "enorme")], check).applied


def test_an_edit_that_clears_a_finding_is_applied() -> None:
    entries = [GlossaryEntry(term="Fox", translation="Raposa", kind="name")]
    context = QAContext(target_language="pt-BR", glossary=entries)
    check = guard("The Fox ran.", context=context)
    fix = edit("Fox", "Raposa", category="terminology")

    result = apply_edits("A Fox correu.", [fix], check)

    assert result.text == "A Raposa correu."
    assert check.checks("A Fox correu.") == {"glossary"}
    assert check.checks(result.text) == frozenset()


def test_the_guard_checks_the_text_as_it_would_be_saved() -> None:
    check = guard("Hello.", dialogue="dashes")
    # Markdown emphasis the original does not have is removed before saving.
    assert check.finish("Olá *mundo*.") == "Olá mundo."


# ---------------------------------------------------------------- parsing


def test_an_edit_is_lenient_about_case_severity_and_reason() -> None:
    parsed = SpanEdit.model_validate(
        {"quote": "a", "fix": "b", "category": " Grammar ", "severity": "huge", "reason": None}
    )
    assert (parsed.category, parsed.severity, parsed.reason) == ("grammar", "minor", "")
    long = SpanEdit.model_validate(
        {"quote": "a", "fix": "b", "category": "omission", "severity": "MAJOR", "reason": "x" * 900}
    )
    assert (long.severity, len(long.reason)) == ("major", 500)


def test_invalid_edits_are_dropped_one_by_one() -> None:
    kept = parse_edits(
        [
            {"quote": "a", "fix": "b", "category": "grammar"},
            {"quote": "a", "fix": "b", "category": "style"},  # unknown category
            {"quote": "a", "category": "grammar"},  # a quote without a fix
            {"quote": "", "category": "omission", "reason": "a sentence is missing"},
            {"category": "untranslated"},  # no quote: a request to translate again
            "not an edit",
            {"quote": "a", "fix": "b"},  # no category
        ]
    )

    assert isinstance(kept, list)
    assert [(e.quote, e.category) for e in kept] == [  # type: ignore[union-attr]
        ("a", "grammar"),
        ("", "omission"),
        ("", "untranslated"),
    ]
    assert parse_edits("nope") == "nope"
