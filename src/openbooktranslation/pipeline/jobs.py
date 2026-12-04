"""Jobs: run the pipeline in the background, with pause, resume, cancel and crash recovery.

A job translates every block in its scope that is ``pending`` or ``failed``; ``done`` and
``edited`` blocks are never resent. Only one job per project runs at a time.

- **Pause** (user request): the in-flight chunks finish, then the job is
  ``paused(reason="user")``.
- **RateLimited** → ``paused(reason="rate_limited", resume_after=now + retry_after)``; with
  ``auto_resume`` the manager resumes it at ``resume_after``.
- **AuthRequired** → ``paused(reason="auth_required")``. Login is never automated.
- **Resume** continues the paused job with the blocks that are still pending or failed.
- **Cancel**: the in-flight chunks finish, then the job is ``cancelled``. Work is kept.
- **Crash recovery**: the first time a manager touches a project, blocks left
  ``in_progress`` are reset to ``pending`` and jobs left ``running`` become ``interrupted``.
  If the job's task is cancelled outright (process shutdown), nothing is cleaned up: the next
  manager's recovery handles it, exactly as after a crash.

The job row's ``config`` column holds a :class:`JobSpec`: the pipeline configuration the job
started with and its scope (document indexes, or ``None`` for the whole book).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict

from openbooktranslation.engines.base import Engine
from openbooktranslation.engines.errors import AuthRequired, RateLimited
from openbooktranslation.engines.registry import create_engine
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.events import EventBus, EventType
from openbooktranslation.pipeline.runner import PipelineRunner, progress_counts, progress_data
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import JobRecord, JobStatus

logger = logging.getLogger(__name__)

PauseReason = Literal["user", "rate_limited", "auth_required"]
EngineFactory = Callable[[PipelineConfig], Engine]
SleepFn = Callable[[float], Awaitable[None]]
Clock = Callable[[], datetime]

_MAX_REASON_CHARS = 500


class JobError(Exception):
    """Base class for job manager errors."""


class JobAlreadyRunning(JobError):
    """The project already has a running job."""

    def __init__(self, slug: str, job_id: int) -> None:
        super().__init__(f"project {slug} already has a running job ({job_id})")
        self.slug = slug
        self.job_id = job_id


class JobNotRunning(JobError):
    """There is no running (or paused, for cancel) job to act on."""

    def __init__(self, slug: str) -> None:
        super().__init__(f"project {slug} has no running job")
        self.slug = slug


class JobSpec(BaseModel):
    """What a job runs: stored as JSON in the job row's ``config`` column."""

    model_config = ConfigDict(frozen=True)

    pipeline: PipelineConfig
    scope: list[int] | None = None
    """Document indexes to translate; ``None`` for the whole book."""


@dataclass(frozen=True)
class RecoveryReport:
    reset_blocks: int
    """Blocks moved from ``in_progress`` back to ``pending``."""
    interrupted_jobs: list[int]
    """Jobs moved from ``running`` to ``interrupted``."""


def default_engine_factory(config: PipelineConfig) -> Engine:
    """Build the configured engine with :func:`create_engine`.

    The ``fake`` engine runs in ``prefix`` mode (``"[<target>] "``), so that demos and the
    end-to-end tests produce visibly "translated" output.
    """
    options: dict[str, Any] = {"concurrency": config.engine.concurrency}
    if config.engine.id == "fake":
        options.update(mode="prefix", prefix=f"[{config.target_language}] ")
    return create_engine(config.engine.id, **options)


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class JobHandle:
    """A job this manager runs (or a paused job waiting for its auto-resume)."""

    project: Project
    job_id: int
    scope: list[int] | None
    task: asyncio.Task[JobRecord] | None = None
    stop: Literal["pause", "cancel"] | None = None
    timer: asyncio.Task[None] | None = None
    engine: Engine | None = field(default=None, repr=False)

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()


class JobManager:
    """Starts and controls the jobs of any number of projects, in one event loop."""

    def __init__(
        self,
        bus: EventBus | None = None,
        *,
        engine_factory: EngineFactory = default_engine_factory,
        clock: Clock = _utcnow,
        sleep: SleepFn = asyncio.sleep,
        auto_resume: bool = False,
    ) -> None:
        self.bus = bus or EventBus()
        self._engine_factory = engine_factory
        self._clock = clock
        self._sleep = sleep
        self.auto_resume = auto_resume
        self._handles: dict[Path, JobHandle] = {}
        self._recovered: set[Path] = set()

    # ------------------------------------------------------------ queries

    def handle(self, project: Project) -> JobHandle | None:
        return self._handles.get(project.paths.root)

    def is_running(self, project: Project) -> bool:
        handle = self.handle(project)
        return handle is not None and handle.running

    # ------------------------------------------------------------ recovery

    async def recover(self, project: Project) -> RecoveryReport:
        """Crash recovery for ``project``: ``in_progress`` → ``pending``, ``running`` jobs →
        ``interrupted``. Must not be called while this manager runs a job of the project."""
        self._check_not_running(project)
        reset = await project.repo.reset_stale_in_progress()
        interrupted = await project.repo.interrupt_running_jobs()
        self._recovered.add(project.paths.root)
        if reset or interrupted:
            logger.info(
                "recovered project %s: %d block(s) reset, job(s) %s interrupted",
                project.slug,
                reset,
                interrupted,
            )
        return RecoveryReport(reset_blocks=reset, interrupted_jobs=interrupted)

    async def _ensure_recovered(self, project: Project) -> None:
        if project.paths.root not in self._recovered:
            await self.recover(project)

    # ------------------------------------------------------------ control

    async def start(self, project: Project, scope: Iterable[int] | None = None) -> JobRecord:
        """Create a job and run it in the background; returns the ``running`` job row.

        Raises :class:`JobAlreadyRunning` if the project has a running job.
        """
        await self._ensure_recovered(project)
        self._check_not_running(project)
        config = project.load_pipeline()
        engine = self._engine_factory(config)
        scope_list = None if scope is None else sorted(set(scope))
        self._cancel_timer(project)
        job = await project.repo.create_job(JobSpec(pipeline=config, scope=scope_list))
        handle = JobHandle(project=project, job_id=job.id, scope=scope_list, engine=engine)
        self._handles[project.paths.root] = handle
        counts = await progress_counts(
            project.repo, None if scope_list is None else set(scope_list)
        )
        self._publish(
            handle,
            "job.started",
            engine=config.engine.id,
            model=config.engine.model,
            scope=scope_list,
            **progress_data(counts),
        )
        handle.task = asyncio.create_task(self._run(handle, config, engine))
        return job

    async def resume(self, project: Project) -> JobRecord:
        """Resume the project's paused job, or start a new job when none is paused.

        Either way, the job continues with the blocks that are pending or failed, using the
        current ``pipeline.yaml`` (so a fix such as another engine applies).
        """
        await self._ensure_recovered(project)
        self._check_not_running(project)
        latest = await project.repo.latest_job()
        if latest is None or latest.status is not JobStatus.PAUSED:
            return await self.start(project)
        config = project.load_pipeline()
        engine = self._engine_factory(config)
        self._cancel_timer(project)
        scope = _stored_scope(latest)
        job = await project.repo.update_job_status(latest.id, JobStatus.RUNNING)
        handle = JobHandle(project=project, job_id=job.id, scope=scope, engine=engine)
        self._handles[project.paths.root] = handle
        self._publish(handle, "job.resumed", engine=config.engine.id, model=config.engine.model)
        handle.task = asyncio.create_task(self._run(handle, config, engine))
        return job

    async def pause(self, project: Project) -> None:
        """Ask the running job to pause after its in-flight chunks."""
        handle = self._running_handle(project)
        handle.stop = "pause"

    async def cancel(self, project: Project) -> JobRecord | None:
        """Cancel the project's job.

        A running job stops after its in-flight chunks (returns ``None``; the ``job.cancelled``
        event follows). A paused job is cancelled at once (returns its row).
        """
        handle = self.handle(project)
        if handle is not None and handle.running:
            handle.stop = "cancel"
            return None
        await self._ensure_recovered(project)
        latest = await project.repo.latest_job()
        if latest is None or latest.status is not JobStatus.PAUSED:
            raise JobNotRunning(project.slug)
        self._cancel_timer(project)
        record = await project.repo.update_job_status(latest.id, JobStatus.CANCELLED)
        counts = await progress_counts(project.repo, _set(_stored_scope(latest)))
        self.bus.publish(
            "job.cancelled", project=project.slug, job_id=latest.id, **progress_data(counts)
        )
        return record

    async def wait(self, project: Project) -> JobRecord | None:
        """Wait until the project's job task ends (completed, paused, cancelled or failed);
        returns the final row, or the latest job when nothing is running."""
        handle = self.handle(project)
        if handle is not None and handle.task is not None:
            return await asyncio.shield(handle.task)
        return await project.repo.latest_job()

    async def shutdown(self) -> None:
        """Stop every task at once (like a crash: the next start recovers the projects)."""
        tasks: list[asyncio.Task[Any]] = []
        for handle in self._handles.values():
            for task in (handle.task, handle.timer):
                if task is not None and not task.done():
                    task.cancel()
                    tasks.append(task)
        await asyncio.gather(*tasks, return_exceptions=True)
        self._handles.clear()

    # ------------------------------------------------------------ internals

    def _check_not_running(self, project: Project) -> None:
        handle = self.handle(project)
        if handle is not None and handle.running:
            raise JobAlreadyRunning(project.slug, handle.job_id)

    def _running_handle(self, project: Project) -> JobHandle:
        handle = self.handle(project)
        if handle is None or not handle.running:
            raise JobNotRunning(project.slug)
        return handle

    def _cancel_timer(self, project: Project) -> None:
        handle = self.handle(project)
        current = asyncio.current_task()
        if handle is not None and handle.timer is not None and handle.timer is not current:
            handle.timer.cancel()
            handle.timer = None

    def _publish(self, handle: JobHandle, type: EventType, **data: Any) -> None:
        self.bus.publish(type, project=handle.project.slug, job_id=handle.job_id, **data)

    async def _run(self, handle: JobHandle, config: PipelineConfig, engine: Engine) -> JobRecord:
        project = handle.project
        repo = project.repo
        scope = _set(handle.scope)

        def emit(type: EventType, data: dict[str, Any]) -> None:
            self._publish(handle, type, **data)

        try:
            runner = PipelineRunner(
                repo=repo,
                engine=engine,
                config=config,
                glossary=project.load_glossary(),
                job_id=handle.job_id,
                emit=emit,
                scope=handle.scope,
                should_stop=lambda: handle.stop is not None,
            )
            outcome = await runner.run()
        except RateLimited as exc:
            resume_after = (
                None
                if exc.retry_after is None
                else self._clock() + timedelta(seconds=max(0.0, exc.retry_after))
            )
            return await self._pause(handle, "rate_limited", resume_after, message=exc.message)
        except AuthRequired as exc:
            return await self._pause(
                handle, "auth_required", None, message=exc.message, hint=exc.hint
            )
        except Exception as exc:
            logger.exception("job %d of %s failed", handle.job_id, project.slug)
            await repo.reset_stale_in_progress()
            reason = f"{type(exc).__name__}: {exc}"[:_MAX_REASON_CHARS]
            record = await repo.update_job_status(handle.job_id, JobStatus.FAILED, reason=reason)
            counts = await progress_counts(repo, scope)
            self._publish(handle, "job.failed", error=reason, **progress_data(counts))
            return record

        if outcome == "stopped" and handle.stop == "cancel":
            record = await repo.update_job_status(handle.job_id, JobStatus.CANCELLED)
            counts = await progress_counts(repo, scope)
            self._publish(handle, "job.cancelled", **progress_data(counts))
            return record
        if outcome == "stopped":
            return await self._pause(handle, "user", None)
        record = await repo.update_job_status(handle.job_id, JobStatus.COMPLETED)
        counts = await progress_counts(repo, scope)
        self._publish(handle, "job.completed", **progress_data(counts))
        return record

    async def _pause(
        self,
        handle: JobHandle,
        reason: PauseReason,
        resume_after: datetime | None,
        **details: str | None,
    ) -> JobRecord:
        repo = handle.project.repo
        # The chunk that hit the limit (if any) goes back to pending, to be resent on resume.
        await repo.reset_stale_in_progress()
        record = await repo.update_job_status(
            handle.job_id, JobStatus.PAUSED, reason=reason, resume_after=resume_after
        )
        counts = await progress_counts(repo, _set(handle.scope))
        self._publish(
            handle,
            "job.paused",
            reason=reason,
            resume_after=None if resume_after is None else resume_after.isoformat(),
            **{key: value for key, value in details.items() if value is not None},
            **progress_data(counts),
        )
        if reason == "rate_limited" and self.auto_resume and resume_after is not None:
            handle.timer = asyncio.create_task(self._auto_resume(handle, resume_after))
        return record

    async def _auto_resume(self, handle: JobHandle, resume_after: datetime) -> None:
        delay = (resume_after - self._clock()).total_seconds()
        await self._sleep(max(0.0, delay))
        if self.handle(handle.project) is not handle:
            return  # replaced by a manual resume or a new job
        handle.timer = None
        try:
            await self.resume(handle.project)
        except Exception:
            logger.exception("auto-resume of %s failed", handle.project.slug)


def _set(scope: list[int] | None) -> set[int] | None:
    return None if scope is None else set(scope)


def _stored_scope(job: JobRecord) -> list[int] | None:
    raw: object = job.config.get("scope")
    if not isinstance(raw, list):
        return None
    return [item for item in cast("list[object]", raw) if isinstance(item, int)]
