"""Translation-quality evaluation harness (E18-0). Opt-in: real engines, real tokens.

Usage::

    uv run python scripts/quality_eval.py run --samples DIR --out DIR --engine ID --model M
    uv run python scripts/quality_eval.py probes --projects DIR
    uv run python scripts/quality_eval.py judge --projects DIR --engine anthropic-api \\
        --model claude-opus-5-5
    uv run python scripts/quality_eval.py report --out DIR

``run`` translates every sample (``<samples>/<name>.epub``, languages from
``scripts/quality_samples/manifest.yaml``) ``--repeats`` times into an isolated ``--data-dir`` per
run under ``--out``. ``probes``, ``judge`` and ``report`` work on the projects found under a
folder (the ``--out`` of ``run``, or any folder holding projects: see
``openbooktranslation.evaluation.runs``). The logic lives in ``openbooktranslation.evaluation``;
this file only does the I/O. See ``docs/testing.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from pydantic import BaseModel

from openbooktranslation.engines.base import Effort
from openbooktranslation.engines.registry import create_engine
from openbooktranslation.evaluation.judge import (
    DEFAULT_CHUNK_CHARS,
    DEFAULT_CONCURRENCY,
    JudgeBlock,
    SavedJudgement,
    judge_blocks,
)
from openbooktranslation.evaluation.probes import (
    Manifest,
    ProbeFileError,
    ProbeResult,
    evaluate_probes,
    load_manifest,
    load_probes,
)
from openbooktranslation.evaluation.project_reader import ProjectSnapshot, read_project
from openbooktranslation.evaluation.report import (
    RunRecord,
    build_report,
    render_markdown,
)
from openbooktranslation.evaluation.runs import (
    DEFAULT_OBT,
    DiscoveryError,
    ProjectRef,
    RunFacts,
    RunInfo,
    RunPaths,
    build_translate_command,
    discover_projects,
    facts_from_snapshot,
    parse_run_name,
    run_name,
)

REPO = Path(__file__).resolve().parent.parent
SAMPLES_DIR = Path(__file__).resolve().parent / "quality_samples"
DEFAULT_MANIFEST = SAMPLES_DIR / "manifest.yaml"
DEFAULT_PROBES = SAMPLES_DIR / "probes"


def _write(path: Path, model: BaseModel | Sequence[BaseModel]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(model, BaseModel):
        text = model.model_dump_json(indent=2)
    else:
        text = "[" + ",".join(item.model_dump_json() for item in model) + "]"
    path.write_text(text, encoding="utf-8")


def _git_commit() -> str | None:
    try:
        done = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 - a developer tool
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    return done.stdout.strip() or None


def _only(names: str | None) -> set[str] | None:
    return None if not names else {n.strip() for n in names.split(",") if n.strip()}


# ---------------------------------------------------------------- run


async def _run_one(
    args: argparse.Namespace,
    manifest: Manifest,
    paths: RunPaths,
    sample: str,
    repeat: int,
    semaphore: asyncio.Semaphore,
) -> int:
    name = run_name(sample, repeat)
    spec = manifest.samples[sample]
    book = Path(args.samples) / f"{sample}.epub"
    async with semaphore:
        if paths.info(name).is_file() and not args.force:
            print(f"skip {name}: already done (use --force)")
            return 0
        command = build_translate_command(
            obt=args.obt,
            data_dir=paths.data_dir(name),
            book=book,
            target=spec.target,
            engine=args.engine,
            model=args.model,
            preset=args.preset,
            out=paths.output_book(name, spec.target),
            extra_args=args.extra_arg,
        )
        paths.log(name).parent.mkdir(parents=True, exist_ok=True)
        paths.output_book(name, spec.target).parent.mkdir(parents=True, exist_ok=True)
        print(f"start {name}: {' '.join(command)}")
        started = time.monotonic()
        with paths.log(name).open("w", encoding="utf-8") as log:
            log.write(f"=== {name} -> {spec.target} ({_git_commit()})\n")
            log.flush()
            process = await asyncio.create_subprocess_exec(
                *command, cwd=REPO, stdout=log, stderr=subprocess.STDOUT
            )
            code = await process.wait()
        wall = time.monotonic() - started
        _write(
            paths.info(name),
            RunInfo(
                sample=sample,
                repeat=repeat,
                label=args.label,
                engine=args.engine,
                model=args.model,
                preset=args.preset,
                target=spec.target,
                returncode=code,
                wall_seconds=round(wall, 1),
                commit=_git_commit(),
                extra_args=tuple(args.extra_arg),
            ),
        )
        print(f"done  {name}: exit={code} wall={wall:.0f}s")
        for ref in discover_projects(paths.data_dir(name), manifest):
            _write(
                paths.facts(name), facts_from_snapshot(sample, repeat, await read_project(ref.path))
            )
        return code


async def cmd_run(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    wanted = _only(args.only)
    samples = [s for s in manifest.samples if wanted is None or s in wanted]
    missing = [s for s in samples if not (Path(args.samples) / f"{s}.epub").is_file()]
    if missing:
        print(f"missing sample files in {args.samples}: {missing}", file=sys.stderr)
        return 2
    paths = RunPaths(Path(args.out))
    semaphore = asyncio.Semaphore(args.concurrency)
    codes = await asyncio.gather(
        *(
            _run_one(args, manifest, paths, sample, repeat, semaphore)
            for repeat in range(1, args.repeats + 1)
            for sample in samples
        )
    )
    return 1 if any(codes) else 0


# ---------------------------------------------------------------- probes


def _refs(args: argparse.Namespace, manifest: Manifest) -> list[ProjectRef]:
    wanted = _only(args.only)
    return [
        ref
        for ref in discover_projects(Path(args.projects), manifest)
        if wanted is None or ref.sample in wanted
    ]


def _out(args: argparse.Namespace) -> RunPaths:
    return RunPaths(Path(args.out or args.projects))


async def cmd_probes(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    paths = _out(args)
    refs = _refs(args, manifest)
    if not refs:
        print(f"no projects found under {args.projects}", file=sys.stderr)
        return 2
    failed = 0
    for ref in refs:
        snapshot = await read_project(ref.path)
        _write(paths.facts(ref.name), facts_from_snapshot(ref.sample, ref.repeat, snapshot))
        probe_file = Path(args.probes) / f"{ref.sample}.yaml"
        results: list[ProbeResult] = (
            evaluate_probes(load_probes(probe_file), snapshot.translations)
            if probe_file.is_file()
            else []
        )
        _write(paths.probes(ref.name), results)
        for result in results:
            mark = "pass" if result.passed else "FAIL"
            print(f"{ref.name:24} {result.probe_id:40} {mark}")
            for failure in result.failures[:3]:
                print(f"    {failure}")
            failed += not result.passed
    print(f"{failed} probe(s) failed")
    return 0


# ---------------------------------------------------------------- judge


async def _judge_one(
    args: argparse.Namespace,
    paths: RunPaths,
    ref: ProjectRef,
    snapshot: ProjectSnapshot,
    semaphore: asyncio.Semaphore,
) -> None:
    engine = create_engine(args.engine)
    blocks = [
        JudgeBlock(id=b.id, source=b.source, translation=b.translation) for b in snapshot.blocks
    ]

    def progress(done: int, total: int) -> None:
        print(f"  {ref.name}: chunk {done}/{total}")

    async with semaphore:
        result = await judge_blocks(
            engine,
            blocks,
            source_language=snapshot.source_language or "the source language",
            target_language=snapshot.target_language,
            model=args.model,
            effort=cast("Effort | None", args.effort),
            concurrency=args.concurrency,
            max_chars=args.chunk_chars,
            progress=progress,
        )
    _write(
        paths.judgement(ref.name),
        SavedJudgement(
            sample=ref.sample,
            repeat=ref.repeat,
            judge_engine=args.engine,
            judge_model=args.model,
            words=snapshot.source_words,
            judged_blocks=len(blocks),
            result=result,
        ),
    )
    print(
        f"{ref.name}: {len(result.errors)} errors, {result.unjudged_blocks} unjudged blocks"
        f" ({len(result.unjudged)} of {result.chunks} chunks)"
    )


async def cmd_judge(args: argparse.Namespace) -> int:
    manifest = load_manifest(Path(args.manifest))
    paths = _out(args)
    refs = _refs(args, manifest)
    if not refs:
        print(f"no projects found under {args.projects}", file=sys.stderr)
        return 2
    semaphore = asyncio.Semaphore(args.book_concurrency)
    tasks: list[asyncio.Task[None]] = []
    for ref in refs:
        if paths.judgement(ref.name).is_file() and not args.force:
            print(f"skip {ref.name}: already judged (use --force)")
            continue
        snapshot = await read_project(ref.path)
        _write(paths.facts(ref.name), facts_from_snapshot(ref.sample, ref.repeat, snapshot))
        tasks.append(asyncio.create_task(_judge_one(args, paths, ref, snapshot, semaphore)))
    await asyncio.gather(*tasks)
    return 0


# ---------------------------------------------------------------- report


def _load[M: BaseModel](model: type[M], path: Path) -> M | None:
    return model.model_validate_json(path.read_text(encoding="utf-8")) if path.is_file() else None


def collect_records(out: Path) -> list[RunRecord]:
    """The :class:`RunRecord` of every run that left a file under ``out``."""
    paths = RunPaths(out)
    names: set[str] = set()
    for folder in ("runs", "facts", "probes", "judgements"):
        names |= {p.stem for p in (out / folder).glob("*.json")}
    records: list[RunRecord] = []
    for name in sorted(names):
        parsed = parse_run_name(name)
        if parsed is None:
            continue
        probes_file = paths.probes(name)
        probes = (
            tuple(
                ProbeResult.model_validate(item)
                for item in json.loads(probes_file.read_text(encoding="utf-8"))
            )
            if probes_file.is_file()
            else None
        )
        records.append(
            RunRecord(
                sample=parsed[0],
                repeat=parsed[1],
                info=_load(RunInfo, paths.info(name)),
                facts=_load(RunFacts, paths.facts(name)),
                probes=probes,
                judgement=_load(SavedJudgement, paths.judgement(name)),
            )
        )
    return records


def cmd_report(args: argparse.Namespace) -> int:
    out = Path(args.out)
    records = collect_records(out)
    if not records:
        print(f"no runs found under {out}", file=sys.stderr)
        return 2
    label = args.label or next((r.info.label for r in records if r.info and r.info.label), "")
    report = build_report(records, label=label)
    markdown = render_markdown(report)
    (out / "report.md").write_text(markdown, encoding="utf-8")
    (out / "report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    print(markdown)
    return 0


# ---------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Translation-quality evaluation harness.")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help="samples manifest")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="translate the samples with `obt translate`")
    run.add_argument("--samples", required=True, help="folder with <sample>.epub files")
    run.add_argument("--out", required=True)
    run.add_argument("--engine", required=True)
    run.add_argument("--model", required=True)
    run.add_argument("--preset", default="quality")
    run.add_argument("--repeats", type=int, default=1)
    run.add_argument("--label", default="")
    run.add_argument("--concurrency", type=int, default=2, help="runs in parallel")
    run.add_argument("--only", help="comma-separated sample names")
    run.add_argument("--obt", default=DEFAULT_OBT, help="how to start obt (default: uv run obt)")
    run.add_argument(
        "--extra-arg",
        action="append",
        default=[],
        help="extra argument for `obt translate` (repeatable; write --extra-arg=--flag)",
    )
    run.add_argument("--force", action="store_true", help="redo runs that already finished")

    for name, help_text in (("probes", "evaluate probes"), ("judge", "judge with an LLM")):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--projects", required=True, help="folder to search for projects")
        sub.add_argument("--out", help="where to write results (default: --projects)")
        sub.add_argument("--only", help="comma-separated sample names")
        if name == "probes":
            sub.add_argument("--probes", default=str(DEFAULT_PROBES))
        else:
            sub.add_argument("--engine", default="anthropic-api")
            sub.add_argument("--model", default="claude-opus-5-5")
            sub.add_argument("--effort", choices=["low", "medium", "high"])
            sub.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
            sub.add_argument("--book-concurrency", type=int, default=1)
            sub.add_argument("--chunk-chars", type=int, default=DEFAULT_CHUNK_CHARS)
            sub.add_argument("--force", action="store_true")

    report = commands.add_parser("report", help="aggregate runs into report.md / report.json")
    report.add_argument("--out", required=True)
    report.add_argument("--label", default="")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _dispatch(args)
    except (ProbeFileError, DiscoveryError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def _dispatch(args: argparse.Namespace) -> int:
    match args.command:
        case "run":
            return asyncio.run(cmd_run(args))
        case "probes":
            return asyncio.run(cmd_probes(args))
        case "judge":
            return asyncio.run(cmd_judge(args))
        case _:
            return cmd_report(args)


if __name__ == "__main__":
    sys.exit(main())
