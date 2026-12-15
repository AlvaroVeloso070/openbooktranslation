"""Report aggregation and rendering."""

from __future__ import annotations

import json

import pytest

from openbooktranslation.evaluation.judge import JudgeResult, SavedJudgement, UnjudgedChunk
from openbooktranslation.evaluation.mqm import Category, JudgedError, Severity
from openbooktranslation.evaluation.probes import ProbeResult
from openbooktranslation.evaluation.project_reader import ProjectStats
from openbooktranslation.evaluation.report import (
    RunRecord,
    build_report,
    render_markdown,
)
from openbooktranslation.evaluation.runs import RunFacts


def judged(sample: str, repeat: int, severities: list[Severity], words: int = 1000) -> RunRecord:
    errors = tuple(
        JudgedError(block_id="b", category=Category.FLUENCY, severity=s, quote="q")
        for s in severities
    )
    return RunRecord(
        sample=sample,
        repeat=repeat,
        judgement=SavedJudgement(
            sample=sample,
            repeat=repeat,
            judge_engine="fake",
            judge_model="judge-1",
            words=words,
            judged_blocks=10,
            result=JudgeResult(
                errors=errors,
                chunks=1,
                unjudged=(UnjudgedChunk(block_ids=("x", "y"), reason="bad"),)
                if repeat == 2
                else (),
            ),
        ),
    )


def facts(sample: str, repeat: int, translate: float, tokens: int, revisions: int) -> RunFacts:
    return RunFacts(
        sample=sample,
        repeat=repeat,
        title=sample,
        source_language="fr",
        target_language="pt-BR",
        source_words=1000,
        stats=ProjectStats(
            stage_seconds={"analyze": 10.0, "translate": translate},
            output_tokens=tokens,
            revisions=revisions,
            failed=1,
        ),
    )


def test_per_book_and_total_aggregation() -> None:
    records = [
        judged("a", 1, [Severity.MAJOR]),
        judged("a", 2, [Severity.MINOR]),
        judged("b", 1, [Severity.CRITICAL]),
        RunRecord(sample="c", repeat=1),
    ]
    report = build_report(records, label="x")
    assert [b.sample for b in report.books] == ["a", "b", "c"]
    a = report.books[0]
    assert a.score is not None
    assert a.score.points_per_1000.mean == pytest.approx(3.0)
    assert (a.score.points_per_1000.min, a.score.points_per_1000.max) == (1.0, 5.0)
    assert a.judged_runs == 2
    assert a.runs == 2
    assert a.unjudged_blocks == 2
    assert report.books[2].score is None
    # repeat 1 pools a and b (15 points / 2000 words), repeat 2 is a alone (1 / 1000).
    assert report.total.score is not None
    assert report.total.score.points_per_1000.max == pytest.approx(7.5)
    assert report.total.score.points_per_1000.min == pytest.approx(1.0)
    assert report.judge == "judge-1"
    assert report.label == "x"


def test_probes_and_cost_summaries() -> None:
    results = (ProbeResult(probe_id="p1", passed=True), ProbeResult(probe_id="p2", passed=False))
    flipped = (ProbeResult(probe_id="p1", passed=False), ProbeResult(probe_id="p2", passed=False))
    records = [
        RunRecord(sample="a", repeat=1, probes=results, facts=facts("a", 1, 100, 1000, 2)),
        RunRecord(sample="a", repeat=2, probes=flipped, facts=facts("a", 2, 120, 1200, 0)),
        RunRecord(sample="b", repeat=1, facts=facts("b", 1, 50, 500, 1)),
    ]
    report = build_report(records)
    a, b = report.books
    assert a.probes is not None
    assert a.probes.total == 2
    assert (a.probes.passed.mean, a.probes.passed.min, a.probes.passed.max) == (0.5, 0.0, 1.0)
    assert a.probes.failing == {"p1": 1, "p2": 2}
    assert b.probes is None
    assert a.stage_seconds["translate"].mean == pytest.approx(110)
    assert a.output_tokens is not None
    assert a.output_tokens.mean == pytest.approx(1100)
    assert a.revisions is not None
    assert a.revisions.max == 2
    assert a.failed_blocks == 2
    # The total row sums the books of each repeat: repeat 1 = 150 s, repeat 2 = 120 s.
    assert report.total.stage_seconds["translate"].max == pytest.approx(150)
    assert report.total.output_tokens is not None
    assert report.total.output_tokens.mean == pytest.approx((1500 + 1200) / 2)
    assert report.total.failed_blocks == 3
    assert report.judge is None


def test_markdown_and_json_render() -> None:
    records = [
        judged("a", 1, [Severity.MAJOR]),
        judged("a", 2, [Severity.MINOR]),
        RunRecord(sample="b", repeat=1, facts=facts("b", 1, 50, 500, 1)),
        RunRecord(
            sample="c",
            repeat=1,
            probes=(ProbeResult(probe_id="ok", passed=True),),
        ),
    ]
    report = build_report(records, label="haiku e1f8dac")
    markdown = render_markdown(report)
    assert markdown.startswith("# Quality evaluation: haiku e1f8dac")
    assert "Judge: judge-1" in markdown
    assert "| a | 2/2 | 3.0 (1.0-5.0) |" in markdown
    assert "| b | 1 | not judged |" in markdown
    assert "| c | 1.0 of 1 | none |" in markdown
    assert "| b | not run | |" in markdown
    assert "analyze 10 / translate 50" in markdown
    assert "| TOTAL |" in markdown
    data = json.loads(report.model_dump_json())
    assert data["total"]["sample"] == "TOTAL"
    assert data["books"][0]["score"]["points_per_1000"]["n"] == 2


def test_an_unlabelled_report_without_a_judge() -> None:
    markdown = render_markdown(build_report([RunRecord(sample="a", repeat=1)]))
    assert markdown.startswith("# Quality evaluation\n")
    assert "Judge:" not in markdown
    assert "n/a" in markdown
