"""QA check: untranslated text (identical text and language detection)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from openbooktranslation.qa import QAContext, QAInput
from openbooktranslation.qa import language as language_module
from openbooktranslation.qa.language import Detection, detector_for, lingua_available
from openbooktranslation.qa.untranslated import MIN_IDENTICAL_CHARS, check_untranslated

ENGLISH = "Once upon a time there was a fox who lived at the edge of a very old forest."
PORTUGUESE = "Era uma vez uma raposa que vivia na beira de uma floresta muito antiga."
CONTEXT = QAContext(target_language="pt-BR", source_language="en", min_detect_chars=40)


def item(translation: str, source: str = ENGLISH) -> QAInput:
    return QAInput(block_id="0002-00003", source=source, translation=translation)


@pytest.fixture(autouse=True)
def _fresh_detectors() -> Iterator[None]:
    language_module._detector.cache_clear()
    yield
    language_module._detector.cache_clear()


class StubDetector:
    def __init__(self, detection: Detection | None) -> None:
        self.detection = detection
        self.texts: list[str] = []

    def detect(self, text: str) -> Detection | None:
        self.texts.append(text)
        return self.detection


# ---------------------------------------------------------------- identical text


def test_identical_translation_is_flagged() -> None:
    [finding] = check_untranslated(item(ENGLISH), CONTEXT)

    assert finding.check == "untranslated"
    assert finding.severity == "warning"
    assert finding.message == "The translation is the same as the original."
    assert finding.data == {"detected_language": None}


def test_identical_ignores_case_whitespace_and_placeholders() -> None:
    source = "⟦1⟧Once upon a time⟦/1⟧ there was a fox."
    translation = "⟦1⟧once upon a  time⟦/1⟧\nthere was a fox."

    assert check_untranslated(item(translation, source=source), CONTEXT)


def test_short_identical_text_is_not_flagged() -> None:
    name = "A" * (MIN_IDENTICAL_CHARS - 1)

    assert check_untranslated(item(name, source=name), CONTEXT) == []


def test_sources_without_letters_are_skipped() -> None:
    assert (
        check_untranslated(item("1914 — 1918 — 1939", source="1914 — 1918 — 1939"), CONTEXT) == []
    )


def test_empty_translation_is_left_to_other_checks() -> None:
    assert check_untranslated(item(""), CONTEXT) == []


# ---------------------------------------------------------------- language detection


def test_real_detector_flags_text_left_in_the_source_language() -> None:
    [finding] = check_untranslated(item("[pt-BR] " + ENGLISH), CONTEXT)

    assert finding.message == "The translation still reads as English, the original language."
    assert finding.data["detected_language"] == "en"
    assert 0.75 <= float(str(finding.data["confidence"])) <= 1


def test_real_detector_accepts_a_translation() -> None:
    assert check_untranslated(item(PORTUGUESE), CONTEXT) == []


def test_detection_is_skipped_below_the_minimum_length() -> None:
    stub = StubDetector(Detection("en", "English", 1.0))
    short = "[pt-BR] It was a fox, really."  # shorter than min_detect_chars

    assert check_untranslated(item(short), CONTEXT, detectors=lambda s, t: stub) == []
    assert stub.texts == []


def test_detection_uses_the_configured_minimum_length() -> None:
    stub = StubDetector(Detection("en", "English", 1.0))
    text = "[pt-BR] It was a fox, really."
    lenient = QAContext(target_language="pt-BR", source_language="en", min_detect_chars=10)

    assert check_untranslated(item(text), lenient, detectors=lambda s, t: stub)
    assert stub.texts == [text]


def test_detection_needs_a_known_source_language() -> None:
    stub = StubDetector(Detection("en", "English", 1.0))
    unknown = QAContext(target_language="pt-BR", source_language="auto")

    assert (
        check_untranslated(item("[pt-BR] " + ENGLISH), unknown, detectors=lambda s, t: stub) == []
    )
    assert stub.texts == []


@pytest.mark.parametrize(
    "detection",
    [
        None,
        Detection("pt", "Portuguese", 0.99),
        Detection("en", "English", 0.6),
    ],
)
def test_no_finding_unless_confidently_the_source_language(detection: Detection | None) -> None:
    stub = StubDetector(detection)

    assert (
        check_untranslated(item("[pt-BR] " + ENGLISH), CONTEXT, detectors=lambda s, t: stub) == []
    )


def test_no_detector_means_no_language_finding() -> None:
    assert (
        check_untranslated(item("[pt-BR] " + ENGLISH), CONTEXT, detectors=lambda s, t: None) == []
    )


# ---------------------------------------------------------------- detectors


def test_detector_for_the_same_language_is_none() -> None:
    assert detector_for("en-US", "en-GB") is None


def test_detector_for_an_unsupported_language_is_none() -> None:
    assert detector_for("en", "tlh") is None
    assert detector_for("xx", "pt") is None


def test_detector_for_three_letter_codes() -> None:
    detector = detector_for("eng", "por")

    assert detector is not None
    detection = detector.detect(PORTUGUESE)
    assert detection is not None
    assert detection.language == "por"


def test_detectors_are_cached_per_pair() -> None:
    assert detector_for("en", "pt-BR") is detector_for("en-US", "pt")


def test_without_lingua_detection_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(language_module, "lingua_available", lambda: False)

    assert detector_for("en", "pt") is None
    assert check_untranslated(item("[pt-BR] " + ENGLISH), CONTEXT) == []


def test_lingua_is_installed_in_the_dev_environment() -> None:
    assert lingua_available()


# ---------------------------------------------------------------- leftover words

RUSSIAN = "Прасковья Федоровна сказала ему: дурак кислый. И он схватился за голову."


def test_words_left_in_the_originals_script_are_flagged() -> None:
    translation = "Praskovya Fedorovna said to him: — дуракъ кислый. And he held his head."
    context = QAContext(target_language="en-US", source_language="auto")

    [finding] = check_untranslated(item(translation, source=RUSSIAN), context)

    assert finding.check == "untranslated"
    assert finding.message == "Some words are still in the original: “дуракъ кислый”."
    assert finding.data == {"detected_language": None, "leftovers": ["дуракъ", "кислый"]}


def test_many_leftovers_are_shortened_in_the_message() -> None:
    words = " ".join(["слово"] * 8)
    translation = f"A long English sentence with plenty of words around them, {words}, and more."

    [finding] = check_untranslated(item(translation, source=RUSSIAN), CONTEXT)

    assert finding.message.endswith("слово слово …”.")
    assert len(finding.data["leftovers"]) == 8  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("source", "translation"),
    [
        # A letter or two (a name's initial, a placeholder around an old letter): not words.
        (RUSSIAN, "Praskovya Ѳedorovna said to him: you sour fool. И. P. held his head."),
        # The same script on both sides: language detection's job, not this one's.
        (ENGLISH, PORTUGUESE),
        # The whole paragraph left untranslated: the same main script.
        (RUSSIAN, RUSSIAN + " ."),
        # No letters in the original.
        ("1887", "1887 \u0433."),
    ],
)
def test_no_leftover_words(source: str, translation: str) -> None:
    context = QAContext(target_language="en-US", source_language="auto")

    assert check_untranslated(item(translation, source=source), context) == []


def test_two_kanji_left_in_a_translation_count_as_a_word() -> None:
    source = "東京に行った。とても楽しかった。"
    translation = "I went to 東京. It was great fun."
    context = QAContext(target_language="en", source_language="ja")

    [finding] = check_untranslated(item(translation, source=source), context)

    assert finding.data["leftovers"] == ["東京"]
