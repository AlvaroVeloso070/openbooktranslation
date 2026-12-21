"""MQM arithmetic and aggregation."""

from __future__ import annotations

import pytest

from openbooktranslation.evaluation.mqm import (
    Category,
    JudgedError,
    Score,
    Severity,
    aggregate,
    aggregate_total,
    combine,
    score_errors,
    source_words,
    stat,
    weighted_points,
)


def err(severity: Severity, category: Category = Category.FLUENCY, block: str = "b") -> JudgedError:
    return JudgedError(block_id=block, category=category, severity=severity, quote="q")


def test_source_words_counts_tokens_with_a_letter_and_drops_placeholders() -> None:
    assert source_words("— Olá, mundo 123 — ⟦1⟧bom⟦/1⟧ dia ⟦2/⟧") == 4
    assert source_words("") == 0
    assert source_words("Привет мир") == 2
    assert source_words("1999 ... !!") == 0


def test_weights_and_counts() -> None:
    errors = [
        err(Severity.MINOR),
        err(Severity.MINOR, Category.ACCURACY_OMISSION),
        err(Severity.MAJOR),
        err(Severity.CRITICAL),
    ]
    assert weighted_points(errors) == 1 + 1 + 5 + 10
    score = score_errors(errors, 2000)
    assert (score.minor, score.major, score.critical, score.errors) == (2, 1, 1, 4)
    assert score.points == 17
    assert score.points_per_1000 == pytest.approx(8.5)
    assert score.errors_per_1000 == pytest.approx(2.0)
    assert score.by_category == {"fluency": 3, "accuracy_omission": 1}


def test_no_words_gives_zero_rates() -> None:
    score = score_errors([err(Severity.MAJOR)], 0)
    assert score.points_per_1000 == 0.0
    assert score.errors_per_1000 == 0.0
    assert Score().errors == 0


def test_combine_pools_counts_not_rates() -> None:
    a = score_errors([err(Severity.MAJOR)], 1000)  # 5.0 / 1000
    b = score_errors([err(Severity.MINOR, Category.ACCURACY_ADDITION)], 3000)  # 0.33 / 1000
    pooled = combine([a, b])
    assert pooled.words == 4000
    assert pooled.points == 6
    assert pooled.points_per_1000 == pytest.approx(1.5)
    assert pooled.by_category == {"fluency": 1, "accuracy_addition": 1}
    assert combine([]) == Score()


def test_stat_and_aggregate() -> None:
    assert stat([]).n == 0
    s = stat([2.0, 4.0, 9.0])
    assert (s.mean, s.min, s.max, s.n) == (5.0, 2.0, 9.0, 3)
    scores = [
        score_errors([err(Severity.MAJOR)], 1000),
        score_errors([err(Severity.MINOR), err(Severity.MINOR)], 1000),
    ]
    stats = aggregate(scores)
    assert stats.points_per_1000.mean == pytest.approx(3.5)
    assert (stats.points_per_1000.min, stats.points_per_1000.max) == (2.0, 5.0)
    assert stats.errors_per_1000.mean == pytest.approx(1.5)
    assert stats.major.max == 1
    assert stats.minor.max == 2
    assert stats.critical.max == 0
    assert stats.words == 1000
    assert aggregate([]).words == 0


def test_aggregate_total_pools_books_per_repeat() -> None:
    by_book = {
        "a": {
            1: score_errors([err(Severity.MAJOR)], 1000),
            2: score_errors([], 1000),
        },
        "b": {
            1: score_errors([err(Severity.MINOR)], 1000),
            2: score_errors([err(Severity.CRITICAL)], 1000),
        },
    }
    total = aggregate_total(by_book)
    # repeat 1: 6 points / 2000 words = 3.0; repeat 2: 10 / 2000 = 5.0
    assert total.points_per_1000.mean == pytest.approx(4.0)
    assert (total.points_per_1000.min, total.points_per_1000.max) == (3.0, 5.0)
    assert total.points_per_1000.n == 2


def test_a_judged_error_validates_category_and_severity() -> None:
    with pytest.raises(ValueError, match="category"):
        JudgedError.model_validate(
            {"block_id": "b", "category": "nope", "severity": "minor", "quote": "q"}
        )
    with pytest.raises(ValueError, match="severity"):
        JudgedError.model_validate(
            {"block_id": "b", "category": "fluency", "severity": "huge", "quote": "q"}
        )
