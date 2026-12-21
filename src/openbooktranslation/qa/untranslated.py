"""Untranslated text: the translation is identical to the source, or in the source language.

- **Identical text:** the plain texts are equal (case and whitespace ignored) and long enough
  to be more than a name or a number.
- **Words left in the original's script:** when the original and the translation are written
  mostly in different scripts (Russian into English), words of the translation in the
  original's script ("дуракъ кислый" in an English paragraph) are flagged, however short the
  rest. Language detection, which judges the whole paragraph, misses them.
- **Language detection:** for translations of at least ``min_detect_chars`` characters, a
  detector built for the source/target pair (``lingua``) scores the text; when it is the
  source language with high confidence, the block is flagged. Shorter texts are skipped:
  detection on a few words is unreliable. The check needs a known source language.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable

from pydantic import JsonValue

from openbooktranslation.qa.base import Finding, QAContext, QAInput, plain_text, primary_subtag
from openbooktranslation.qa.language import PairDetector, detector_for

MIN_IDENTICAL_CHARS = 15
"""Identical texts shorter than this (names, numbers, short titles) are not flagged."""
MIN_CONFIDENCE = 0.75
"""How sure the detector must be that the translation is in the source language."""

MIN_LEFTOVER_LETTERS = 3
"""A word in the original's script counts from this many letters (2 for CJK, kana, Hangul)."""
_DENSE_SCRIPTS = frozenset({"CJK", "HANGUL"})
_JAPANESE = frozenset({"HIRAGANA", "KATAKANA"})
_WORDS = re.compile(r"[^\W\d_]+")

DetectorFactory = Callable[[str, str], PairDetector | None]


def _script(char: str) -> str:
    """The script of a letter, from its Unicode name ("CYRILLIC", "LATIN", "CJK", ...);
    Japanese kana count as CJK, since Japanese mixes them with kanji."""
    script = unicodedata.name(char, "UNKNOWN").split(" ", 1)[0]
    return "CJK" if script in _JAPANESE else script


def main_script(text: str) -> str | None:
    """The script most of the letters of ``text`` are written in (``None``: no letters)."""
    counts = Counter(_script(char) for char in text if char.isalpha())
    return counts.most_common(1)[0][0] if counts else None


def _leftovers(source: str, translation: str) -> list[str]:
    """The words of ``translation`` in the main script of ``source``, when the two are
    written mostly in different scripts."""
    script = main_script(source)
    if script is None or script == main_script(translation):
        return []
    least = 2 if script in _DENSE_SCRIPTS else MIN_LEFTOVER_LETTERS
    words: list[str] = []
    for word in _WORDS.findall(translation):
        letters = Counter(_script(char) for char in word)
        if letters.most_common(1)[0][0] == script and len(word) >= least:
            words.append(word)
    return words


def _has_letters(text: str) -> bool:
    return any(char.isalpha() for char in text)


def check_untranslated(
    item: QAInput, context: QAContext, *, detectors: DetectorFactory = detector_for
) -> list[Finding]:
    source = plain_text(item.source)
    translation = plain_text(item.translation)
    if not _has_letters(source) or not translation:
        return []
    if source.casefold() == translation.casefold():
        if len(source) < MIN_IDENTICAL_CHARS:
            return []
        return [
            Finding(
                block_id=item.block_id,
                check="untranslated",
                severity="warning",
                message="The translation is the same as the original.",
                data={"detected_language": None},
            )
        ]
    leftovers = _leftovers(source, translation)
    if leftovers:
        shown = " ".join(leftovers[:6]) + (" …" if len(leftovers) > 6 else "")
        return [
            Finding(
                block_id=item.block_id,
                check="untranslated",
                severity="warning",
                message=f"Some words are still in the original: \u201c{shown}\u201d.",
                data={"detected_language": None, "leftovers": list[JsonValue](leftovers[:20])},
            )
        ]
    source_language = context.known_source
    if source_language is None or len(translation) < context.min_detect_chars:
        return []
    detector = detectors(source_language, context.target_language)
    if detector is None:
        return []
    detection = detector.detect(translation)
    if (
        detection is None
        or detection.language != primary_subtag(source_language)
        or detection.confidence < MIN_CONFIDENCE
    ):
        return []
    return [
        Finding(
            block_id=item.block_id,
            check="untranslated",
            severity="warning",
            message=f"The translation still reads as {detection.name}, the original language.",
            data={
                "detected_language": detection.language,
                "confidence": round(detection.confidence, 3),
            },
        )
    ]
