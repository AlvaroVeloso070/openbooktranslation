"""Server-sent events for one job (``GET /api/projects/{slug}/jobs/{id}/events``), and for the
engine setup tasks (an install, an Ollama model download: :func:`task_event_stream`).

The stream is:

1. a ``snapshot`` message (no ``id``): the job row, its progress counts, whether this server
   runs it and, on a new connection, the job's recent ``chunk.completed``, ``review.progress``,
   ``stage.*`` and lifecycle events (:func:`recent_events`), so a late subscriber catches up at
   once: speed, the review's progress and the running stage included;
2. when the request has a ``Last-Event-ID`` from this server run, the job's events after it,
   replayed from the bus's in-memory ring buffer;
3. live events (``event:`` is the event type, ``id:`` is ``<run>-<seq>``, ``data:`` the event
   JSON);
4. a ``: heartbeat`` comment after every :data:`HEARTBEAT_INTERVAL` seconds without events.

The stream ends after a terminal event (``job.completed``, ``job.failed``,
``job.cancelled``), or right after the snapshot when the job has already ended. A paused job
keeps its stream open, since it can be resumed. Event ids carry a per-server-run prefix: after
a restart the bus counts from 1 again, so an id from an earlier run is ignored (the snapshot
covers the gap).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from typing import Any

from openbooktranslation.engines.install.log import FINISHED, TaskLog
from openbooktranslation.pipeline.events import TERMINAL_EVENTS, Event, EventBus, EventType
from openbooktranslation.pipeline.jobs import JobManager
from openbooktranslation.pipeline.runner import progress_counts, progress_data
from openbooktranslation.server.schemas import JobEvent, JobOut, JobProgressCounts, JobSnapshot
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import TERMINAL_JOB_STATUSES

HEARTBEAT_INTERVAL = 15.0
RETRY_MS = 3000
RECENT_CHUNKS = 32
"""How many ``chunk.completed`` (and ``review.progress``) events a new subscriber gets in its
snapshot (the web UI measures the speed over the last 24)."""
SNAPSHOT_EVENTS: frozenset[EventType] = frozenset(
    {
        "chunk.completed",
        "review.progress",
        "job.started",
        "job.paused",
        "job.resumed",
        "stage.started",
        "stage.completed",
        "stage.failed",
    }
)
"""The events a new subscriber gets in its snapshot: the chunks translated and reviewed with the
pauses to leave out (the speeds), and the stages (what runs now)."""
SleepFn = Callable[[float], Awaitable[None]]


def sse_message(data: str, *, event: str | None = None, id: str | None = None) -> str:
    lines: list[str] = []
    if id is not None:
        lines.append(f"id: {id}")
    if event is not None:
        lines.append(f"event: {event}")
    lines.extend(f"data: {line}" for line in data.split("\n"))
    return "\n".join(lines) + "\n\n"


HEARTBEAT = ": heartbeat\n\n"


def event_id(run_id: str, event: Event) -> str:
    return f"{run_id}-{event.seq}"


def parse_last_event_id(value: str | None, run_id: str) -> int | None:
    """The bus sequence number in ``Last-Event-ID``, if it comes from this server run."""
    if not value:
        return None
    run, _, seq = value.strip().rpartition("-")
    if run != run_id or not seq.isdigit():
        return None
    return int(seq)


def recent_events(
    bus: EventBus, *, project: str, job_id: int, chunks: int = RECENT_CHUNKS
) -> list[Event]:
    """The job's kept :data:`SNAPSHOT_EVENTS`, oldest first, from its ``chunks``-th last
    ``chunk.completed`` on (a pause before that one no longer matters), with only the last
    ``chunks`` ``review.progress``."""
    kept, _complete = bus.since(0, project=project, job_id=job_id)
    events = [event for event in kept if event.type in SNAPSHOT_EVENTS]
    starts = [i for i, event in enumerate(events) if event.type == "chunk.completed"]
    if len(starts) > chunks:
        events = events[starts[-chunks] :]
    reviewed = [i for i, event in enumerate(events) if event.type == "review.progress"]
    dropped = set(reviewed[:-chunks])
    return [event for i, event in enumerate(events) if i not in dropped]


async def job_snapshot(
    project: Project, job_id: int, manager: JobManager, recent: Sequence[Event] = ()
) -> JobSnapshot:
    job = await project.repo.get_job(job_id)
    out = JobOut.of(job)
    scope = None if out.scope is None else set(out.scope)
    counts = progress_data(await progress_counts(project.repo, scope))
    handle = manager.handle(project)
    running = handle is not None and handle.job_id == job_id and handle.running
    return JobSnapshot(
        project=project.slug,
        job=out,
        progress=JobProgressCounts(**counts),
        running=running,
        recent_events=[JobEvent.model_validate(event.model_dump()) for event in recent],
    )


async def job_event_stream(
    *,
    project: Project,
    job_id: int,
    manager: JobManager,
    bus: EventBus,
    run_id: str,
    last_event_id: str | None = None,
    heartbeat_interval: float = HEARTBEAT_INTERVAL,
    sleep: SleepFn = asyncio.sleep,
    stopping: asyncio.Event | None = None,
) -> AsyncIterator[str]:
    """The SSE text of one job's stream (see the module docstring).

    ``stopping`` ends the stream when it is set (server shutdown), so open streams do not hold
    the shutdown up.
    """
    subscription = bus.subscribe(project=project.slug)
    after = parse_last_event_id(last_event_id, run_id)
    # Taken right after subscribing, with no await between: the kept events and the ones queued
    # for this subscription do not overlap.
    recent = recent_events(bus, project=project.slug, job_id=job_id) if after is None else []
    getter: asyncio.Future[Event] | None = None
    ticker: asyncio.Future[Any] | None = None
    stop = asyncio.ensure_future((stopping or asyncio.Event()).wait())
    try:
        snapshot = await job_snapshot(project, job_id, manager, recent)
        yield f"retry: {RETRY_MS}\n" + sse_message(snapshot.model_dump_json(), event="snapshot")
        if snapshot.job.status in TERMINAL_JOB_STATUSES:
            return

        last_seq = 0
        if after is not None:
            replay, _complete = bus.since(after, project=project.slug, job_id=job_id)
            for event in replay:
                last_seq = event.seq
                yield _event_message(run_id, event)
                if event.type in TERMINAL_EVENTS:
                    return

        while True:
            if getter is None:
                getter = asyncio.ensure_future(subscription.get())
            ticker = asyncio.ensure_future(sleep(heartbeat_interval))
            done, _ = await asyncio.wait(
                {getter, ticker, stop}, return_when=asyncio.FIRST_COMPLETED
            )
            if stop in done:
                return
            if getter not in done:
                yield HEARTBEAT
                continue
            ticker.cancel()
            event = getter.result()
            getter = None
            if event.job_id != job_id or event.seq <= last_seq:
                continue
            last_seq = event.seq
            yield _event_message(run_id, event)
            if event.type in TERMINAL_EVENTS:
                return
    finally:
        for future in (getter, ticker, stop):
            if future is not None:
                future.cancel()
        subscription.close()


def _event_message(run_id: str, event: Event) -> str:
    return sse_message(event.model_dump_json(), event=event.type, id=event_id(run_id, event))


# ---------------------------------------------------------------- setup tasks (E15)


def parse_task_event_id(value: str | None, task_id: str) -> int:
    """The ``seq`` in a ``Last-Event-ID`` of the form ``<task id>-<seq>`` (0: start over)."""
    if not value:
        return 0
    task, _, seq = value.strip().rpartition("-")
    if task != task_id or not seq.isdigit():
        return 0
    return int(seq)


async def task_event_stream(
    log: TaskLog[Any],
    *,
    task_id: str,
    last_event_id: str | None = None,
    heartbeat_interval: float = HEARTBEAT_INTERVAL,
    sleep: SleepFn = asyncio.sleep,
    stopping: asyncio.Event | None = None,
) -> AsyncIterator[str]:
    """The SSE text of a setup task's log (an install, a model download).

    Each event goes out with ``event: <type>`` and ``id: <task id>-<seq>``; the events after
    ``Last-Event-ID`` (or all those still buffered) come first. A ``: heartbeat`` comment
    follows every ``heartbeat_interval`` seconds of silence. The stream ends after the
    ``finished`` event, or when ``stopping`` is set (server shutdown).
    """
    after = parse_task_event_id(last_event_id, task_id)
    getter: asyncio.Future[list[Any]] | None = None
    ticker: asyncio.Future[Any] | None = None
    stop = asyncio.ensure_future((stopping or asyncio.Event()).wait())
    first = True
    try:
        while True:
            if getter is None:
                getter = asyncio.ensure_future(log.next_events(after))
            ticker = asyncio.ensure_future(sleep(heartbeat_interval))
            done, _ = await asyncio.wait(
                {getter, ticker, stop}, return_when=asyncio.FIRST_COMPLETED
            )
            if stop in done:
                return
            if getter not in done:
                yield HEARTBEAT
                continue
            ticker.cancel()
            events = getter.result()
            getter = None
            if not events:
                return
            for event in events:
                after = event.seq
                message = sse_message(
                    event.model_dump_json(), event=event.type, id=f"{task_id}-{event.seq}"
                )
                yield (f"retry: {RETRY_MS}\n" + message) if first else message
                first = False
                if event.type == FINISHED:
                    return
    finally:
        for future in (getter, ticker, stop):
            if future is not None:
                future.cancel()
