"""How long a job's stages ran (``stage_times``): what the translate page shows as the
translation, review and total times. A clock that moves one second per reading makes every run
last a little; pauses and crashes must not count."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

from openbooktranslation.engines.base import TranslationRequest
from openbooktranslation.engines.errors import RateLimited
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import JobStatus
from tests.helpers.engines import JsonEngine

from .conftest import FIXED_NOW, ManagerFactory
from .test_quality_stages import review_answers, set_stages


class Clock:
    """``FIXED_NOW``, then one second later at every reading; :meth:`jump` moves it on."""

    def __init__(self) -> None:
        self.now = FIXED_NOW

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now

    def jump(self, delta: timedelta) -> None:
        self.now += delta


def runs(project: Project) -> list[tuple[str, bool]]:
    """``(stage, ended)`` per recorded run, in order."""
    with closing(sqlite3.connect(project.paths.db)) as conn:
        rows = conn.execute("SELECT stage, ended_at FROM stage_times ORDER BY id").fetchall()
    return [(stage, ended is not None) for stage, ended in rows]


async def test_a_job_records_its_preparation_translation_and_review(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    md_project.repo.clock = Clock()
    set_stages(md_project, review={"enabled": True, "llm_pass": True})
    manager = make_manager(JsonEngine(review_answers))

    await manager.start(md_project)
    record = await manager.wait(md_project)

    assert record is not None
    assert record.status is JobStatus.COMPLETED
    # The title suggestion counts as preparation ("analyze").
    assert runs(md_project) == [("analyze", True), ("translate", True), ("review", True)]
    durations = await md_project.repo.stage_durations()
    assert durations.analyze_ms > 0
    assert durations.translate_ms > 0
    assert durations.review_ms > 0
    assert (durations.current_stage, durations.current_started_at) == (None, None)


async def test_a_pause_ends_the_run_and_its_wait_is_not_counted(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    clock = Clock()
    md_project.repo.clock = clock

    async def limited(call: int, req: TranslationRequest) -> None:
        if call == 2:
            raise RateLimited("limit", retry_after=60)

    manager = make_manager(JsonEngine(review_answers, limited))
    await manager.start(md_project)
    paused = await manager.wait(md_project)
    assert paused is not None
    assert paused.status is JobStatus.PAUSED

    clock.jump(timedelta(hours=3))  # waiting for the usage limit
    await manager.resume(md_project)
    done = await manager.wait(md_project)

    assert done is not None
    assert done.status is JobStatus.COMPLETED
    translate = [run for run in runs(md_project) if run[0] == "translate"]
    assert translate == [("translate", True), ("translate", True)]
    durations = await md_project.repo.stage_durations()
    assert 0 < durations.translate_ms < 60_000


async def test_the_durations_add_up_every_job_and_say_what_runs_now(
    md_project: Project,
) -> None:
    repo = md_project.repo
    clock = Clock()
    repo.clock = clock
    first = await repo.create_job({})
    run = await repo.start_stage(first.id, "translate")
    clock.jump(timedelta(minutes=10))
    await repo.end_stage(run)
    second = await repo.create_job({})
    run = await repo.start_stage(second.id, "translate")
    clock.jump(timedelta(minutes=5))
    await repo.end_stage(run)
    review = await repo.start_stage(second.id, "review")
    started = clock.now

    durations = await repo.stage_durations()

    assert durations.translate_ms == (15 * 60 + 2) * 1000  # each start/end reading adds 1 s
    assert durations.review_ms == 0
    assert durations.current_stage == "review"
    assert durations.current_started_at == started
    assert review > run


async def test_recovery_ends_an_open_run_at_the_last_activity(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    repo = md_project.repo
    clock = Clock()
    repo.clock = clock
    job = await repo.create_job({})
    await repo.start_stage(job.id, "translate")  # FIXED_NOW + 2 s
    clock.jump(timedelta(minutes=5))
    ids = [block.id for block in await repo.blocks(0)]
    await repo.mark_in_progress(ids[:1], job.id)  # FIXED_NOW + 5 min 3 s: the last activity
    clock.jump(timedelta(hours=8))  # the crash, then a restart the next morning

    await make_manager(JsonEngine(review_answers)).recover(md_project)

    durations = await repo.stage_durations()
    assert durations.translate_ms == (5 * 60 + 1) * 1000
    assert durations.current_stage is None
    assert runs(md_project) == [("translate", True)]


async def test_recovery_without_any_activity_ends_the_run_where_it_started(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    repo = md_project.repo
    repo.clock = Clock()
    job = await repo.create_job({})
    await repo.start_stage(job.id, "analyze")

    await make_manager(JsonEngine(review_answers)).recover(md_project)

    assert (await repo.stage_durations()).analyze_ms == 0
    assert runs(md_project) == [("analyze", True)]
