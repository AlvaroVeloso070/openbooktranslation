"""The job manager: pause on rate limits and auth, resume, cancel, crash recovery."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from openbooktranslation.engines.anthropic_api import AnthropicApiEngine
from openbooktranslation.engines.base import TranslationRequest
from openbooktranslation.engines.codex_cli import CodexCliEngine
from openbooktranslation.engines.errors import AuthRequired, RateLimited
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.gemini_cli import GeminiCliEngine
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.jobs import (
    JobManager,
    JobNotRunning,
    JobSpec,
    default_engine_factory,
    settings_engine_factory,
)
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import JobStatus, StatusCounts, TranslationStatus
from tests.helpers.engines import HookEngine

from .conftest import FIXED_NOW, ManagerFactory, configure, drain, wait_for_event

S = TranslationStatus


async def statuses(project: Project) -> dict[str, TranslationStatus]:
    return {r.block_id: r.status for r in await project.repo.translation_records()}


def done_ids(snapshot: dict[str, TranslationStatus]) -> set[str]:
    return {block_id for block_id, status in snapshot.items() if status is S.DONE}


# ---------------------------------------------------------------- rate limits


async def test_rate_limit_pauses_and_resume_never_resends_completed_blocks(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    async def limited(call: int, req: TranslationRequest) -> None:
        if call == 4:
            raise RateLimited("usage limit reached", retry_after=60)

    first = HookEngine(limited)
    manager = make_manager(first)
    with manager.bus.subscribe() as sub:
        job = await manager.start(epub_project)
        record = await manager.wait(epub_project)
        events = drain(sub)

    assert record is not None
    assert record.id == job.id
    assert record.status is JobStatus.PAUSED
    assert record.reason == "rate_limited"
    assert record.resume_after == FIXED_NOW + timedelta(seconds=60)
    assert record.finished_at is None
    paused = events[-1]
    assert paused.type == "job.paused"
    assert paused.data["reason"] == "rate_limited"
    assert paused.data["resume_after"] == (FIXED_NOW + timedelta(seconds=60)).isoformat()
    assert paused.data["message"] == "usage limit reached"

    before = await statuses(epub_project)
    completed_before = done_ids(before)
    assert completed_before == {block.id for req in first.log[:3] for block in req.blocks}
    # The chunk that hit the limit went back to pending; nothing is left in progress.
    assert S.IN_PROGRESS not in before.values()
    assert all(before[block.id] is S.PENDING for block in first.log[3].blocks)

    second = HookEngine()
    resumed_manager = make_manager(second)
    with resumed_manager.bus.subscribe() as sub:
        resumed = await resumed_manager.resume(epub_project)
        final = await resumed_manager.wait(epub_project)
        resume_events = drain(sub)

    assert resumed.id == job.id
    assert final is not None
    assert final.status is JobStatus.COMPLETED
    assert final.reason is None
    assert final.resume_after is None
    assert resume_events[0].type == "job.resumed"
    assert resume_events[-1].type == "job.completed"
    resent = set(second.sent_ids())
    assert not resent & completed_before
    assert resent | completed_before == set(before)
    assert (await epub_project.repo.progress()).overall == StatusCounts(done=25)
    assert len(await epub_project.repo.jobs()) == 1


async def test_rate_limit_lets_in_flight_chunks_finish(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    configure(epub_project, chunk_tokens=60, concurrency=2)
    release = asyncio.Event()

    async def hook(call: int, req: TranslationRequest) -> None:
        if call == 1:
            await asyncio.wait_for(release.wait(), 10)
        elif call == 2:
            release.set()
            raise RateLimited(retry_after=None)

    engine = HookEngine(hook)
    manager = make_manager(engine)
    await manager.start(epub_project)
    record = await manager.wait(epub_project)

    assert record is not None
    assert record.status is JobStatus.PAUSED
    assert record.resume_after is None
    assert len(engine.log) == 2  # nothing new was dispatched after the limit
    after = await statuses(epub_project)
    assert all(after[b.id] is S.DONE for b in engine.log[0].blocks)
    assert all(after[b.id] is S.PENDING for b in engine.log[1].blocks)


async def test_auto_resume_waits_until_resume_after_with_a_fake_clock(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async def hook(call: int, req: TranslationRequest) -> None:
        if call == 2:
            raise RateLimited(retry_after=90)

    engine = HookEngine(hook)
    manager = make_manager(engine, auto_resume=True, sleep=fake_sleep)
    with manager.bus.subscribe() as sub:
        job = await manager.start(epub_project)
        await wait_for_event(sub, "job.paused")
        await wait_for_event(sub, "job.resumed")
        completed = await wait_for_event(sub, "job.completed")

    assert sleeps == [90.0]
    assert completed.job_id == job.id
    assert (await epub_project.repo.get_job(job.id)).status is JobStatus.COMPLETED
    assert len(engine.sent_ids()) == len(set(engine.sent_ids())) + len(engine.log[1].blocks)


async def test_no_auto_resume_without_retry_after_or_when_disabled(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    for auto, retry_after in ((True, None), (False, 30.0)):

        async def hook(
            call: int, req: TranslationRequest, delay: float | None = retry_after
        ) -> None:
            raise RateLimited(retry_after=delay)

        manager = make_manager(HookEngine(hook), auto_resume=auto)
        await manager.resume(md_project)
        record = await manager.wait(md_project)
        assert record is not None
        assert record.status is JobStatus.PAUSED
        handle = manager.handle(md_project)
        assert handle is not None
        assert handle.timer is None


async def test_manual_resume_cancels_a_pending_auto_resume(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    never = asyncio.Event()

    async def slow_sleep(seconds: float) -> None:
        await never.wait()

    async def hook(call: int, req: TranslationRequest) -> None:
        if call == 1:
            raise RateLimited(retry_after=3600)

    manager = make_manager(HookEngine(hook), auto_resume=True, sleep=slow_sleep)
    await manager.start(md_project)
    await manager.wait(md_project)
    handle = manager.handle(md_project)
    assert handle is not None
    assert handle.timer is not None
    timer = handle.timer

    await manager.resume(md_project)
    record = await manager.wait(md_project)
    assert record is not None
    assert record.status is JobStatus.COMPLETED
    await asyncio.sleep(0)
    assert timer.cancelled()


# ---------------------------------------------------------------- auth


async def test_auth_required_pauses_the_job(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    async def hook(call: int, req: TranslationRequest) -> None:
        raise AuthRequired("not logged in", hint="run `claude`, then `/login`")

    manager = make_manager(HookEngine(hook), auto_resume=True)
    with manager.bus.subscribe() as sub:
        await manager.start(md_project)
        record = await manager.wait(md_project)
        events = drain(sub)

    assert record is not None
    assert (record.status, record.reason, record.resume_after) == (
        JobStatus.PAUSED,
        "auth_required",
        None,
    )
    paused = events[-1]
    assert paused.type == "job.paused"
    assert paused.data["reason"] == "auth_required"
    assert paused.data["hint"] == "run `claude`, then `/login`"
    assert S.IN_PROGRESS not in (await statuses(md_project)).values()
    handle = manager.handle(md_project)
    assert handle is not None
    assert handle.timer is None  # never auto-resumed


# ---------------------------------------------------------------- pause and cancel


async def test_user_pause_then_resume(epub_project: Project, make_manager: ManagerFactory) -> None:
    manager_box: list[JobManager] = []

    async def hook(call: int, req: TranslationRequest) -> None:
        if call == 2:
            await manager_box[0].pause(epub_project)

    engine = HookEngine(hook)
    manager = make_manager(engine)
    manager_box.append(manager)
    job = await manager.start(epub_project)
    record = await manager.wait(epub_project)

    assert record is not None
    assert (record.status, record.reason) == (JobStatus.PAUSED, "user")
    assert len(engine.log) == 2  # the in-flight chunk finished, nothing new started
    assert len(done_ids(await statuses(epub_project))) == sum(len(r.blocks) for r in engine.log)

    await manager.resume(epub_project)
    final = await manager.wait(epub_project)
    assert final is not None
    assert final.id == job.id
    assert final.status is JobStatus.COMPLETED
    assert len(engine.sent_ids()) == len(set(engine.sent_ids())) == 25


async def test_cancel_finishes_the_in_flight_chunk_then_stops(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    manager_box: list[JobManager] = []

    async def hook(call: int, req: TranslationRequest) -> None:
        if call == 1:
            assert await manager_box[0].cancel(epub_project) is None

    engine = HookEngine(hook)
    manager = make_manager(engine)
    manager_box.append(manager)
    with manager.bus.subscribe() as sub:
        await manager.start(epub_project)
        record = await manager.wait(epub_project)
        events = drain(sub)

    assert record is not None
    assert record.status is JobStatus.CANCELLED
    assert record.finished_at is not None
    assert events[-1].type == "job.cancelled"
    assert len(engine.log) == 1
    after = await statuses(epub_project)
    assert done_ids(after) == {b.id for b in engine.log[0].blocks}
    assert S.IN_PROGRESS not in after.values()


async def test_cancel_a_paused_job_and_errors_without_a_job(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    async def hook(call: int, req: TranslationRequest) -> None:
        raise RateLimited(retry_after=10)

    async def never(seconds: float) -> None:
        await asyncio.Event().wait()

    manager = make_manager(HookEngine(hook), auto_resume=True, sleep=never)
    with pytest.raises(JobNotRunning):
        await manager.pause(md_project)
    with pytest.raises(JobNotRunning):
        await manager.cancel(md_project)

    await manager.start(md_project)
    await manager.wait(md_project)
    with manager.bus.subscribe() as sub:
        record = await manager.cancel(md_project)
        events = drain(sub)
    assert record is not None
    assert record.status is JobStatus.CANCELLED
    assert [e.type for e in events] == ["job.cancelled"]
    with pytest.raises(JobNotRunning):
        await manager.cancel(md_project)
    with pytest.raises(JobNotRunning):
        await manager.pause(md_project)


# ---------------------------------------------------------------- crash recovery


async def test_crash_mid_chunk_then_restart_translates_only_the_remainder(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    entered = asyncio.Event()

    async def hang_on_third(call: int, req: TranslationRequest) -> None:
        if call == 3:
            entered.set()
            await asyncio.Event().wait()  # the process "dies" during this call

    crashed_engine = HookEngine(hang_on_third)
    crashed = make_manager(crashed_engine)
    job = await crashed.start(epub_project)
    await asyncio.wait_for(entered.wait(), 10)
    handle = crashed.handle(epub_project)
    assert handle is not None
    assert handle.task is not None
    handle.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await handle.task

    # The "dead process" left a running job and an in-progress chunk behind.
    left = await statuses(epub_project)
    in_flight = {b.id for b in crashed_engine.log[2].blocks}
    assert {k for k, v in left.items() if v is S.IN_PROGRESS} == in_flight
    assert (await epub_project.repo.get_job(job.id)).status is JobStatus.RUNNING
    completed_before = done_ids(left)

    # A new process: a fresh manager recovers the project on first use.
    fresh_engine = HookEngine()
    restarted = make_manager(fresh_engine)
    with restarted.bus.subscribe() as sub:
        new_job = await restarted.start(epub_project)
        await restarted.wait(epub_project)
        events = drain(sub)

    old = await epub_project.repo.get_job(job.id)
    assert old.status is JobStatus.INTERRUPTED
    assert old.finished_at is not None
    assert new_job.id != job.id
    assert events[0].type == "job.started"
    assert events[0].data["pending"] == 25 - len(completed_before)
    resent = set(fresh_engine.sent_ids())
    assert in_flight <= resent
    assert not resent & completed_before
    assert resent | completed_before == set(left)
    assert (await epub_project.repo.progress()).overall == StatusCounts(done=25)


async def test_recover_reports_what_it_reset(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    repo = md_project.repo
    job = await repo.create_job({})
    ids = [b.id for b in await repo.blocks(0)]
    await repo.mark_in_progress(ids[:2], job.id)
    manager = make_manager(HookEngine())
    report = await manager.recover(md_project)
    assert (report.reset_blocks, report.interrupted_jobs) == (2, [job.id])
    again = await manager.recover(md_project)
    assert (again.reset_blocks, again.interrupted_jobs) == (0, [])


async def test_shutdown_cancels_tasks_like_a_crash(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    entered = asyncio.Event()

    async def hang(call: int, req: TranslationRequest) -> None:
        entered.set()
        await asyncio.Event().wait()

    manager = make_manager(HookEngine(hang))
    job = await manager.start(md_project)
    await asyncio.wait_for(entered.wait(), 10)
    await manager.shutdown()
    assert manager.handle(md_project) is None
    assert (await md_project.repo.get_job(job.id)).status is JobStatus.RUNNING
    assert await manager.wait(md_project) == await md_project.repo.get_job(job.id)


# ---------------------------------------------------------------- failures and scope


async def test_unexpected_error_fails_the_job(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    async def hook(call: int, req: TranslationRequest) -> None:
        raise RuntimeError("bug in a stage")

    manager = make_manager(HookEngine(hook))
    with manager.bus.subscribe() as sub:
        await manager.start(md_project)
        record = await manager.wait(md_project)
        events = drain(sub)
    assert record is not None
    assert record.status is JobStatus.FAILED
    assert record.reason == "RuntimeError: bug in a stage"
    assert events[-1].type == "job.failed"
    assert events[-1].data["error"] == "RuntimeError: bug in a stage"
    assert S.IN_PROGRESS not in (await statuses(md_project)).values()


async def test_scope_limits_the_job_and_survives_a_pause(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    doc2 = {b.id for b in await epub_project.repo.blocks(2)}

    async def hook(call: int, req: TranslationRequest) -> None:
        if call == 1:
            raise RateLimited(retry_after=5)

    engine = HookEngine(hook)
    manager = make_manager(engine)
    with manager.bus.subscribe() as sub:
        job = await manager.start(epub_project, scope=[2])
        await manager.wait(epub_project)
        started = drain(sub)[0]
    assert started.data["total"] == len(doc2)
    assert started.data["scope"] == [2]
    spec = JobSpec.model_validate((await epub_project.repo.get_job(job.id)).config)
    assert spec.scope == [2]
    assert spec.pipeline.engine.id == "fake"

    await manager.resume(epub_project)
    await manager.wait(epub_project)
    assert set(engine.sent_ids()) == doc2
    counts = (await epub_project.repo.progress()).overall
    assert counts.done == len(doc2)
    assert counts.pending == 25 - len(doc2)


async def test_resume_without_a_paused_job_starts_a_new_one(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    manager = make_manager(HookEngine())
    first = await manager.resume(md_project)
    await manager.wait(md_project)
    second = await manager.resume(md_project)
    record = await manager.wait(md_project)
    assert second.id == first.id + 1
    assert record is not None
    assert record.status is JobStatus.COMPLETED


def test_default_engine_factory() -> None:
    config = PipelineConfig.model_validate(
        {"target_language": "de", "engine": {"id": "fake", "concurrency": 3}}
    )
    engine = default_engine_factory(config)
    assert isinstance(engine, FakeEngine)
    assert engine.prefix == "[de] "
    assert engine.mode == "prefix"
    assert engine.concurrency == 3
    api = default_engine_factory(
        PipelineConfig.model_validate({"target_language": "de", "engine": {"id": "anthropic-api"}})
    )
    assert isinstance(api, AnthropicApiEngine)
    assert api.concurrency == 1


def test_default_engine_factory_passes_the_cli_path() -> None:
    config = PipelineConfig.model_validate(
        {"target_language": "de", "engine": {"id": "gemini-cli"}}
    )

    engine = default_engine_factory(config, cli_path="/opt/gemini/bin/gemini")
    without = default_engine_factory(config)

    assert isinstance(engine, GeminiCliEngine)
    assert engine.cli_path == "/opt/gemini/bin/gemini"
    assert isinstance(without, GeminiCliEngine)
    assert without.cli_path is None


def test_settings_engine_factory_asks_for_the_path_each_time() -> None:
    paths = {"codex-cli": "/first/codex"}
    asked: list[str] = []

    def cli_path_for(engine_id: str) -> str | None:
        asked.append(engine_id)
        return paths.get(engine_id)

    factory = settings_engine_factory(cli_path_for)
    codex = PipelineConfig.model_validate({"target_language": "de", "engine": {"id": "codex-cli"}})
    fake = PipelineConfig.model_validate({"target_language": "de", "engine": {"id": "fake"}})

    first = factory(codex)
    paths["codex-cli"] = "/second/codex"
    second = factory(codex)

    assert isinstance(first, CodexCliEngine)
    assert first.cli_path == "/first/codex"
    assert isinstance(second, CodexCliEngine)
    assert second.cli_path == "/second/codex"
    assert isinstance(factory(fake), FakeEngine)
    assert asked == ["codex-cli", "codex-cli", "fake"]
