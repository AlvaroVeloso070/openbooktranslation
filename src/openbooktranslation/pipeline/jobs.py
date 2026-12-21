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
- **Project lock**: a manager holds the project's lock file (``storage/lock.py``) while a job
  runs and while it recovers or changes the project's jobs, so another process (``obt serve``
  next to ``obt translate``) gets :class:`ProjectLockedError` instead of "recovering" a live
  job.
- **Retranslate**: :meth:`JobManager.retranslate` runs a one-chunk job over a few blocks and
  waits for it (with a timeout); it never pauses (a rate limit fails it).
- **Quality stages** (E07): with ``stages.analyze.enabled``, a job first runs the analysis
  when the project has none yet (an engine error other than a rate limit or a sign-in problem
  is reported as ``stage.failed`` and the job translates without it). With
  ``stages.review.enabled``, a job whose translation completes runs the QA checks over its
  scope, then the LLM review pass when ``llm_pass`` is on (a block it reports with a passage
  left out is translated again with the job's engine, :meth:`TranslateStage.draft`, and kept
  only if the review accepts it). :meth:`JobManager.analyze` and
  :meth:`JobManager.run_qa` run those on demand, under the project lock, and wait for them.
- **Analysis in the background**: :meth:`JobManager.start_analysis` (``POST .../analyze``)
  runs the analysis in a task of its own and returns at once. The task holds the project lock
  until it ends, publishes ``stage.started``/``stage.completed``/``stage.failed``
  (``stage="analyze"``, no ``job_id``) and keeps the outcome in an :class:`AnalysisRun` (the
  project's latest, in memory). While it runs, a job, another analysis and the other on-demand
  stages are refused with :class:`AnalysisRunning` (a :class:`JobAlreadyRunning`).
- **Title and authors** (E16): after the analysis, a job asks the engine for the book's title
  and authors in the target language when none are stored for it yet (``stage="metadata"``
  events). It never fails or pauses the job: any engine error, rate limits included, is
  reported as ``stage.failed`` and the job goes on. :meth:`JobManager.suggest_metadata` asks
  again on demand. :meth:`JobManager.suggest_metadata_on_import` asks once when a book is
  added, so the library shows the title in the target language from the start; a failure
  there is only logged, and the job asks again.

The job row's ``config`` column holds a :class:`JobSpec`: the pipeline configuration the job
started with and its scope (document indexes, or ``None`` for the whole book).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict

from openbooktranslation.embeddings.base import Embedder
from openbooktranslation.embeddings.factory import create_embedder
from openbooktranslation.engines.base import Engine
from openbooktranslation.engines.errors import AuthRequired, EngineError, RateLimited
from openbooktranslation.engines.registry import UnknownEngineError, create_engine
from openbooktranslation.pipeline.chunker import Chunk
from openbooktranslation.pipeline.config import PipelineConfig, stage_engine_config
from openbooktranslation.pipeline.events import EventBus, EventType
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.runner import (
    PipelineRunner,
    RunOutcome,
    progress_counts,
    progress_data,
)
from openbooktranslation.pipeline.stages.analyze import AnalysisOutcome, run_analysis
from openbooktranslation.pipeline.stages.metadata import (
    MetadataEditedError,
    MetadataOutcome,
    suggest_metadata,
)
from openbooktranslation.pipeline.stages.review import QASummary, ReviewPass, qa_context, run_qa
from openbooktranslation.pipeline.stages.translate import Draft, TranslateStage
from openbooktranslation.storage.errors import ProjectLockedError
from openbooktranslation.storage.lock import ProjectLock
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import (
    BlockRecord,
    JobRecord,
    JobStatus,
    TimedStage,
    TranslationStatus,
)

logger = logging.getLogger(__name__)

PauseReason = Literal["user", "rate_limited", "auth_required"]
EngineFactory = Callable[[PipelineConfig], Engine]
EmbedderFactory = Callable[[PipelineConfig], Embedder | None]
"""Builds the embedder of a configuration, ``None`` when embeddings are off (E17)."""
SleepFn = Callable[[float], Awaitable[None]]
Clock = Callable[[], datetime]

_MAX_REASON_CHARS = 500
IMPORT_METADATA_TIMEOUT = 90.0
"""Seconds the title suggestion at import may take before the import goes on without it."""


class JobError(Exception):
    """Base class for job manager errors."""


class JobAlreadyRunning(JobError):
    """The project already has a running job."""

    job_id: int | None
    """The running job; ``None`` for an analysis (:class:`AnalysisRunning`)."""

    def __init__(self, slug: str, job_id: int) -> None:
        super().__init__(f"project {slug} already has a running job ({job_id})")
        self.slug = slug
        self.job_id = job_id


class AnalysisRunning(JobAlreadyRunning):
    """The project's analysis runs in the background (:meth:`JobManager.start_analysis`)."""

    def __init__(self, slug: str) -> None:
        JobError.__init__(self, f"the analysis of {slug} is running; wait for it to end")
        self.slug = slug
        self.job_id = None


class JobNotRunning(JobError):
    """There is no running (or paused, for cancel) job to act on."""

    def __init__(self, slug: str) -> None:
        super().__init__(f"project {slug} has no running job")
        self.slug = slug


class BlockEditedError(JobError):
    """Retranslating would discard a manual edit and ``force`` was not given."""

    def __init__(self, block_ids: list[str]) -> None:
        super().__init__(
            f"block(s) {', '.join(block_ids)} have a manual edit; retranslate with force to"
            " replace it"
        )
        self.block_ids = block_ids


class RetranslateTimeout(JobError):
    """A retranslation took longer than its timeout; the job was stopped and marked failed."""

    def __init__(self, timeout: float) -> None:
        super().__init__(f"the retranslation did not finish within {timeout:g} s")
        self.timeout = timeout


class JobSpec(BaseModel):
    """What a job runs: stored as JSON in the job row's ``config`` column."""

    model_config = ConfigDict(frozen=True)

    pipeline: PipelineConfig
    scope: list[int] | None = None
    """Document indexes to translate; ``None`` for the whole book."""
    blocks: list[str] | None = None
    """For a retranslation job: the blocks it translates (``scope`` then names their
    documents)."""


@dataclass(frozen=True)
class RetranslateOutcome:
    """What :meth:`JobManager.retranslate` did."""

    job: JobRecord
    done: list[str]
    failed: list[str]
    error: str | None = None
    """The engine error that failed the blocks, if any."""


AnalysisStatus = Literal["running", "completed", "failed"]


@dataclass
class AnalysisRun:
    """An analysis :meth:`JobManager.start_analysis` runs or ran (the project's latest)."""

    project: Project
    started_at: datetime
    finished_at: datetime | None = None
    outcome: AnalysisOutcome | None = None
    """What the analysis did, once it completed."""
    error: str | None = None
    """Why it failed."""
    kind: str | None = None
    """The error's class (``RateLimited``, ``AuthRequired``, ``EngineUnavailable``, ...)."""
    hint: str | None = None
    """How to fix it, when the engine says (a sign-in)."""
    task: asyncio.Task[None] | None = field(default=None, repr=False)
    lock: ProjectLock | None = field(default=None, repr=False)
    """Held from the start of the analysis until its task ends."""

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    @property
    def status(self) -> AnalysisStatus:
        if self.finished_at is None:
            return "running"
        return "failed" if self.error is not None else "completed"


@dataclass(frozen=True)
class RecoveryReport:
    reset_blocks: int
    """Blocks moved from ``in_progress`` back to ``pending``."""
    interrupted_jobs: list[int]
    """Jobs moved from ``running`` to ``interrupted``."""


def default_engine_factory(config: PipelineConfig, *, cli_path: str | None = None) -> Engine:
    """Build the configured engine with :func:`create_engine`.

    The ``fake`` engine runs in ``prefix`` mode (``"[<target>] "``), so that demos and the
    end-to-end tests produce visibly "translated" output. ``cli_path`` (the engine's
    ``engines.<id>.cli_path`` setting) is passed to command-line engines.
    """
    options: dict[str, Any] = {"concurrency": config.engine.concurrency}
    if config.engine.id == "fake":
        options.update(mode="prefix", prefix=f"[{config.target_language}] ")
    if cli_path is not None:
        options["cli_path"] = cli_path
    return create_engine(config.engine.id, **options)


def settings_engine_factory(cli_path_for: Callable[[str], str | None]) -> EngineFactory:
    """:func:`default_engine_factory` with each engine's ``cli_path`` from the settings.

    ``cli_path_for(engine_id)`` is asked every time an engine is built, so a path changed in
    the settings applies to the next job.
    """

    def factory(config: PipelineConfig) -> Engine:
        return default_engine_factory(config, cli_path=cli_path_for(config.engine.id))

    return factory


class _EngineSet:
    """The engines of one job: the translation engine, and the stage engines (E18-4), each
    built at most once and only when asked for; a config that asks for the same engine, model
    and effort gets the same instance."""

    def __init__(self, factory: EngineFactory, config: PipelineConfig, engine: Engine) -> None:
        self._factory = factory
        self._engines: dict[tuple[str, str, str], Engine] = {self._key(config): engine}

    @staticmethod
    def _key(config: PipelineConfig) -> tuple[str, str, str]:
        return (config.engine.id, config.engine.model, config.engine.effort)

    def get(self, config: PipelineConfig) -> Engine:
        key = self._key(config)
        engine = self._engines.get(key)
        if engine is None:
            engine = self._engines[key] = self._factory(config)
        return engine


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class JobHandle:
    """A job this manager runs (or a paused job waiting for its auto-resume)."""

    project: Project
    job_id: int
    scope: list[int] | None
    task: asyncio.Task[Any] | None = None
    stop: Literal["pause", "cancel"] | None = None
    timer: asyncio.Task[None] | None = None
    engine: Engine | None = field(default=None, repr=False)
    lock: ProjectLock | None = field(default=None, repr=False)
    """Held from the start of the job until its task ends."""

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
        embedder_factory: EmbedderFactory = create_embedder,
        clock: Clock = _utcnow,
        sleep: SleepFn = asyncio.sleep,
        auto_resume: bool = False,
    ) -> None:
        self.bus = bus or EventBus()
        self._engine_factory = engine_factory
        self._embedder_factory = embedder_factory
        self._clock = clock
        self._sleep = sleep
        self.auto_resume = auto_resume
        self._handles: dict[Path, JobHandle] = {}
        self._analyses: dict[Path, AnalysisRun] = {}
        self._recovered: set[Path] = set()

    def _analysis_embedder(self, config: PipelineConfig) -> Embedder | None:
        """The embedder for diverse sampling, only when it is asked for (E17)."""
        if config.stages.analyze.sampling != "diverse":
            return None
        return self._embedder_factory(config)

    def _context_embedder(self, config: PipelineConfig) -> Embedder | None:
        """The embedder for similar passages, only when they are asked for (E17)."""
        if config.stages.translate.context.similar_blocks <= 0:
            return None
        return self._embedder_factory(config)

    # ------------------------------------------------------------ queries

    def handle(self, project: Project) -> JobHandle | None:
        return self._handles.get(project.paths.root)

    def is_running(self, project: Project) -> bool:
        handle = self.handle(project)
        return handle is not None and handle.running

    def analysis(self, project: Project) -> AnalysisRun | None:
        """The project's latest analysis started with :meth:`start_analysis` (since this
        manager was created), running or ended."""
        return self._analyses.get(project.paths.root)

    def is_analyzing(self, project: Project) -> bool:
        """Whether this manager runs the project's analysis in the background now."""
        run = self.analysis(project)
        return run is not None and run.running

    def is_busy(self, project: Project) -> bool:
        """Whether a job or an analysis of the project runs now."""
        return self.is_running(project) or self.is_analyzing(project)

    def any_running(self) -> bool:
        """Whether a job or an analysis of any project is running now."""
        return any(handle.running for handle in self._handles.values()) or any(
            run.running for run in self._analyses.values()
        )

    # ------------------------------------------------------------ recovery

    async def recover(self, project: Project) -> RecoveryReport:
        """Crash recovery for ``project``: ``in_progress`` → ``pending``, ``running`` jobs →
        ``interrupted``. Must not be called while this manager runs a job of the project.

        Raises :class:`ProjectLockedError` when another process holds the project's lock.
        """
        self._check_not_running(project)
        with self._lock(project):
            return await self._recover(project)

    async def ensure_recovered(self, project: Project) -> bool:
        """Run :meth:`recover` once per project (the first time it is needed).

        Returns ``False``, without waiting, when another process holds the project's lock (its
        running job is live, not a crash leftover); read-only callers can go on.
        """
        if project.paths.root in self._recovered or self.is_busy(project):
            return True
        try:
            await self.recover(project)
        except ProjectLockedError:
            return False
        return True

    async def _recover(self, project: Project) -> RecoveryReport:
        # Before the reset, which stamps the blocks it touches: the stage runs end at the
        # job's last real activity.
        await project.repo.close_open_stages()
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
        """Recover if needed; the caller holds the project's lock."""
        if project.paths.root not in self._recovered:
            await self._recover(project)

    # ------------------------------------------------------------ control

    async def start(self, project: Project, scope: Iterable[int] | None = None) -> JobRecord:
        """Create a job and run it in the background; returns the ``running`` job row.

        Raises :class:`JobAlreadyRunning` if the project has a running job.
        """
        self._check_not_running(project)
        lock = self._lock(project)
        try:
            await self._ensure_recovered(project)
            config = project.load_pipeline()
            engine = self._engine_factory(config)
            scope_list = None if scope is None else sorted(set(scope))
            self._cancel_timer(project)
            job = await project.repo.create_job(JobSpec(pipeline=config, scope=scope_list))
            counts = await progress_counts(
                project.repo, None if scope_list is None else set(scope_list)
            )
        except BaseException:
            lock.release()
            raise
        handle = JobHandle(
            project=project, job_id=job.id, scope=scope_list, engine=engine, lock=lock
        )
        self._handles[project.paths.root] = handle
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
        self._check_not_running(project)
        lock = self._lock(project)
        try:
            await self._ensure_recovered(project)
            latest = await project.repo.latest_job()
            if latest is None or latest.status is not JobStatus.PAUSED:
                lock.release()
                return await self.start(project)
            config = project.load_pipeline()
            engine = self._engine_factory(config)
            self._cancel_timer(project)
            scope = _stored_scope(latest)
            job = await project.repo.update_job_status(latest.id, JobStatus.RUNNING)
        except BaseException:
            lock.release()
            raise
        handle = JobHandle(project=project, job_id=job.id, scope=scope, engine=engine, lock=lock)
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
        with self._lock(project):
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
            result = await asyncio.shield(handle.task)
            return result.job if isinstance(result, RetranslateOutcome) else result
        return await project.repo.latest_job()

    async def analyze(self, project: Project) -> AnalysisOutcome:
        """Run the analyze stage now (``obt analyze``) and wait for it.

        Raises :class:`JobAlreadyRunning` while a job (or an analysis) runs,
        :class:`ProjectLockedError` when another process holds the project, and the engine's
        errors. The server runs it in the background instead (:meth:`start_analysis`).
        """
        self._check_not_running(project)
        with self._lock(project):
            await self._ensure_recovered(project)
            config = stage_engine_config(project.load_pipeline(), "analyze")
            engine = self._engine_factory(config)
            return await run_analysis(
                project,
                engine,
                config,
                clock=self._clock,
                embedder=self._analysis_embedder(config),
            )

    async def start_analysis(self, project: Project) -> AnalysisRun:
        """Start the analyze stage in the background (``POST .../analyze``); returns the
        running :class:`AnalysisRun` at once.

        The task holds the project lock until it ends and publishes ``stage.started``, then
        ``stage.completed`` (``added``, ``proposed``) or ``stage.failed`` (``error``, ``kind``),
        with ``stage="analyze"`` and no ``job_id``. An error while it runs (any engine error,
        rate limits and sign-in included) ends up in the run, not raised. Raises
        :class:`JobAlreadyRunning` while a job runs, :class:`AnalysisRunning` while an analysis
        runs, :class:`ProjectLockedError` when another process holds the project and
        :class:`UnknownEngineError` for an engine that does not exist.
        """
        self._check_not_running(project)
        lock = self._lock(project)
        try:
            await self._ensure_recovered(project)
            config = stage_engine_config(project.load_pipeline(), "analyze")
            engine = self._engine_factory(config)
        except BaseException:
            lock.release()
            raise
        run = AnalysisRun(project=project, started_at=self._clock(), lock=lock)
        self._analyses[project.paths.root] = run
        self.bus.publish("stage.started", project=project.slug, stage="analyze")
        run.task = asyncio.create_task(self._run_analysis(run, config, engine))
        return run

    async def wait_analysis(self, project: Project) -> AnalysisRun | None:
        """Wait until the project's background analysis ends; returns it (``None`` when this
        manager never started one)."""
        run = self.analysis(project)
        if run is not None and run.task is not None:
            await asyncio.shield(run.task)
        return run

    async def _run_analysis(self, run: AnalysisRun, config: PipelineConfig, engine: Engine) -> None:
        project = run.project
        try:
            outcome = await run_analysis(
                project,
                engine,
                config,
                clock=self._clock,
                embedder=self._analysis_embedder(config),
            )
        except asyncio.CancelledError:
            # Server shutdown: nobody is left to tell.
            self._analysis_failed(run, "the analysis was stopped", "Cancelled", publish=False)
            raise
        except EngineError as exc:
            logger.warning("analysis of %s failed: %s", project.slug, exc)
            hint = exc.hint if isinstance(exc, AuthRequired) else None
            self._analysis_failed(run, exc.message, type(exc).__name__, hint=hint)
        except Exception as exc:
            logger.exception("analysis of %s failed", project.slug)
            reason = f"{type(exc).__name__}: {exc}"[:_MAX_REASON_CHARS]
            self._analysis_failed(run, reason, type(exc).__name__)
        else:
            run.outcome = outcome
            run.finished_at = self._clock()
            self.bus.publish(
                "stage.completed",
                project=project.slug,
                stage="analyze",
                added=len(outcome.added),
                proposed=outcome.proposed,
            )
        finally:
            lock, run.lock = run.lock, None
            if lock is not None:
                lock.release()

    def _analysis_failed(
        self,
        run: AnalysisRun,
        error: str,
        kind: str,
        *,
        hint: str | None = None,
        publish: bool = True,
    ) -> None:
        run.error, run.kind, run.hint = error, kind, hint
        run.finished_at = self._clock()
        if publish:
            self.bus.publish(
                "stage.failed", project=run.project.slug, stage="analyze", error=error, kind=kind
            )

    async def suggest_metadata(
        self, project: Project, *, replace_edit: bool = False
    ) -> MetadataOutcome:
        """Ask the engine for the title and authors in the target language now and store them.

        A previous suggestion is replaced. The user's edit is replaced only with
        ``replace_edit``; otherwise :class:`MetadataEditedError` is raised. Raises
        :class:`JobAlreadyRunning` while a job runs, :class:`ProjectLockedError` when another
        process holds the project, and the engine's errors.
        """
        self._check_not_running(project)
        with self._lock(project):
            await self._ensure_recovered(project)
            config = project.load_pipeline()
            current = await project.repo.book_metadata(config.target_language)
            if current is not None and current.origin == "user" and not replace_edit:
                raise MetadataEditedError(config.target_language)
            config = stage_engine_config(config, "analyze")
            engine = self._engine_factory(config)
            return await suggest_metadata(
                project, engine, config, mode="replace" if replace_edit else "keep_edit"
            )

    async def suggest_metadata_on_import(
        self,
        project: Project,
        *,
        timeout: float = IMPORT_METADATA_TIMEOUT,  # noqa: ASYNC109 - a timeout is only logged
    ) -> MetadataOutcome | None:
        """Ask for the title and authors in the target language of a book just added, when
        none are stored for it yet.

        Never raises for the engine: an engine error (sign-in, rate limit, unavailable), an
        unknown engine, a taken project lock, a running job or ``timeout`` seconds without an
        answer is logged and gives ``None``; the first job then asks again.
        """
        try:
            self._check_not_running(project)
            with self._lock(project):
                await self._ensure_recovered(project)
                config = project.load_pipeline()
                if await project.repo.book_metadata(config.target_language) is not None:
                    return None
                config = stage_engine_config(config, "analyze")
                engine = self._engine_factory(config)
                return await asyncio.wait_for(
                    suggest_metadata(project, engine, config, mode="insert"), timeout
                )
        except (EngineError, UnknownEngineError, ProjectLockedError, JobAlreadyRunning) as exc:
            logger.warning("title suggestion at import for %s failed: %s", project.slug, exc)
        except TimeoutError:
            logger.warning(
                "title suggestion at import for %s took more than %g s", project.slug, timeout
            )
        return None

    async def run_qa(self, project: Project) -> QASummary:
        """Run the deterministic QA checks over every translated block now."""
        self._check_not_running(project)
        with self._lock(project):
            await self._ensure_recovered(project)
            config = project.load_pipeline()
            glossary = project.load_glossary()
            info = await project.repo.project_info()
            embedder = self._embedder_factory(config)
            context = qa_context(config, info, glossary, embedder=embedder)
            return await run_qa(project.repo, context)

    async def retranslate(
        self,
        project: Project,
        block_ids: Sequence[str],
        *,
        force: bool = False,
        timeout: float | None = None,  # noqa: ASYNC109 - a timed-out job needs cleanup
        notes: Mapping[str, str] | None = None,
        model: str | None = None,
    ) -> RetranslateOutcome:
        """Translate ``block_ids`` again as one chunk, in a job of their own, and wait for it.

        The blocks are requeued (``done``/``failed``/``edited`` → ``pending``) and sent in one
        request with the current ``pipeline.yaml``. Edited blocks need ``force=True``
        (otherwise :class:`BlockEditedError`). Raises :class:`JobAlreadyRunning` if a job runs.

        ``notes`` (block id → reviewer guidance) go into the request for those blocks only and
        are never stored. ``model`` replaces the engine's model for this job only
        (``pipeline.yaml`` is unchanged; the job's snapshot records it).

        Engine errors that would pause a normal job (:class:`RateLimited`,
        :class:`AuthRequired`) fail this job instead, put the blocks back to ``pending`` and
        are re-raised. Other engine errors mark the blocks ``failed`` (see
        :attr:`RetranslateOutcome.error`). After ``timeout`` seconds the job is stopped,
        marked ``failed`` and :class:`RetranslateTimeout` is raised.
        """
        ids = list(dict.fromkeys(block_ids))
        if not ids:
            raise ValueError("retranslate needs at least one block id")
        self._check_not_running(project)
        repo = project.repo
        lock = self._lock(project)
        try:
            await self._ensure_recovered(project)
            current = [await repo.get_block(block_id) for block_id in ids]
            edited = [b.id for b in current if b.status is TranslationStatus.EDITED]
            if edited and not force:
                raise BlockEditedError(edited)
            config = project.load_pipeline()
            if model is not None:
                engine_config = config.engine.model_copy(update={"model": model})
                config = config.model_copy(update={"engine": engine_config})
            engine = self._engine_factory(config)
            self._cancel_timer(project)
            await repo.requeue(ids)
            blocks = [await repo.get_block(block_id) for block_id in ids]
            scope = sorted({block.document_idx for block in blocks})
            job = await repo.create_job(JobSpec(pipeline=config, scope=scope, blocks=ids))
        except BaseException:
            lock.release()
            raise
        handle = JobHandle(project=project, job_id=job.id, scope=scope, engine=engine, lock=lock)
        self._handles[project.paths.root] = handle
        task = asyncio.create_task(
            self._retranslate(handle, config, engine, blocks, dict(notes or {}))
        )
        handle.task = task
        try:
            return await asyncio.wait_for(asyncio.shield(task), timeout)
        except TimeoutError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await repo.reset_stale_in_progress()
            error = RetranslateTimeout(timeout or 0.0)
            await repo.update_job_status(job.id, JobStatus.FAILED, reason=str(error))
            counts = await progress_counts(repo, set(scope))
            self._publish(handle, "job.failed", error=str(error), **progress_data(counts))
            raise error from None

    async def _retranslate(
        self,
        handle: JobHandle,
        config: PipelineConfig,
        engine: Engine,
        blocks: list[BlockRecord],
        notes: dict[str, str],
    ) -> RetranslateOutcome:
        project = handle.project
        repo = project.repo
        scope = _set(handle.scope)

        def emit(type: EventType, data: dict[str, Any]) -> None:
            self._publish(handle, type, **data)

        try:
            counts = await progress_counts(repo, scope)
            self._publish(
                handle,
                "job.started",
                engine=config.engine.id,
                model=config.engine.model,
                scope=handle.scope,
                blocks=[block.id for block in blocks],
                **progress_data(counts),
            )
            stage = TranslateStage(
                repo=repo,
                engine=engine,
                config=config,
                glossary=project.load_glossary(),
                job_id=handle.job_id,
                emit=emit,
                notes=notes,
                embedder=self._context_embedder(config),
            )
            try:
                outcome = await stage.run_chunk(Chunk(tuple(blocks)))
            except Exception as exc:
                if not isinstance(exc, RateLimited | AuthRequired):
                    logger.exception(
                        "retranslation job %d of %s failed", handle.job_id, project.slug
                    )
                await repo.reset_stale_in_progress()
                reason = f"{type(exc).__name__}: {exc}"[:_MAX_REASON_CHARS]
                await repo.update_job_status(handle.job_id, JobStatus.FAILED, reason=reason)
                counts = await progress_counts(repo, scope)
                self._publish(handle, "job.failed", error=reason, **progress_data(counts))
                raise
            error = None
            if outcome.failed:
                error = (await repo.get_block(outcome.failed[0])).error
            record = await repo.update_job_status(handle.job_id, JobStatus.COMPLETED)
            counts = await progress_counts(repo, scope)
            self._publish(handle, "job.completed", **progress_data(counts))
            return RetranslateOutcome(
                job=record, done=outcome.done, failed=outcome.failed, error=error
            )
        finally:
            _release(handle)

    async def shutdown(self) -> None:
        """Stop every task at once (like a crash: the next start recovers the projects)."""
        tasks: list[asyncio.Task[Any]] = []
        for handle in self._handles.values():
            for task in (handle.task, handle.timer):
                if task is not None and not task.done():
                    task.cancel()
                    tasks.append(task)
        for run in self._analyses.values():
            if run.task is not None and not run.task.done():
                run.task.cancel()
                tasks.append(run.task)
        await asyncio.gather(*tasks, return_exceptions=True)
        self._handles.clear()

    # ------------------------------------------------------------ internals

    def _lock(self, project: Project) -> ProjectLock:
        """Take the project's lock (raises :class:`ProjectLockedError` if it is taken)."""
        return ProjectLock(project.paths.lock, project.slug).acquire()

    def _check_not_running(self, project: Project) -> None:
        handle = self.handle(project)
        if handle is not None and handle.running:
            raise JobAlreadyRunning(project.slug, handle.job_id)
        if self.is_analyzing(project):
            raise AnalysisRunning(project.slug)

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
        try:
            return await self._run_job(handle, config, engine)
        finally:
            _release(handle)

    async def _run_job(
        self, handle: JobHandle, config: PipelineConfig, engine: Engine
    ) -> JobRecord:
        project = handle.project
        repo = project.repo
        scope = _set(handle.scope)

        def emit(type: EventType, data: dict[str, Any]) -> None:
            self._publish(handle, type, **data)

        engines = _EngineSet(self._engine_factory, config, engine)
        try:
            config = await self._analyze_first(handle, config, engines)
            await self._suggest_metadata_first(handle, config, engines)
            glossary = project.load_glossary()
            runner = PipelineRunner(
                repo=repo,
                engine=engine,
                config=config,
                glossary=glossary,
                job_id=handle.job_id,
                emit=emit,
                scope=handle.scope,
                should_stop=lambda: handle.stop is not None,
                embedder=self._context_embedder(config),
            )
            async with self._timed(handle, "translate"):
                outcome = await runner.run()
            if outcome == "completed" and config.stages.review.enabled:
                async with self._timed(handle, "review"):
                    outcome = await self._review(handle, config, engines, glossary)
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

    @asynccontextmanager
    async def _timed(self, handle: JobHandle, stage: TimedStage) -> AsyncGenerator[None]:
        """Record how long ``stage`` runs (``stage_times``): a pause, a failure or a stop
        ends the run too."""
        repo = handle.project.repo
        run_id = await repo.start_stage(handle.job_id, stage)
        try:
            yield
        finally:
            await repo.end_stage(run_id)

    async def _analyze_first(
        self, handle: JobHandle, config: PipelineConfig, engines: _EngineSet
    ) -> PipelineConfig:
        """Run the analysis when it is enabled and has not run yet; returns the config with
        the new style notes (the rest of the job's config is kept)."""
        project = handle.project
        if not config.stages.analyze.enabled:
            return config
        if (await project.repo.project_info()).analyzed_at is not None:
            return config
        self._publish(handle, "stage.started", stage="analyze")
        stage_config = stage_engine_config(config, "analyze")
        try:
            async with self._timed(handle, "analyze"):
                result = await run_analysis(
                    project,
                    engines.get(stage_config),
                    stage_config,
                    clock=self._clock,
                    embedder=self._analysis_embedder(config),
                )
        except (RateLimited, AuthRequired):
            raise
        except EngineError as exc:
            logger.warning("analysis of %s failed: %s", project.slug, exc)
            self._publish(
                handle,
                "stage.failed",
                stage="analyze",
                error=exc.message,
                kind=type(exc).__name__,
            )
            return config
        self._publish(
            handle,
            "stage.completed",
            stage="analyze",
            added=len(result.added),
            proposed=result.proposed,
        )
        analyze = config.stages.analyze.model_copy(
            update={
                "style_notes": result.style_notes,
                "dialogue": result.dialogue,
                "source_dialogue": result.source_dialogue,
            }
        )
        stages = config.stages.model_copy(update={"analyze": analyze})
        return config.model_copy(update={"stages": stages})

    async def _suggest_metadata_first(
        self, handle: JobHandle, config: PipelineConfig, engines: _EngineSet
    ) -> None:
        """Ask for the title and authors in the target language when none are stored. Engine
        errors are reported (``stage.failed``) and never stop the job."""
        project = handle.project
        if await project.repo.book_metadata(config.target_language) is not None:
            return
        self._publish(handle, "stage.started", stage="metadata")
        stage_config = stage_engine_config(config, "analyze")
        try:
            async with self._timed(handle, "analyze"):
                outcome = await suggest_metadata(
                    project, engines.get(stage_config), stage_config, mode="insert"
                )
        except EngineError as exc:
            logger.warning("title suggestion for %s failed: %s", project.slug, exc)
            self._publish(
                handle,
                "stage.failed",
                stage="metadata",
                error=exc.message,
                kind=type(exc).__name__,
            )
            return
        record = outcome.record
        self._publish(
            handle,
            "stage.completed",
            stage="metadata",
            title=None if record is None else record.title,
            authors=None if record is None else record.authors,
            saved=record is not None,
        )

    async def _review(
        self,
        handle: JobHandle,
        config: PipelineConfig,
        engines: _EngineSet,
        glossary: Sequence[GlossaryEntry],
    ) -> RunOutcome:
        repo = handle.project.repo
        engine = engines.get(config)
        review_config = stage_engine_config(config, "review")
        llm_pass = config.stages.review.llm_pass
        self._publish(handle, "stage.started", stage="review", llm_pass=llm_pass)
        embedder = self._context_embedder(config)

        async def repair(block: BlockRecord, note: str) -> Draft | None:
            # A block the review reports with a passage left out or untranslated: translated
            # again, alone, with the translation engine; the review keeps it or not.
            stage = TranslateStage(
                repo=repo,
                engine=engine,
                config=config,
                glossary=glossary,
                job_id=handle.job_id,
                emit=lambda type, data: self._publish(handle, type, **data),
                notes={block.id: note},
                embedder=embedder,
            )
            return await stage.draft(block)

        stage = ReviewPass(
            repo=repo,
            engine=engines.get(review_config),
            config=review_config,
            glossary=glossary,
            context=qa_context(
                config,
                await repo.project_info(),
                glossary,
                embedder=self._embedder_factory(config),
            ),
            job_id=handle.job_id,
            emit=lambda type, data: self._publish(handle, type, **data),
            should_stop=lambda: handle.stop is not None,
            repair=repair,
        )
        result = await stage.run(handle.scope)
        summary = await repo.finding_summary()
        self._publish(
            handle,
            "stage.completed",
            stage="review",
            llm_pass=llm_pass,
            checked=0 if result.qa is None else result.qa.checked,
            findings=summary.total,
            flagged=summary.blocks,
            sent=result.sent,
            revised=len(result.revised),
            confirmed=len(result.confirmed),
            discarded=len(result.discarded),
            followup=result.followup_sent,
            unresolved=len(result.unresolved),
            edits_applied=result.edits_applied,
            edits_rejected=dict(result.edits_rejected),
            repaired=len(result.repaired),
            repair_failed=len(result.repair_failed),
        )
        return "stopped" if result.stopped else "completed"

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


def _release(handle: JobHandle) -> None:
    lock, handle.lock = handle.lock, None
    if lock is not None:
        lock.release()


def _set(scope: list[int] | None) -> set[int] | None:
    return None if scope is None else set(scope)


def _stored_scope(job: JobRecord) -> list[int] | None:
    raw: object = job.config.get("scope")
    if not isinstance(raw, list):
        return None
    return [item for item in cast("list[object]", raw) if isinstance(item, int)]
