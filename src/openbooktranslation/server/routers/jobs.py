"""Jobs: start, list, pause, resume, cancel, and the live event stream (SSE).

Job ids are numbered per project (each project has its own database), so job routes live under
``/api/projects/{slug}/jobs/{job_id}``.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Header, Query
from fastapi.responses import StreamingResponse

from openbooktranslation.pipeline.jobs import JobNotRunning
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, FieldError
from openbooktranslation.server.schemas import JobEvent, JobOut, JobSnapshot, StartJobIn
from openbooktranslation.server.sse import job_event_stream
from openbooktranslation.server.state import ProjectDep, StateDep
from openbooktranslation.storage.repository import JobStatus

router = APIRouter(tags=["jobs"], responses=ERROR_RESPONSES)


@router.post("/projects/{slug}/jobs", status_code=201)
async def start_job(
    project: ProjectDep,
    state: StateDep,
    body: Annotated[StartJobIn | None, Body()] = None,
) -> JobOut:
    """Start translating the pending and failed blocks (of ``scope``, or the whole book).

    409 ``job_running`` when the project already has a running job, ``project_locked`` when
    another process (e.g. ``obt translate``) works on it.
    """
    scope = None if body is None else body.scope
    if scope is not None:
        known = {doc.idx for doc in await project.repo.documents()}
        unknown = sorted(set(scope) - known)
        if not scope or unknown:
            message = f"unknown document index(es): {unknown}" if unknown else "empty scope"
            field = FieldError(path="scope", message=message, type="value_error")
            raise ApiError(422, "validation_error", message, fields=[field])
    job = await state.manager.start(project, scope)
    return JobOut.of(job)


@router.get("/projects/{slug}/jobs")
async def list_jobs(project: ProjectDep) -> list[JobOut]:
    """Every job of the project, newest first."""
    return [JobOut.of(job) for job in await project.repo.jobs()]


@router.get("/projects/{slug}/jobs/{job_id}")
async def get_job(project: ProjectDep, job_id: int) -> JobOut:
    return JobOut.of(await project.repo.get_job(job_id))


def _require_running(state: StateDep, project: ProjectDep, job_id: int) -> None:
    handle = state.manager.handle(project)
    if handle is None or handle.job_id != job_id or not handle.running:
        raise JobNotRunning(project.slug)


@router.post("/projects/{slug}/jobs/{job_id}/pause", status_code=202)
async def pause_job(project: ProjectDep, state: StateDep, job_id: int) -> JobOut:
    """Ask the running job to pause after its in-flight chunks (``job.paused`` follows)."""
    job = await project.repo.get_job(job_id)
    _require_running(state, project, job_id)
    await state.manager.pause(project)
    return JobOut.of(job)


@router.post("/projects/{slug}/jobs/{job_id}/resume")
async def resume_job(project: ProjectDep, state: StateDep, job_id: int) -> JobOut:
    """Resume a paused job (the project's latest job) with the current pipeline config."""
    job = await project.repo.get_job(job_id)
    latest = await project.repo.latest_job()
    if job.status is not JobStatus.PAUSED or latest is None or latest.id != job_id:
        raise ApiError(409, "job_not_paused", f"job {job_id} is not the paused job")
    return JobOut.of(await state.manager.resume(project))


@router.post("/projects/{slug}/jobs/{job_id}/cancel", status_code=202)
async def cancel_job(project: ProjectDep, state: StateDep, job_id: int) -> JobOut:
    """Cancel a running job (after its in-flight chunks) or a paused one (at once)."""
    job = await project.repo.get_job(job_id)
    handle = state.manager.handle(project)
    if handle is not None and handle.running:
        _require_running(state, project, job_id)
    elif job.status is not JobStatus.PAUSED:
        raise JobNotRunning(project.slug)
    record = await state.manager.cancel(project)
    return JobOut.of(record or job)


@router.get(
    "/projects/{slug}/jobs/{job_id}/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": (
                "Server-sent events: first a `snapshot` (JobSnapshot), then job events "
                "(JobEvent; `event` is the type, `id` a resumable id), with `: heartbeat` "
                "comments every 15 s. Ends after `job.completed`, `job.failed` or "
                "`job.cancelled`."
            ),
            "content": {
                "text/event-stream": {
                    "schema": {
                        "oneOf": [
                            {"$ref": "#/components/schemas/JobSnapshot"},
                            {"$ref": "#/components/schemas/JobEvent"},
                        ]
                    }
                }
            },
        }
    },
)
async def job_events(
    project: ProjectDep,
    state: StateDep,
    job_id: int,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    last_event_id_query: Annotated[
        str | None,
        Query(
            alias="last_event_id",
            description="Like the Last-Event-ID header, for clients that cannot set it.",
        ),
    ] = None,
) -> StreamingResponse:
    """The job's live event stream (``text/event-stream``)."""
    await project.repo.get_job(job_id)  # 404 before the stream starts
    stream = job_event_stream(
        project=project,
        job_id=job_id,
        manager=state.manager,
        bus=state.bus,
        run_id=state.run_id,
        last_event_id=last_event_id or last_event_id_query,
        heartbeat_interval=state.options.heartbeat_interval,
        sleep=state.sleep,
        stopping=state.stopping,
    )
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


SSE_MODELS = (JobSnapshot, JobEvent)
"""Models only referenced by the SSE route's documentation; added to the OpenAPI schema."""
