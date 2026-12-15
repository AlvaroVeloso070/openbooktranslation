"""A simplified MQM error model: judged errors, weights and per-1000-word rates.

Categories and weights follow the evaluator brief of the 2026-12-10 evaluation: minor 1, major
5, critical 10 points per error. Rates are per 1000 *source words* (whitespace tokens with at
least one letter, placeholders stripped).
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping, Sequence
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from openbooktranslation.placeholders import strip_placeholders


class Category(StrEnum):
    ACCURACY_MISTRANSLATION = "accuracy_mistranslation"
    ACCURACY_OMISSION = "accuracy_omission"
    ACCURACY_ADDITION = "accuracy_addition"
    ACCURACY_UNTRANSLATED = "accuracy_untranslated"
    FLUENCY = "fluency"
    TERMINOLOGY_NAMES = "terminology_names"
    STYLE_REGISTER = "style_register"
    DIALOGUE_PUNCTUATION = "dialogue_punctuation"
    MARKUP_PLACEHOLDERS = "markup_placeholders"


class Severity(StrEnum):
    MINOR = "minor"
    MAJOR = "major"
    CRITICAL = "critical"


WEIGHTS: Mapping[Severity, int] = {
    Severity.MINOR: 1,
    Severity.MAJOR: 5,
    Severity.CRITICAL: 10,
}

PER = 1000
"""Rates are expressed per this many source words."""


class JudgedError(BaseModel):
    """One error the judge found in one block."""

    model_config = ConfigDict(frozen=True)

    block_id: str = Field(min_length=1)
    category: Category
    severity: Severity
    quote: str
    """The exact offending span of the translation."""
    explanation: str = ""


def source_words(text: str) -> int:
    """Words of a source text: whitespace tokens containing at least one letter, with
    placeholders removed (so dashes, numbers and markers do not count)."""
    return sum(1 for token in strip_placeholders(text).split() if any(c.isalpha() for c in token))


def weighted_points(errors: Iterable[JudgedError]) -> int:
    return sum(WEIGHTS[error.severity] for error in errors)


class Score(BaseModel):
    """Error counts and rates of one translation (or a sum of several)."""

    model_config = ConfigDict(frozen=True)

    words: int = 0
    minor: int = 0
    major: int = 0
    critical: int = 0
    points: int = 0
    by_category: dict[str, int] = Field(default_factory=dict[str, int])

    @property
    def errors(self) -> int:
        return self.minor + self.major + self.critical

    @property
    def errors_per_1000(self) -> float:
        return self.errors * PER / self.words if self.words else 0.0

    @property
    def points_per_1000(self) -> float:
        return self.points * PER / self.words if self.words else 0.0


def score_errors(errors: Sequence[JudgedError], words: int) -> Score:
    """Count ``errors`` over a text of ``words`` source words."""
    by_category: dict[str, int] = {}
    for error in errors:
        by_category[error.category.value] = by_category.get(error.category.value, 0) + 1
    return Score(
        words=words,
        minor=sum(1 for e in errors if e.severity is Severity.MINOR),
        major=sum(1 for e in errors if e.severity is Severity.MAJOR),
        critical=sum(1 for e in errors if e.severity is Severity.CRITICAL),
        points=weighted_points(errors),
        by_category=by_category,
    )


def combine(scores: Iterable[Score]) -> Score:
    """The pooled score of several texts: counts and words add up (so the rates are weighted
    by length, not an average of rates)."""
    total = Score()
    by_category: dict[str, int] = {}
    for score in scores:
        total = Score(
            words=total.words + score.words,
            minor=total.minor + score.minor,
            major=total.major + score.major,
            critical=total.critical + score.critical,
            points=total.points + score.points,
        )
        for name, count in score.by_category.items():
            by_category[name] = by_category.get(name, 0) + count
    return total.model_copy(update={"by_category": by_category})


class Stat(BaseModel):
    """Mean and range of a measure over repeats."""

    model_config = ConfigDict(frozen=True)

    mean: float
    min: float
    max: float
    n: int


def stat(values: Sequence[float]) -> Stat:
    """Mean, minimum and maximum of ``values`` (zeros for no values)."""
    if not values:
        return Stat(mean=0.0, min=0.0, max=0.0, n=0)
    return Stat(mean=statistics.fmean(values), min=min(values), max=max(values), n=len(values))


class ScoreStats(BaseModel):
    """Aggregation of the scores of several repeats of one book (or of the whole set)."""

    model_config = ConfigDict(frozen=True)

    points_per_1000: Stat
    errors_per_1000: Stat
    major: Stat
    critical: Stat
    minor: Stat
    words: int


def aggregate(scores: Sequence[Score]) -> ScoreStats:
    """Mean, min and max over ``scores`` (one per repeat)."""
    return ScoreStats(
        points_per_1000=stat([s.points_per_1000 for s in scores]),
        errors_per_1000=stat([s.errors_per_1000 for s in scores]),
        major=stat([s.major for s in scores]),
        critical=stat([s.critical for s in scores]),
        minor=stat([s.minor for s in scores]),
        words=scores[0].words if scores else 0,
    )


def aggregate_total(by_book: Mapping[str, Mapping[int, Score]]) -> ScoreStats:
    """The whole-set aggregate: for each repeat number, pool the books that have it, then
    take mean and range over the repeats."""
    repeats = sorted({repeat for runs in by_book.values() for repeat in runs})
    pooled = [
        combine(runs[repeat] for runs in by_book.values() if repeat in runs) for repeat in repeats
    ]
    return aggregate(pooled)
