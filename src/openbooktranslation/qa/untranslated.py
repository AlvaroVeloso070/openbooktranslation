"""Untranslated text: the translation is identical to the source, or in the source language.

- **Identical text:** the plain texts are equal (case and whitespace ignored) and long enough
  to be more than a name or a number.
- **Language detection:** for translations of at least ``min_detect_chars`` characters, a
  detector built for the source/target pair (``lingua``) scores the text; when it is the
  source language with high confidence, the block is flagged. Shorter texts are skipped:
  detection on a few words is unreliable. The check needs a known source language.
"""

from __future__ import annotations

from collections.abc import Callable

from openbooktranslation.qa.base import Finding, QAContext, QAInput, plain_text, primary_subtag
from openbooktranslation.qa.language import PairDetector, detector_for

MIN_IDENTICAL_CHARS = 15
"""Identical texts shorter than this (names, numbers, short titles) are not flagged."""
MIN_CONFIDENCE = 0.75
"""How sure the detector must be that the translation is in the source language."""

DetectorFactory = Callable[[str, str], PairDetector | None]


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
