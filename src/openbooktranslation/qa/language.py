"""Language detection with ``lingua`` (the optional ``qa`` extra), restricted to a pair.

The checks only need to tell the source language from the target language, so each detector
is built for those two languages: it is fast to build, small, and much more accurate on short
texts than a detector over every language. Without ``lingua`` installed, or for languages it
does not know, :func:`detector_for` returns ``None`` and the check is skipped.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Protocol

from openbooktranslation.qa.base import primary_subtag

if TYPE_CHECKING:
    from lingua import Language

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Detection:
    language: str
    """Primary subtag of the detected language (``en``)."""
    name: str
    """English name of the language (``English``)."""
    confidence: float


class PairDetector(Protocol):
    def detect(self, text: str) -> Detection | None: ...


class _LinguaPairDetector:
    def __init__(self, languages: dict[str, Language]) -> None:
        from lingua import LanguageDetectorBuilder

        self._codes = {language: code for code, language in languages.items()}
        self._detector = LanguageDetectorBuilder.from_languages(*languages.values()).build()

    def detect(self, text: str) -> Detection | None:
        values = self._detector.compute_language_confidence_values(text)
        if not values:  # pragma: no cover - lingua always scores its languages
            return None
        best = values[0]
        return Detection(
            language=self._codes[best.language],
            name=best.language.name.title(),
            confidence=best.value,
        )


def lingua_available() -> bool:
    """Whether the optional ``lingua`` package is installed."""
    try:
        import lingua  # noqa: F401  # pyright: ignore[reportUnusedImport]
    except ImportError:
        return False
    return True


def _lingua_language(code: str) -> Language | None:
    from lingua import IsoCode639_1, IsoCode639_3, Language

    try:
        if len(code) == 2:
            return Language.from_iso_code_639_1(IsoCode639_1.from_str(code))
        return Language.from_iso_code_639_3(IsoCode639_3.from_str(code))
    except ValueError:
        return None


@cache
def _detector(source: str, target: str) -> PairDetector | None:
    if not lingua_available():
        logger.info("lingua is not installed: the language check is skipped (install the qa extra)")
        return None
    languages: dict[str, Language] = {}
    for code in (source, target):
        language = _lingua_language(code)
        if language is None:
            logger.info("language detection does not support %r; the check is skipped", code)
            return None
        languages[code] = language
    return _LinguaPairDetector(languages)


def detector_for(source_language: str, target_language: str) -> PairDetector | None:
    """A detector that tells ``source_language`` from ``target_language`` (cached per pair),
    or ``None`` when that is not possible (same language, unsupported, no ``lingua``)."""
    source, target = primary_subtag(source_language), primary_subtag(target_language)
    if source == target:
        return None
    return _detector(source, target)


@cache
def _multi_detector(codes: tuple[str, ...]) -> PairDetector | None:
    if not lingua_available():
        return None
    languages: dict[str, Language] = {}
    for code in codes:
        language = _lingua_language(code)
        if language is not None:
            languages[code] = language
    if len(languages) < 2:
        return None
    return _LinguaPairDetector(languages)


def detect_among(text: str, codes: tuple[str, ...]) -> Detection | None:
    """The language of ``text`` among those of ``codes`` (primary subtags that ``lingua``
    knows; the others are ignored), or ``None`` without ``lingua`` or with fewer than two
    usable languages. ``codes`` should be sorted, so that detectors are cached."""
    detector = _multi_detector(tuple(dict.fromkeys(primary_subtag(code) for code in codes)))
    return None if detector is None else detector.detect(text)
