"""A block-level snapshot of a finished project, read through the storage layer.

The project is read from a temporary copy brought up to the current schema, so a project made
by an older version (a baseline run) can be read too. The project itself is never written to.
"""

from __future__ import annotations

import asyncio
import sqlite3
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from openbooktranslation.evaluation.mqm import source_words
from openbooktranslation.storage.db import open_db
from openbooktranslation.storage.repository import Repository


class SnapshotBlock(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source: str
    translation: str
    """The current text of a ``done`` or ``edited`` block."""


class ProjectStats(BaseModel):
    """What the run cost and how the quality stages behaved."""

    model_config = ConfigDict(frozen=True)

    blocks: int = 0
    translated: int = 0
    failed: int = 0
    stage_seconds: dict[str, float] = Field(default_factory=dict[str, float])
    usage_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    revisions: int = 0
    blocks_revised: int = 0
    findings: int = 0
    """Open (not dismissed) QA findings at the end."""
    findings_by_check: dict[str, int] = Field(default_factory=dict[str, int])


class ProjectSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    slug: str
    title: str
    source_language: str | None
    target_language: str
    source_words: int
    """Words of the whole book's source, translated or not."""
    blocks: tuple[SnapshotBlock, ...]
    stats: ProjectStats

    @property
    def translations(self) -> dict[str, str]:
        return {block.id: block.translation for block in self.blocks}


async def read_project(project_dir: Path) -> ProjectSnapshot:
    """Read the project in ``project_dir`` (the folder holding ``project.sqlite``)."""
    db = project_dir / "project.sqlite"
    if not db.is_file():
        raise FileNotFoundError(f"no project.sqlite in {project_dir}")
    # Read a migrated copy: a project made by an older version (a baseline) lacks the newer
    # columns, and the project itself must never be written to.
    with tempfile.TemporaryDirectory(prefix="obt-eval-") as scratch:
        copy = Path(scratch) / "project.sqlite"
        await asyncio.to_thread(_migrated_copy, db, copy)
        return await _read(Repository(copy))


def _migrated_copy(db: Path, copy: Path) -> None:
    source = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        target = sqlite3.connect(copy)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()
    open_db(copy).close()


async def _read(repo: Repository) -> ProjectSnapshot:
    info = await repo.project_info()
    translated = await repo.translated_blocks()
    words = 0
    total_blocks = 0
    for document in await repo.documents():
        for block in await repo.blocks(document.idx):
            words += source_words(block.source)
            total_blocks += 1
    progress = (await repo.progress()).overall
    durations = await repo.stage_durations()
    usage = await repo.usage_summary()
    revisions = await repo.revisions_for([block.id for block in translated])
    findings = await repo.finding_summary()
    stats = ProjectStats(
        blocks=total_blocks,
        translated=progress.done + progress.edited,
        failed=progress.failed,
        stage_seconds={
            "analyze": durations.analyze_ms / 1000,
            "translate": durations.translate_ms / 1000,
            "review": durations.review_ms / 1000,
        },
        usage_calls=usage.calls,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        revisions=sum(len(records) for records in revisions.values()),
        blocks_revised=len(revisions),
        findings=findings.total,
        findings_by_check=findings.by_check,
    )
    return ProjectSnapshot(
        slug=info.slug,
        title=info.title,
        source_language=info.source_language or info.book_language,
        target_language=info.target_language,
        source_words=words,
        blocks=tuple(
            SnapshotBlock(id=b.id, source=b.source, translation=b.translation or "")
            for b in translated
        ),
        stats=stats,
    )
