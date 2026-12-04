"""The job manager's project lock (two processes, one project) and single-block retranslation.

A second :class:`JobManager` on the same project stands in for a second process: the lock is
per open file, so it conflicts even inside one process.
"""

from __future__ import annotations

import asyncio

import pytest

from openbooktranslation.engines.base import TranslationRequest
from openbooktranslation.engines.errors import EngineUnavailable, RateLimited
from openbooktranslation.pipeline.jobs import (
    BlockEditedError,
    JobAlreadyRunning,
    RetranslateOutcome,
    RetranslateTimeout,
)
from openbooktranslation.storage.errors import ProjectLockedError
from openbooktranslation.storage.lock import ProjectLock
from openbooktranslation.storage.project import Project, ProjectStore
from openbooktranslation.storage.repository import JobStatus, TranslationStatus
from tests.helpers.engines import HookEngine

from .conftest import ManagerFactory, drain

S = TranslationStatus
BOLD = "0000-00001"
PLAIN = "0000-00002"


class Hold:
    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.reached = asyncio.Event()

    async def __call__(self, _call: int, _req: TranslationRequest) -> None:
        self.reached.set()
        await self.release.wait()


# ---------------------------------------------------------------- lock


async def test_a_running_job_locks_the_project_for_other_managers(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    hold = Hold()
    first = make_manager(HookEngine(hold))
    other = make_manager(HookEngine())
    await first.start(md_project)
    await hold.reached.wait()

    with pytest.raises(ProjectLockedError):
        await other.start(md_project)
    with pytest.raises(ProjectLockedError):
        await other.resume(md_project)
    with pytest.raises(ProjectLockedError):
        await other.recover(md_project)
    with pytest.raises(ProjectLockedError):
        await other.retranslate(md_project, [BOLD])
    # Read-only callers just skip the recovery: the live job is not "interrupted".
    assert await other.ensure_recovered(md_project) is False
    assert (await md_project.repo.latest_job()).status is JobStatus.RUNNING  # type: ignore[union-attr]

    hold.release.set()
    record = await first.wait(md_project)
    assert record is not None
    assert record.status is JobStatus.COMPLETED
    # Released when the job ended.
    assert await other.ensure_recovered(md_project) is True
    await other.start(md_project)
    await other.wait(md_project)


async def test_the_lock_is_released_after_a_pause_and_a_failure(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    async def limited(call: int, _req: TranslationRequest) -> None:
        if call == 1:
            raise RateLimited("limit")

    manager = make_manager(HookEngine(limited))
    await manager.start(md_project)
    await manager.wait(md_project)

    with ProjectLock(md_project.paths.lock):
        pass  # free

    async def broken(_call: int, _req: TranslationRequest) -> None:
        raise RuntimeError("bug")

    manager = make_manager(HookEngine(broken))
    await manager.start(md_project)
    record = await manager.wait(md_project)
    assert record is not None
    assert record.status is JobStatus.FAILED
    with ProjectLock(md_project.paths.lock):
        pass


async def test_cancelling_a_paused_job_needs_the_lock(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    async def limited(call: int, _req: TranslationRequest) -> None:
        if call == 1:
            raise RateLimited("limit")

    manager = make_manager(HookEngine(limited))
    await manager.start(md_project)
    await manager.wait(md_project)

    with ProjectLock(md_project.paths.lock), pytest.raises(ProjectLockedError):
        await manager.cancel(md_project)
    record = await manager.cancel(md_project)
    assert record is not None
    assert record.status is JobStatus.CANCELLED


async def test_a_failing_start_releases_the_lock(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    manager = make_manager(HookEngine())
    md_project.paths.pipeline.write_text("version: [", encoding="utf-8")

    with pytest.raises(Exception, match="not valid YAML"):
        await manager.start(md_project)
    with pytest.raises(Exception, match="not valid YAML"):
        await manager.retranslate(md_project, [BOLD])

    with ProjectLock(md_project.paths.lock):
        pass


async def test_a_project_cannot_be_deleted_while_locked(
    md_project: Project, store: ProjectStore
) -> None:
    with ProjectLock(md_project.paths.lock), pytest.raises(ProjectLockedError):
        await store.delete_project(md_project.slug)
    await store.delete_project(md_project.slug)


# ---------------------------------------------------------------- retranslate


async def translated(project: Project, manager_factory: ManagerFactory) -> None:
    manager = manager_factory(HookEngine())
    await manager.start(project)
    await manager.wait(project)


async def test_retranslate_sends_only_the_given_blocks(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    await translated(md_project, make_manager)
    engine = HookEngine(prefix="[v2] ")
    manager = make_manager(engine)

    with manager.bus.subscribe() as events:
        outcome = await manager.retranslate(md_project, [BOLD, PLAIN, BOLD])

    assert [req.block_ids for req in engine.log] == [[BOLD, PLAIN]]
    assert outcome.done == [BOLD, PLAIN]
    assert outcome.failed == []
    assert outcome.error is None
    assert outcome.job.status is JobStatus.COMPLETED
    assert outcome.job.config["blocks"] == [BOLD, PLAIN]
    assert (await md_project.repo.get_translation(BOLD)).text == "[v2] Alpha ⟦1⟧bold⟦/1⟧ word."
    types = [event.type for event in drain(events)]
    assert types[0] == "job.started"
    assert "chunk.completed" in types
    assert types[-1] == "job.completed"
    # wait() reports the retranslation job row.
    assert await manager.wait(md_project) == outcome.job


async def test_retranslate_refuses_edited_blocks_without_force(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    await md_project.repo.edit_translation(PLAIN, "mine")
    engine = HookEngine()
    manager = make_manager(engine)

    with pytest.raises(BlockEditedError) as excinfo:
        await manager.retranslate(md_project, [BOLD, PLAIN])
    assert excinfo.value.block_ids == [PLAIN]
    assert engine.log == []
    assert await md_project.repo.jobs() == []

    outcome = await manager.retranslate(md_project, [PLAIN], force=True)
    assert outcome.done == [PLAIN]


async def test_retranslate_needs_blocks(md_project: Project, make_manager: ManagerFactory) -> None:
    with pytest.raises(ValueError, match="at least one"):
        await make_manager(HookEngine()).retranslate(md_project, [])


async def test_retranslate_while_a_job_runs_is_refused(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    hold = Hold()
    manager = make_manager(HookEngine(hold))
    await manager.start(md_project)

    with pytest.raises(JobAlreadyRunning):
        await manager.retranslate(md_project, [BOLD])

    hold.release.set()
    await manager.wait(md_project)


async def test_a_retranslation_that_times_out_is_failed_and_cleaned_up(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    hold = Hold()
    manager = make_manager(HookEngine(hold))

    with manager.bus.subscribe() as events, pytest.raises(RetranslateTimeout, match=r"0\.01 s"):
        await manager.retranslate(md_project, [BOLD], timeout=0.01)

    [job] = await md_project.repo.jobs()
    assert job.status is JobStatus.FAILED
    assert job.reason == "the retranslation did not finish within 0.01 s"
    assert (await md_project.repo.get_translation(BOLD)).status is S.PENDING
    assert drain(events)[-1].type == "job.failed"
    assert not manager.is_running(md_project)
    with ProjectLock(md_project.paths.lock):
        pass


async def test_an_engine_error_fails_the_block(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    async def down(_call: int, _req: TranslationRequest) -> None:
        raise EngineUnavailable("down")

    outcome = await make_manager(HookEngine(down)).retranslate(md_project, [BOLD])

    assert isinstance(outcome, RetranslateOutcome)
    assert (outcome.failed, outcome.error) == ([BOLD], "down")
    assert outcome.job.status is JobStatus.COMPLETED


async def test_an_unexpected_error_fails_the_job(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    async def bug(_call: int, _req: TranslationRequest) -> None:
        raise RuntimeError("bug")

    manager = make_manager(HookEngine(bug))
    with pytest.raises(RuntimeError, match="bug"):
        await manager.retranslate(md_project, [BOLD])

    [job] = await md_project.repo.jobs()
    assert (job.status, job.reason) == (JobStatus.FAILED, "RuntimeError: bug")
    assert (await md_project.repo.get_translation(BOLD)).status is S.PENDING
