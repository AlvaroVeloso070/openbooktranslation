"""``scripts/quality_eval.py``: the subcommands, with a fake engine and a fake ``obt``."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
import quality_eval
from pydantic import BaseModel

from openbooktranslation.evaluation.runs import RunPaths
from openbooktranslation.storage.project import ProjectStore
from tests.helpers.engines import JsonEngine

MD = "# Titre\n\nUn deux trois quatre.\n\nCinq six sept huit neuf.\n"
PROBES = """\
- id: no-dash
  block_id: "*"
  must_not_match: ['^—']
  note: no dash
- id: title
  block_id: "0000-00000"
  must_match: ['^Título$']
  note: the title
"""


@pytest.fixture
def manifest(tmp_path: Path) -> Path:
    path = tmp_path / "manifest.yaml"
    path.write_text("samples:\n  demo:\n    target: pt-BR\n", encoding="utf-8")
    return path


@pytest.fixture
def probes_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "probes"
    folder.mkdir()
    (folder / "demo.yaml").write_text(PROBES, encoding="utf-8")
    return folder


async def make_run(out: Path, tmp_path: Path, repeat: int, text: str) -> None:
    source = tmp_path / "book.md"
    source.write_text(MD, encoding="utf-8")
    store = ProjectStore(RunPaths(out).data_dir(f"demo.{repeat}"))
    project = await store.create_project(source, "pt-BR")
    blocks = await project.repo.blocks(0)
    job = (await project.repo.create_job({})).id
    await project.repo.mark_in_progress([b.id for b in blocks], job)
    await project.repo.save_translations(
        {blocks[0].id: "Título", blocks[1].id: text, blocks[2].id: "Cinco seis."}, "f", "m", job
    )


async def test_probes_judge_and_report(
    tmp_path: Path,
    manifest: Path,
    probes_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = tmp_path / "out"
    await make_run(out, tmp_path, 1, "Um dois três.")
    await make_run(out, tmp_path, 2, "— Um dois.")
    common = ["--manifest", str(manifest)]

    # probes
    code = await quality_eval.cmd_probes(
        quality_eval.build_parser().parse_args(
            [*common, "probes", "--projects", str(out), "--probes", str(probes_dir)]
        )
    )
    assert code == 0
    printed = capsys.readouterr().out
    assert "demo.1" in printed
    assert "no-dash" in printed
    assert "FAIL" in printed
    assert "1 probe(s) failed" in printed
    saved = json.loads(RunPaths(out).probes("demo.2").read_text(encoding="utf-8"))
    assert [(p["probe_id"], p["passed"]) for p in saved] == [("no-dash", False), ("title", True)]
    assert RunPaths(out).facts("demo.1").is_file()

    # judge, with a fake engine
    calls: list[str] = []

    def respond(system: str, user: str, schema: type[BaseModel]) -> Any:
        calls.append(user)
        first = json.loads(user)["blocks"][0]["id"]
        return {
            "errors": [
                {
                    "block_id": first,
                    "category": "fluency",
                    "severity": "major",
                    "quote": "x",
                    "explanation": "y",
                }
            ]
        }

    monkeypatch.setattr(quality_eval, "create_engine", lambda _id: JsonEngine(respond))
    judge_args = quality_eval.build_parser().parse_args(
        [*common, "judge", "--projects", str(out), "--engine", "fake", "--model", "j"]
    )
    assert await quality_eval.cmd_judge(judge_args) == 0
    assert len(calls) == 2
    judgement = json.loads(RunPaths(out).judgement("demo.1").read_text(encoding="utf-8"))
    assert judgement["judge_model"] == "j"
    assert len(judgement["result"]["errors"]) == 1
    assert judgement["words"] == 10  # Titre + 4 + 5 words
    # A second pass skips what is judged.
    assert await quality_eval.cmd_judge(judge_args) == 0
    assert len(calls) == 2
    assert "already judged" in capsys.readouterr().out

    # report
    assert quality_eval.main(["report", "--out", str(out), "--label", "demo"]) == 0
    markdown = (out / "report.md").read_text(encoding="utf-8")
    assert "# Quality evaluation: demo" in markdown
    assert "| demo | 2/2 | 500.0 (500.0-500.0) |" in markdown
    assert "no-dash (1)" in markdown
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["books"][0]["sample"] == "demo"
    capsys.readouterr()


def test_report_without_runs_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert quality_eval.main(["report", "--out", str(tmp_path)]) == 2
    assert "no runs found" in capsys.readouterr().err


async def test_probes_without_projects_fails(
    tmp_path: Path, manifest: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = quality_eval.build_parser().parse_args(
        ["--manifest", str(manifest), "probes", "--projects", str(tmp_path)]
    )
    assert await quality_eval.cmd_probes(args) == 2
    assert "no projects found" in capsys.readouterr().err


def test_a_malformed_manifest_is_a_clean_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("samples: 3\n", encoding="utf-8")
    assert quality_eval.main(["--manifest", str(bad), "probes", "--projects", str(tmp_path)]) == 2
    assert "error:" in capsys.readouterr().err


FAKE_OBT = """\
import sys
from pathlib import Path
args = sys.argv[1:]
print("fake obt", args)
sys.exit(3 if "--fail" in args else 0)
"""


def run_args(tmp_path: Path, manifest: Path, samples: Path, *extra: str) -> list[str]:
    fake = tmp_path / "fake_obt.py"
    fake.write_text(FAKE_OBT, encoding="utf-8")
    return [
        "--manifest", str(manifest), "run", "--samples", str(samples),
        "--out", str(tmp_path / "out"), "--engine", "fake", "--model", "m",
        "--repeats", "2", "--label", "L", "--obt", f"{sys.executable} {fake}", *extra,
    ]  # fmt: skip


def test_run_records_each_repeat(
    tmp_path: Path, manifest: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "demo.epub").write_bytes(b"x")
    assert quality_eval.main(run_args(tmp_path, manifest, samples)) == 0
    out = RunPaths(tmp_path / "out")
    for repeat in (1, 2):
        info = json.loads(out.info(f"demo.{repeat}").read_text(encoding="utf-8"))
        assert (info["label"], info["engine"], info["returncode"], info["preset"]) == (
            "L", "fake", 0, "quality",
        )  # fmt: skip
        log = out.log(f"demo.{repeat}").read_text(encoding="utf-8")
        assert "--data-dir" in log
        assert "--preset" in log
        assert "pt-BR" in log
    # Finished runs are skipped, unless forced.
    capsys.readouterr()
    assert quality_eval.main(run_args(tmp_path, manifest, samples)) == 0
    assert "already done" in capsys.readouterr().out


def test_run_reports_failures_and_extra_args(tmp_path: Path, manifest: Path) -> None:
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "demo.epub").write_bytes(b"x")
    args = run_args(tmp_path, manifest, samples, "--extra-arg=--fail")
    assert quality_eval.main(args) == 1
    info = json.loads(RunPaths(tmp_path / "out").info("demo.1").read_text(encoding="utf-8"))
    assert info["returncode"] == 3
    assert info["extra_args"] == ["--fail"]


def test_run_needs_the_sample_files(
    tmp_path: Path, manifest: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    samples = tmp_path / "empty"
    samples.mkdir()
    assert quality_eval.main(run_args(tmp_path, manifest, samples)) == 2
    assert "missing sample files" in capsys.readouterr().err
