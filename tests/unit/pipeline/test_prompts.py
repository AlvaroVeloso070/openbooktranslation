"""Prompt templates: snapshots and glossary filtering.

Snapshots live in ``snapshots/``. After an intentional template change, regenerate them with
``OBT_UPDATE_SNAPSHOTS=1 uv run pytest tests/unit/pipeline/test_prompts.py`` and review the diff.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from openbooktranslation.pipeline import prompts
from openbooktranslation.pipeline.edits import EDIT_CATEGORIES, EDIT_SEVERITIES
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.prompts import (
    PromptTooLargeError,
    filter_glossary,
    render_analyze_system,
    render_review_system,
    render_translate_system,
)

SNAPSHOTS = Path(__file__).parent / "snapshots"

GLOSSARY = [
    GlossaryEntry(term="Fox", translation="Raposa", note="feminine"),
    GlossaryEntry(term="Hare", translation="Lebre"),
    GlossaryEntry(term="grapes", translation="uvas"),
    GlossaryEntry(term="Aesop", translation="Esopo"),
]
CHUNK = [
    "A hungry ⟦1⟧Fox⟦/1⟧ saw some fine bunches of grapes.",
    "She could not reach them⟦2/⟧.",
]


def assert_snapshot(name: str, text: str) -> None:
    path = SNAPSHOTS / name
    if os.environ.get("OBT_UPDATE_SNAPSHOTS") == "1":
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.is_file(), f"missing snapshot {path}; run with OBT_UPDATE_SNAPSHOTS=1"
    assert text == path.read_text(encoding="utf-8")


def test_snapshot_with_style_and_filtered_glossary() -> None:
    text = render_translate_system(
        source_language="en",
        target_language="pt-BR",
        style_prompt="  Keep the archaic tone; translate idioms naturally.\n",
        glossary=filter_glossary(GLOSSARY, CHUNK),
    )
    assert_snapshot("translate_full.txt", text)
    assert "Keep the archaic tone; translate idioms naturally." in text
    assert "- Fox → Raposa (feminine)" in text
    assert "- grapes → uvas" in text
    assert "Lebre" not in text
    assert "Esopo" not in text


def test_snapshot_minimal() -> None:
    text = render_translate_system(source_language="auto", target_language="de")
    assert_snapshot("translate_minimal.txt", text)
    assert "from its original language into de" in text
    assert "Glossary" not in text
    assert "Style instructions" not in text


@pytest.mark.parametrize("source", ["auto", "en"])
def test_placeholder_rules_and_output_contract_are_always_present(source: str) -> None:
    text = render_translate_system(source_language=source, target_language="ja")
    for fragment in (
        "⟦1⟧…⟦/1⟧",
        "⟦2/⟧",
        "exactly once",
        "never change the placeholder tokens themselves",
        "You may reorder placeholders",
        "JSON only",
        '{"translations": [{"id": "<block id>", "text": "<translation>"}]}',
        "exactly the same ids",
    ):
        assert fragment in text


def test_rendering_is_pure() -> None:
    kwargs = {"source_language": "en", "target_language": "fr", "glossary": GLOSSARY}
    assert render_translate_system(**kwargs) == render_translate_system(**kwargs)


class TestFilterGlossary:
    def test_case_insensitive_whole_words(self) -> None:
        entries = [
            GlossaryEntry(term="cat", translation="gato"),
            GlossaryEntry(term="Wolf", translation="Lobo"),
            GlossaryEntry(term="St. John", translation="São João"),
        ]
        texts = ["The category of WOLF.", "Dear st. john,"]
        assert [e.term for e in filter_glossary(entries, texts)] == ["Wolf", "St. John"]

    def test_placeholders_are_ignored(self) -> None:
        entries = [GlossaryEntry(term="never", translation="nunca")]
        assert filter_glossary(entries, ["He said ⟦1⟧never⟦/1⟧."]) == entries
        assert filter_glossary(entries, ["⟦1/⟧"]) == []

    def test_scripts_without_spaces_match_inside_words(self) -> None:
        entries = [GlossaryEntry(term="東京", translation="Tóquio")]
        assert filter_glossary(entries, ["私は東京に行った。"]) == entries

    def test_keeps_glossary_order(self) -> None:
        assert filter_glossary(GLOSSARY, ["Aesop's Fox and Hare"]) == [
            GLOSSARY[0],
            GLOSSARY[1],
            GLOSSARY[3],
        ]


def test_glossary_is_trimmed_to_keep_the_prompt_small(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(prompts, "MAX_SYSTEM_PROMPT_BYTES", 4000)
    entries = [GlossaryEntry(term=f"term{i}", translation="x" * 50) for i in range(100)]
    text = render_translate_system(source_language="en", target_language="de", glossary=entries)
    assert len(text.encode("utf-8")) <= 4000
    assert "term0 →" in text
    kept = sum(1 for i in range(100) if f"term{i} →" in text)
    assert 0 < kept < 100
    assert f"term{kept - 1} →" in text  # a prefix of the glossary is kept
    assert "glossary entries" in caplog.text


def test_prompt_too_large_even_without_glossary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "MAX_SYSTEM_PROMPT_BYTES", 100)
    with pytest.raises(PromptTooLargeError):
        render_translate_system(source_language="en", target_language="de")


def test_largest_allowed_style_prompt_fits() -> None:
    from openbooktranslation.pipeline.config import MAX_STYLE_PROMPT_CHARS

    text = render_translate_system(
        source_language="en", target_language="de", style_prompt="ü" * MAX_STYLE_PROMPT_CHARS
    )
    assert len(text.encode("utf-8")) < prompts.MAX_SYSTEM_PROMPT_BYTES < 128 * 1024


def test_snapshot_review() -> None:
    """The review pass explains the findings and how to report false alarms."""
    text = render_review_system(
        source_language="en",
        target_language="pt-BR",
        style_notes="Plain fable prose.",
        glossary=filter_glossary(GLOSSARY, CHUNK),
    )
    assert '"false_alarms"' in text
    assert_snapshot("review.txt", text)


def test_snapshot_review_followup() -> None:
    """The follow-up round asks for every finding to be fixed or listed."""
    text = render_review_system(
        source_language="en",
        target_language="pt-BR",
        glossary=filter_glossary(GLOSSARY, CHUNK),
        followup=True,
    )
    assert "second look" in text
    assert "second look" not in render_review_system(source_language="en", target_language="pt-BR")
    assert_snapshot("review_followup.txt", text)


@pytest.mark.parametrize("render", [render_translate_system, render_review_system])
def test_the_dialogue_style_is_required_when_set(render: Callable[..., str]) -> None:
    dashes = render(source_language="en", target_language="pt-BR", dialogue="dashes")
    quotes = render(source_language="en", target_language="pt-BR", dialogue="quotes")
    unset = render(source_language="en", target_language="pt-BR")

    assert "a paragraph that opens with a line spoken aloud opens with an em dash (—)" in dashes
    assert "do not put a spoken line between quotation marks" in dashes
    assert "never write a quotation mark right after the opening dash" in dashes
    assert "quotation marks usual in pt-BR" in quotes
    assert "never open a line of dialogue with a dash" in quotes
    assert "Dialogue:" not in unset


@pytest.mark.parametrize("render", [render_translate_system, render_review_system])
def test_the_dash_rule_is_only_about_spoken_lines(render: Callable[..., str]) -> None:
    """Quotations, letters, thoughts and titles keep their quotation marks (the rule used to
    say "never put dialogue between quotation marks", and models dropped those too)."""
    dashes = render(source_language="en", target_language="pt-BR", dialogue="dashes")
    quotes = render(source_language="en", target_language="pt-BR", dialogue="quotes")

    assert "This rule is only about spoken lines" in dashes
    assert "keeps quotation marks, the ones usual in pt-BR" in dashes
    assert "words quoted inside a speech, a letter or a text someone reads, a thought" in dashes
    assert "has no opening mark in the original, gets none" in dashes
    assert "only about spoken lines" not in quotes


@pytest.mark.parametrize("render", [render_translate_system, render_review_system])
def test_an_original_that_speaks_with_dashes_quotes_thoughts(render: Callable[..., str]) -> None:
    """``source_dialogue``: the original's own quotation marks are then not speech."""
    hint = "The original itself opens spoken lines with a dash"
    base = {"source_language": "ru", "target_language": "pt-BR"}

    assert hint in render(**base, dialogue="dashes", source_dialogue="dashes")
    assert hint not in render(**base, dialogue="dashes", source_dialogue="quotes")
    assert hint not in render(**base, dialogue="dashes")
    assert hint not in render(**base, dialogue="quotes", source_dialogue="dashes")


@pytest.mark.parametrize("render", [render_translate_system, render_review_system])
def test_foreign_passages_and_base_form_renderings(render: Callable[..., str]) -> None:
    text = render(source_language="en", target_language="pt-BR", glossary=GLOSSARY[:1])

    assert "in a language other than its own (a song, a quotation" in text
    assert "they are base forms: inflect them and add the articles or contractions" in text


def test_the_review_lists_untranslated_foreign_passages_as_false_alarms() -> None:
    text = render_review_system(source_language="en", target_language="pt-BR")

    assert 'list an "untranslated" finding about one as a false alarm' in text


def test_the_review_answers_with_checked_span_edits() -> None:
    """E18-3: the reviewer reports real errors as small edits, and the findings are hints."""
    text = render_review_system(
        source_language="en", target_language="pt-BR", glossary=GLOSSARY[:1]
    )

    assert '{"blocks": [{"id": "<block id>", "edits": [{"quote":' in text
    assert "copied character for character" in text
    assert "as short as the error allows, but long enough to occur only once" in text
    assert "A different but equally good wording is not an error: do not report it." in text
    assert "hints from mechanical checks, and they are wrong more often than right" in text
    assert "Never break the agreement of a sentence" in text
    assert "is a preference, not a rule" in text
    assert 'an empty "quote", the category "omission" or "untranslated"' in text
    for name in (*EDIT_CATEGORIES, *EDIT_SEVERITIES):
        assert f'"{name}"' in text
    assert "Every finding must end up either fixed or listed" in text
    assert '"text": "<corrected translation>"' not in text  # no more rewritten paragraphs


def test_the_analysis_leaves_out_what_made_glossaries_harmful() -> None:
    """Rules added after two quality evaluations: foreign phrases are not terms, realia take
    the target language's own word, a rank is listed without its form of address, and the
    style notes never tell the translator to keep a word of the original."""
    text = render_analyze_system(source_language="ru", target_language="pt-BR")

    assert "any phrase the book writes in a language other than its own" in text
    assert "takes the word pt-BR already has for it" in text
    assert "never together with the form of address the characters use for it" in text
    assert "never tell the translator to keep a word of the original as it is" in text
    assert "do not ask for italics or any other formatting" in text
