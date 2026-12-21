"""Aggregate the runs of an evaluation into a Markdown and a JSON report."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

from openbooktranslation.evaluation.judge import SavedJudgement
from openbooktranslation.evaluation.mqm import (
    Score,
    ScoreStats,
    Stat,
    aggregate,
    aggregate_total,
    score_errors,
    stat,
)
from openbooktranslation.evaluation.probes import ProbeResult
from openbooktranslation.evaluation.project_reader import ProjectStats
from openbooktranslation.evaluation.runs import RunFacts, RunInfo


class RunRecord(BaseModel):
    """Everything known about one run; any part may be missing."""

    model_config = ConfigDict(frozen=True)

    sample: str
    repeat: int
    info: RunInfo | None = None
    facts: RunFacts | None = None
    probes: tuple[ProbeResult, ...] | None = None
    judgement: SavedJudgement | None = None

    @property
    def score(self) -> Score | None:
        """The judged score; the denominator is the judged book's source words."""
        if self.judgement is None:
            return None
        return score_errors(self.judgement.result.errors, self.judgement.words)


class ProbeSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int
    passed: Stat
    """Probes passed per run."""
    failing: dict[str, int]
    """Probe id → number of runs it failed in."""


class BookReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    sample: str
    runs: int
    judged_runs: int
    score: ScoreStats | None
    unjudged_blocks: int
    probes: ProbeSummary | None
    stage_seconds: dict[str, Stat]
    output_tokens: Stat | None
    revisions: Stat | None
    failed_blocks: int


class Report(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str
    judge: str | None
    books: tuple[BookReport, ...]
    total: BookReport


def _probe_summary(records: Sequence[RunRecord]) -> ProbeSummary | None:
    with_probes = [r.probes for r in records if r.probes is not None]
    if not with_probes:
        return None
    failing: dict[str, int] = {}
    for results in with_probes:
        for result in results:
            if not result.passed:
                failing[result.probe_id] = failing.get(result.probe_id, 0) + 1
    return ProbeSummary(
        total=max(len(results) for results in with_probes),
        passed=stat([sum(1 for p in results if p.passed) for results in with_probes]),
        failing=dict(sorted(failing.items())),
    )


def _pooled(facts: Sequence[RunFacts]) -> list[RunFacts]:
    """One pseudo-run per repeat number, summing the books (for the whole-set row)."""
    pooled: list[RunFacts] = []
    for repeat in sorted({f.repeat for f in facts}):
        group = [f for f in facts if f.repeat == repeat]
        stages = {name for f in group for name in f.stats.stage_seconds}
        stats = ProjectStats(
            failed=sum(f.stats.failed for f in group),
            stage_seconds={
                n: sum(f.stats.stage_seconds.get(n, 0.0) for f in group) for n in stages
            },
            output_tokens=sum(f.stats.output_tokens for f in group),
            revisions=sum(f.stats.revisions for f in group),
        )
        pooled.append(group[0].model_copy(update={"sample": "TOTAL", "stats": stats}))
    return pooled


def _book_report(sample: str, records: Sequence[RunRecord], *, pool: bool = False) -> BookReport:
    scores = [(r.repeat, s) for r in records if (s := r.score) is not None]
    facts = [r.facts for r in records if r.facts is not None]
    failed = sum(f.stats.failed for f in facts)
    if pool:
        facts = _pooled(facts)
    stages = sorted({name for f in facts for name in f.stats.stage_seconds})
    return BookReport(
        sample=sample,
        runs=len(records),
        judged_runs=len(scores),
        score=aggregate([s for _, s in scores]) if scores else None,
        unjudged_blocks=sum(r.judgement.result.unjudged_blocks for r in records if r.judgement),
        probes=_probe_summary(records),
        stage_seconds={
            name: stat([f.stats.stage_seconds.get(name, 0.0) for f in facts]) for name in stages
        },
        output_tokens=stat([f.stats.output_tokens for f in facts]) if facts else None,
        revisions=stat([f.stats.revisions for f in facts]) if facts else None,
        failed_blocks=failed,
    )


def build_report(records: Sequence[RunRecord], *, label: str = "") -> Report:
    """Per-book and total aggregates over ``records`` (one per run)."""
    samples = sorted({r.sample for r in records})
    books = tuple(_book_report(s, [r for r in records if r.sample == s]) for s in samples)
    total = _book_report("TOTAL", records, pool=True)
    by_book: dict[str, dict[int, Score]] = {}
    for record in records:
        if (score := record.score) is not None:
            by_book.setdefault(record.sample, {})[record.repeat] = score
    if by_book:
        total = total.model_copy(update={"score": aggregate_total(by_book)})
    judges = sorted({f"{r.judgement.judge_model}" for r in records if r.judgement})
    return Report(label=label, judge=", ".join(judges) or None, books=books, total=total)


# ---------------------------------------------------------------- rendering


def _range(value: Stat, digits: int = 1) -> str:
    spread = f"{value.mean:.{digits}f}"
    if value.n > 1:
        spread += f" ({value.min:.{digits}f}-{value.max:.{digits}f})"
    return spread


def _seconds(book: BookReport) -> str:
    if not book.stage_seconds:
        return "n/a"
    return " / ".join(f"{name} {s.mean:.0f}" for name, s in book.stage_seconds.items())


def render_markdown(report: Report) -> str:
    """The report as Markdown: mean (min-max) over repeats."""
    lines = [f"# Quality evaluation{': ' + report.label if report.label else ''}", ""]
    if report.judge:
        lines += [f"Judge: {report.judge}. Cells show the mean, then (min-max) over repeats.", ""]
    lines += [
        "## MQM",
        "",
        "| Book | Runs | Points/1000 | Errors/1000 | Major | Critical | Unjudged blocks |",
        "|---|---|---|---|---|---|---|",
    ]
    for book in (*report.books, report.total):
        if book.score is None:
            lines.append(f"| {book.sample} | {book.runs} | not judged | | | | |")
            continue
        s = book.score
        lines.append(
            f"| {book.sample} | {book.judged_runs}/{book.runs} | {_range(s.points_per_1000)}"
            f" | {_range(s.errors_per_1000)} | {_range(s.major)} | {_range(s.critical)}"
            f" | {book.unjudged_blocks} |"
        )
    lines += [
        "",
        "## Probes",
        "",
        "| Book | Probes passed per run | Failing probes (runs failed) |",
        "|---|---|---|",
    ]
    for book in report.books:
        if book.probes is None:
            lines.append(f"| {book.sample} | not run | |")
            continue
        failing = ", ".join(f"{pid} ({n})" for pid, n in book.probes.failing.items()) or "none"
        lines.append(
            f"| {book.sample} | {_range(book.probes.passed)} of {book.probes.total} | {failing} |"
        )
    lines += [
        "",
        "## Cost",
        "",
        "| Book | Stage seconds (total: sum) | Output tokens | Revisions | Failed |",
        "|---|---|---|---|---|",
    ]
    for book in (*report.books, report.total):
        tokens = "n/a" if book.output_tokens is None else _range(book.output_tokens, 0)
        revisions = "n/a" if book.revisions is None else _range(book.revisions)
        lines.append(
            f"| {book.sample} | {_seconds(book)} | {tokens} | {revisions} | {book.failed_blocks} |"
        )
    return "\n".join(lines) + "\n"
