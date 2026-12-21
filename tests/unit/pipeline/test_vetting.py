"""Glossary vetting against the book's own text."""

# ruff: noqa: RUF001 (Cyrillic book text)

from __future__ import annotations

from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.vetting import vet_entries
from openbooktranslation.qa.language import Detection

RUSSIAN = [
    "Иван сказал, что le phenix de la famille вернулся домой.",
    "Потом le phenix de la famille ушёл.",
    "Старый замок стоял на холме. Иван любил замок.",
    "Иван смотрел на замок и на шлем. Шлем лежал на столе, а шлем висел на стене.",
]
GERMAN = [
    "Die Mutter sah ihn an. Seine Mutter schwieg.",
    "Der Vater kam spät. Er sprach mit dem Vater nicht.",
    "Anna ging zur Burg. Die Burg war alt, und die Burg lag hoch.",
    "Der Helm lag da. Ein Helm ist schwer.",
]


def entry(term: str, translation: str, kind: str | None = "name", **extra: str) -> GlossaryEntry:
    return GlossaryEntry.model_validate(
        {"term": term, "translation": translation, "kind": kind, "source": "analyze", **extra}
    )


def vet(entries: list[GlossaryEntry], texts: list[str], source: str, target: str = "pt-BR"):
    return vet_entries(
        entries, texts, source_language=source, target_language=target, detect=lambda _t, _c: None
    )


def test_a_term_that_never_occurs_is_dropped() -> None:
    title = entry("Смерть Ивана Ильича", "A Morte de Ivan Ilitch")

    kept, dropped = vet([title, entry("Иван", "Ivan")], RUSSIAN, "ru")

    assert [e.term for e in kept] == ["Иван"]
    assert [(e.term, reason) for e, reason in dropped] == [
        ("Смерть Ивана Ильича", "the term does not occur in the book")
    ]


def test_a_term_needs_two_occurrences_but_a_name_does_not() -> None:
    kept, dropped = vet(
        [entry("Burg", "castelo", "term"), entry("Anna", "Ana", "name")],
        ["Anna ging zur Burg."],
        "de",
    )

    assert [e.term for e in kept] == ["Anna"]
    assert [e.term for e, _ in dropped] == ["Burg"]


def test_a_foreign_phrase_in_another_script_stays_as_written() -> None:
    phrase = entry("le phenix de la famille", "o fênix da família", "term", note="A phrase.")

    kept, dropped = vet([phrase], RUSSIAN, "ru")

    assert dropped == []
    assert kept[0].translation == "le phenix de la famille"
    assert kept[0].note.startswith("A phrase.")
    assert "stays as written" in kept[0].note


def test_a_foreign_phrase_in_the_same_script_needs_a_confident_detection() -> None:
    text = ["Er sagte: le phénix de la famille ist da. Le phénix de la famille kam."]
    phrase = entry("le phénix de la famille", "a fênix da família", "term")

    def french(_text: str, _codes: tuple[str, ...]) -> Detection:
        return Detection("fr", "French", 0.97)

    def unsure(_text: str, _codes: tuple[str, ...]) -> Detection:
        return Detection("fr", "French", 0.6)

    def german(_text: str, _codes: tuple[str, ...]) -> Detection:
        return Detection("de", "German", 0.99)

    def run(detect):
        return vet_entries(
            [phrase], text, source_language="de", target_language="pt-BR", detect=detect
        )[0][0]

    assert run(french).translation == "le phénix de la famille"
    assert run(unsure).translation == "a fênix da família"
    assert run(german).translation == "a fênix da família"


def test_detection_is_not_trusted_for_names_or_for_the_target_language() -> None:
    """Between close languages the source itself is misread as the target (Spanish taken
    for Portuguese), and a name of several words has no language: neither stays untranslated
    on a detection alone."""
    text = [
        "En un lugar de la Mancha vivía Amadís de Gaula. Amadís de Gaula y la lanza en "
        "astillero; lanza en astillero."
    ]
    name = entry("Amadís de Gaula", "Amadis de Gaula", "name")
    phrase = entry("lanza en astillero", "lança em cabide", "term")

    def portuguese(_text: str, _codes: tuple[str, ...]) -> Detection:
        return Detection("pt", "Portuguese", 0.99)

    def french(_text: str, _codes: tuple[str, ...]) -> Detection:
        return Detection("fr", "French", 0.99)

    def run(item, detect):
        return vet_entries(
            [item], text, source_language="es", target_language="pt-BR", detect=detect
        )[0][0]

    assert run(phrase, portuguese).translation == "lança em cabide"
    assert run(name, french).translation == "Amadis de Gaula"


def test_kinship_words_tagged_as_names_become_terms_in_lowercase() -> None:
    kept, _ = vet(
        [entry("Mutter", "Mãe"), entry("Vater", "Pai"), entry("Anna", "Ana")], GERMAN, "de"
    )

    by_term = {e.term: e for e in kept}
    assert (by_term["Mutter"].kind, by_term["Mutter"].translation) == ("term", "mãe")
    assert (by_term["Vater"].kind, by_term["Vater"].translation) == ("term", "pai")
    assert (by_term["Anna"].kind, by_term["Anna"].translation) == ("name", "Ana")


def test_a_term_is_lowercased_unless_the_source_capitalizes_it_mid_sentence() -> None:
    kept, _ = vet([entry("замок", "Castelo", "term"), entry("шлем", "Elmo", "term")], RUSSIAN, "ru")

    assert [e.translation for e in kept] == ["castelo", "elmo"]

    texts = ["He saw the Dragon. Then the Dragon left, and a Dragon came back."]
    kept, _ = vet([entry("Dragon", "Dragão", "term")], texts, "en")
    assert kept[0].translation == "Dragão"


def test_german_terms_are_lowercased_unless_the_target_is_german() -> None:
    kept, _ = vet([entry("Burg", "Castelo", "term")], GERMAN, "de")
    assert kept[0].translation == "castelo"

    kept, _ = vet([entry("Burg", "Burg", "term")], GERMAN, "de", target="de")
    assert kept[0].translation == "Burg"


def test_names_and_places_are_never_lowercased_and_acronyms_stay() -> None:
    kept, _ = vet(
        [entry("Anna", "Ana"), entry("Burg", "Castelo", "place"), entry("Helm", "OTAN", "term")],
        [*GERMAN, "Der Helm. Ein Helm."],
        "de",
    )

    assert [e.translation for e in kept] == ["Ana", "Castelo", "OTAN"]


def test_a_legitimate_name_is_untouched() -> None:
    original = entry("Иван", "Ivan", note="The hero.")

    kept, dropped = vet([original], RUSSIAN, "ru")

    assert kept == [original]
    assert dropped == []


def test_a_name_after_articles_in_french_and_elision() -> None:
    texts = ["Il aime la mère. Sa mère dort. Il voit la mère. Elle appelle Marie."]

    kept, _ = vet([entry("Mère", "Mãe"), entry("Marie", "Maria")], texts, "fr")

    assert [(e.kind, e.translation) for e in kept] == [("term", "mãe"), ("name", "Maria")]


def test_the_real_detector_is_used_by_default_for_long_phrases() -> None:
    # Without lingua installed the detection is skipped; with it, German text stays German.
    text = ["Er sagte, dass die Familie des Königs heute kommt. Die Familie des Königs kam."]
    phrase = entry("die Familie des Königs", "a família do rei", "term")

    kept, _ = vet_entries([phrase], text, source_language="de", target_language="pt-BR")

    assert kept[0].translation == "a família do rei"
