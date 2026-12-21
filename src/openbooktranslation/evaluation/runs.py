"""Layout of an evaluation output folder, command building and project discovery.

``--out DIR`` holds, per run (a sample and a repeat number, named ``<sample>.<repeat>``)::

    data/<run>/            an isolated ``--data-dir`` with the project of that run
    logs/<run>.log         the output of ``obt translate``
    runs/<run>.json        :class:`RunInfo`
    facts/<run>.json       :class:`RunFacts` (read from the project)
    probes/<run>.json      the probe results
    judgements/<run>.json  :class:`~openbooktranslation.evaluation.judge.SavedJudgement`
    report.md, report.json
"""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from openbooktranslation.evaluation.probes import Manifest
from openbooktranslation.evaluation.project_reader import ProjectSnapshot, ProjectStats

DEFAULT_OBT = "uv run obt"
_RUN_NAME = re.compile(r"^(?P<sample>.+)\.(?P<repeat>\d+)$")


def run_name(sample: str, repeat: int) -> str:
    return f"{sample}.{repeat}"


def parse_run_name(name: str) -> tuple[str, int] | None:
    """``("ivan_ilich_ru", 2)`` for ``"ivan_ilich_ru.2"``, else ``None``."""
    match = _RUN_NAME.match(name)
    return None if match is None else (match["sample"], int(match["repeat"]))


class RunInfo(BaseModel):
    """How one run was made (written by ``quality_eval run``)."""

    model_config = ConfigDict(frozen=True)

    sample: str
    repeat: int
    label: str
    engine: str
    model: str
    preset: str
    target: str
    returncode: int | None = None
    wall_seconds: float | None = None
    commit: str | None = None
    extra_args: tuple[str, ...] = ()


class RunFacts(BaseModel):
    """What the report needs to know about a finished project."""

    model_config = ConfigDict(frozen=True)

    sample: str
    repeat: int
    title: str
    source_language: str | None
    target_language: str
    source_words: int
    stats: ProjectStats


def facts_from_snapshot(sample: str, repeat: int, snapshot: ProjectSnapshot) -> RunFacts:
    return RunFacts(
        sample=sample,
        repeat=repeat,
        title=snapshot.title,
        source_language=snapshot.source_language,
        target_language=snapshot.target_language,
        source_words=snapshot.source_words,
        stats=snapshot.stats,
    )


@dataclass(frozen=True)
class RunPaths:
    """Where the files of each run live under an output folder."""

    out: Path

    def data_dir(self, name: str) -> Path:
        return self.out / "data" / name

    def log(self, name: str) -> Path:
        return self.out / "logs" / f"{name}.log"

    def info(self, name: str) -> Path:
        return self.out / "runs" / f"{name}.json"

    def facts(self, name: str) -> Path:
        return self.out / "facts" / f"{name}.json"

    def probes(self, name: str) -> Path:
        return self.out / "probes" / f"{name}.json"

    def judgement(self, name: str) -> Path:
        return self.out / "judgements" / f"{name}.json"

    def output_book(self, name: str, target: str) -> Path:
        return self.out / "output" / f"{name}.{target}.epub"


def split_command(command: str, *, posix: bool | None = None) -> list[str]:
    """Split a command line such as ``--obt`` into its words.

    POSIX rules (the default outside Windows) treat a backslash as an escape, which would
    eat the separators of a Windows path, so on Windows the line is split with the
    non-POSIX rules and the quotes around a word are removed.
    """
    if posix is None:
        posix = os.name != "nt"
    if posix:
        return shlex.split(command)
    words = shlex.split(command, posix=False)
    return [w[1:-1] if len(w) >= 2 and w[0] == w[-1] == '"' else w for w in words]


def build_translate_command(
    *,
    obt: str,
    data_dir: Path,
    book: Path,
    target: str,
    engine: str,
    model: str,
    preset: str,
    out: Path,
    extra_args: Sequence[str] = (),
) -> list[str]:
    """The ``obt translate`` command of one run (``--data-dir`` is a global option)."""
    return [
        *split_command(obt),
        "--data-dir",
        str(data_dir),
        "translate",
        str(book),
        "--to",
        target,
        "--preset",
        preset,
        "--engine",
        engine,
        "--model",
        model,
        "--out",
        str(out),
        *extra_args,
    ]


@dataclass(frozen=True)
class ProjectRef:
    """A project folder and the sample and repeat it belongs to."""

    sample: str
    repeat: int
    path: Path

    @property
    def name(self) -> str:
        return run_name(self.sample, self.repeat)


class DiscoveryError(ValueError):
    """Two projects claim the same run."""


def discover_projects(root: Path, manifest: Manifest) -> list[ProjectRef]:
    """Every project (a folder with ``project.sqlite``) under ``root``, with its sample.

    A project belongs to the sample named by an enclosing ``<sample>.<repeat>`` folder, or,
    failing that, whose manifest ``slug`` is the project folder's name (repeat 1). Projects
    that match no sample are skipped.
    """
    by_slug = {spec.slug: name for name, spec in manifest.samples.items() if spec.slug}
    refs: dict[str, ProjectRef] = {}
    for database in sorted(root.rglob("project.sqlite")):
        project = database.parent
        ref: ProjectRef | None = None
        for ancestor in [project, *project.parents]:
            parsed = parse_run_name(ancestor.name)
            if parsed is not None and parsed[0] in manifest.samples:
                ref = ProjectRef(parsed[0], parsed[1], project)
                break
            if ancestor == root:
                break
        if ref is None and project.name in by_slug:
            ref = ProjectRef(by_slug[project.name], 1, project)
        if ref is None:
            continue
        if ref.name in refs:
            raise DiscoveryError(
                f"{ref.name}: more than one project ({refs[ref.name].path}, {project})"
            )
        refs[ref.name] = ref
    return sorted(refs.values(), key=lambda r: (r.sample, r.repeat))
