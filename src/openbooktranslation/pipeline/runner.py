"""Run the translate stage over a project's pending and failed blocks.

The runner plans chunks once (from the blocks that are ``pending`` or ``failed`` when it
starts), then feeds them to ``engine.concurrency`` workers. Workers translate different
documents (chapters) at once, each one its chunks in order, so every chunk still gets the
text just before it as context (:mod:`~openbooktranslation.pipeline.scheduler`). Between
chunks it checks whether a stop (pause or cancel) was requested: in-flight chunks always
finish, then it stops.

Every ``chunk.completed`` gets two more fields for the speed estimate: ``elapsed_ms``, the
wall time its worker spent since its previous ``chunk.completed`` (or since it started), so
time spent on failed chunks counts too; and ``workers``, the workers still running. The
speed is then ``workers * tokens / elapsed`` over recent chunks, which stays right with
parallel requests, whose answers arrive in bursts.

:class:`RateLimited` and :class:`AuthRequired` stop the dispatch of new chunks; once the
in-flight chunks are done, the first such error is raised for the job manager to pause the
job. Any other unexpected error stops the run the same way and is re-raised.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Iterable, Sequence
from contextvars import ContextVar
from typing import Any, Literal

from openbooktranslation.embeddings.base import Embedder
from openbooktranslation.engines.base import Engine
from openbooktranslation.engines.errors import AuthRequired, RateLimited
from openbooktranslation.pipeline.chunker import make_chunks
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.events import EventType
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.scheduler import ChunkScheduler, Lane
from openbooktranslation.pipeline.stages.translate import Emit, TranslateStage
from openbooktranslation.storage.repository import BlockRecord, Repository, StatusCounts

logger = logging.getLogger(__name__)

RunOutcome = Literal["completed", "stopped"]

_busy_since: ContextVar[float] = ContextVar("busy_since")
"""When the current worker started, or last completed a chunk (each worker is a task)."""


def scoped_counts(
    overall: StatusCounts, documents: Iterable[tuple[int, StatusCounts]], scope: set[int] | None
) -> StatusCounts:
    """``overall``, or the sum over the documents in ``scope``."""
    if scope is None:
        return overall
    totals: dict[str, int] = {}
    for idx, counts in documents:
        if idx in scope:
            for name in ("pending", "in_progress", "done", "failed", "edited"):
                totals[name] = totals.get(name, 0) + getattr(counts, name)
    return StatusCounts.model_validate(totals)


async def progress_counts(repo: Repository, scope: set[int] | None) -> StatusCounts:
    progress = await repo.progress()
    return scoped_counts(
        progress.overall, ((doc.idx, doc.counts) for doc in progress.documents), scope
    )


def progress_data(counts: StatusCounts) -> dict[str, int]:
    """The payload of ``job.progress`` (and of the terminal events)."""
    return {
        "done": counts.done + counts.edited,
        "failed": counts.failed,
        "pending": counts.pending + counts.in_progress,
        "total": counts.total,
    }


class PipelineRunner:
    """One run of the translate stage for one job."""

    def __init__(
        self,
        *,
        repo: Repository,
        engine: Engine,
        config: PipelineConfig,
        glossary: Sequence[GlossaryEntry],
        job_id: int,
        emit: Emit,
        scope: Iterable[int] | None = None,
        should_stop: Callable[[], bool] = lambda: False,
        embedder: Embedder | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.repo = repo
        self.config = config
        self.scope = None if scope is None else set(scope)
        self._emit = emit
        self._should_stop = should_stop
        self._clock = clock
        self._stage = TranslateStage(
            repo=repo,
            engine=engine,
            config=config,
            glossary=glossary,
            job_id=job_id,
            emit=self._stage_emit,
            embedder=embedder,
        )
        self._workers = 0
        self._halt: BaseException | None = None
        self.chunks_total = 0
        self.chunks_done = 0

    async def run(self) -> RunOutcome:
        """Translate every pending or failed block in scope.

        Returns ``completed`` when every planned chunk was processed (blocks may have
        failed), ``stopped`` when a stop request ended the run early.
        """
        pending = await self.repo.pending_blocks(self.scope)
        chunks = make_chunks(pending, self.config.stages.translate.chunk_tokens)
        self.chunks_total = len(chunks)
        logger.info("translating %d block(s) in %d chunk(s)", len(pending), len(chunks))
        await self._progress()
        scheduler = ChunkScheduler(chunks)
        workers = min(self.config.engine.concurrency, len(chunks))
        self._workers = workers
        async with asyncio.TaskGroup() as group:
            for _ in range(workers):
                group.create_task(self._worker(scheduler))
        if scheduler.splits:
            logger.info("split a long chapter %d time(s) for idle workers", scheduler.splits)
        if self._halt is not None:
            raise self._halt
        return "completed" if self.chunks_done == self.chunks_total else "stopped"

    async def _worker(self, scheduler: ChunkScheduler[BlockRecord]) -> None:
        _busy_since.set(self._clock())
        try:
            await self._work(scheduler)
        finally:
            self._workers -= 1

    async def _work(self, scheduler: ChunkScheduler[BlockRecord]) -> None:
        lane: Lane[BlockRecord] | None = None
        while self._halt is None and not self._should_stop():
            if not lane:
                lane = scheduler.lane()
                if lane is None:
                    return
            chunk = lane.take()
            try:
                await self._stage.run_chunk(chunk)
            except (RateLimited, AuthRequired) as exc:
                logger.info("pausing: %s", exc)
                self._halt = self._halt or exc
                return
            except Exception as exc:
                logger.exception("chunk %s..%s crashed", chunk.ids[0], chunk.ids[-1])
                self._halt = self._halt or exc
                return
            self.chunks_done += 1
            await self._progress()

    def _stage_emit(self, type: EventType, data: dict[str, Any]) -> None:
        if type == "chunk.completed":
            now = self._clock()
            since = _busy_since.get(now)
            _busy_since.set(now)
            data = {
                **data,
                "elapsed_ms": max(0, round((now - since) * 1000)),
                "workers": self._workers,
            }
        self._emit(type, data)

    async def _progress(self) -> None:
        counts = await progress_counts(self.repo, self.scope)
        data: dict[str, Any] = progress_data(counts)
        event: EventType = "job.progress"
        self._emit(event, data)
