"""QA check: leftover JSON, code fences and markup."""

# ruff: noqa: RUF001 (Cyrillic book text)

from __future__ import annotations

import pytest

from openbooktranslation.qa import QAContext, QAInput
from openbooktranslation.qa.artifacts import check_artifacts

CONTEXT = QAContext(target_language="pt-BR", source_language="en")


def item(translation: str, source: str = "He opened the door and looked outside.") -> QAInput:
    return QAInput(block_id="0003-00001", source=source, translation=translation)


def test_clean_translation_passes() -> None:
    assert check_artifacts(item("Ele abriu a porta e olhou para fora."), CONTEXT) == []


@pytest.mark.parametrize(
    ("translation", "label"),
    [
        ('{"id": "0003-00001", "text": "Ele abriu a porta."}', "JSON"),
        ('"text": "Ele abriu a porta."', "JSON"),
        ('{"translations": []}', "JSON"),
        ('Ele abriu a porta."}, {', "JSON"),
        ('Ele abriu a porta." }, { e saiu.', "JSON"),
        ("```\nEle abriu a porta.\n```", "a code fence"),
        ("~~~ Ele abriu a porta.", "a code fence"),
        ("Ele <em>abriu</em> a porta.", "markup tags"),
        ("Ele abriu a porta.<br/>", "markup tags"),
        ('Ele abriu a <span class="x">porta</span>.', "markup tags"),
        ("<P>Ele abriu a porta.</P>", "markup tags"),
        ("Ele abriu a <a href='#n1' epub:type=\"noteref\">porta</a>.", "markup tags"),
        ("Ele abriu a <i >porta</i >.", "markup tags"),
        ("0003-00001: Ele abriu a porta.", "a block id"),
        ("Ele abriu a *porta*.", "markdown emphasis"),
        ("Ele abriu a **porta**.", "markdown emphasis"),
        ("Ele abriu a _porta_.", "markdown emphasis"),
    ],
)
def test_artifacts_are_errors(translation: str, label: str) -> None:
    [finding] = check_artifacts(item(translation), CONTEXT)

    assert finding.check == "artifacts"
    assert finding.severity == "error"
    assert label in finding.message
    assert finding.data["match"]
    assert str(finding.data["match"]) in translation


def test_several_artifacts_are_listed_in_one_finding() -> None:
    [finding] = check_artifacts(item('```json\n{"id": "x"}\n```'), CONTEXT)

    assert finding.message == (
        "The translation contains JSON and a code fence, which the original does not have."
    )
    assert finding.data == {"match": '{"id":'}


def test_a_long_match_is_cut() -> None:
    [finding] = check_artifacts(item('<span class="' + "x" * 200 + '">porta</span>'), CONTEXT)

    assert len(str(finding.data["match"])) == 80


def test_artifacts_also_in_the_source_are_fine() -> None:
    source = 'The config line reads {"id": 3} and the tag <br/> breaks lines.'
    translation = 'A linha diz {"id": 3} e a tag <br/> quebra linhas.'

    assert check_artifacts(item(translation, source=source), CONTEXT) == []


@pytest.mark.parametrize(
    "translation",
    [
        "Ele disse: 2 < 3 e 5 > 4.",
        "Ele abriu a porta (1914-1918).",
        "« Ele abriu a porta », disse.",
        "Ele abriu a ⟦1⟧porta⟦/1⟧.",
    ],
)
def test_ordinary_punctuation_is_not_an_artifact(translation: str) -> None:
    assert check_artifacts(item(translation), CONTEXT) == []


@pytest.mark.parametrize(
    ("source", "translation"),
    [
        # An editor's notes between angle brackets (Tolstoy's drafts, in pre-1918 Russian).
        (
            "Зач.: <на того, кто лежалъ въ гробу.> <Тутъ были и волоса его> Въ гробу лежалъ",
            "Зач.: <Referindo-se àquele que jazia no caixão.> <Aqui estavam também os seus "
            "cabelos> No caixão jazia",
        ),
        ("<какая то крошечная частица простой> Отъ чего же", "<alguma partícula> De que razão"),
        # Prose that starts with a word that is also an element name.
        ("<на его мундирѣ>", "<em seu uniforme>"),
        ("<и съ его руками>", "<a casa dele>"),
        ("<sic>", "<sic>"),
    ],
)
def test_prose_between_angle_brackets_is_not_markup(source: str, translation: str) -> None:
    assert check_artifacts(item(translation, source=source), CONTEXT) == []


def test_markdown_emphasis_is_flagged_only_when_the_source_has_none() -> None:
    translation = "Ele abriu a *porta* com cuidado."

    assert len(check_artifacts(item(translation, source="He opened the door."), CONTEXT)) == 1
    assert check_artifacts(item(translation, source="He opened the *door* gently."), CONTEXT) == []


@pytest.mark.parametrize(
    "translation",
    ["Ele leu snake_case_name no arquivo.", "Ele pagou 2 * 3 * 4 reais.", "a*b*c", "Ele abriu."],
)
def test_text_that_only_looks_like_markdown_passes(translation: str) -> None:
    assert check_artifacts(item(translation), CONTEXT) == []
