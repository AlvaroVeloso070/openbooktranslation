"""Jobs over HTTP with the fake engine, and their SSE event streams.

Streams are read through the ASGI transport, which hands the body over once the stream ends,
so each test runs the request in a task and drives the job meanwhile. The SSE heartbeat sleep
is a :class:`FakeSleep`: its first call tells the test that the stream is live (snapshot sent,
subscribed), and releasing it produces exactly one heartbeat.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from openbooktranslation.engines.base import TranslationRequest
from openbooktranslation.engines.errors import RateLimited
from openbooktranslation.pipeline.events import EventBus
from openbooktranslation.pipeline.jobs import JobManager
from openbooktranslation.server.sse import (
    SNAPSHOT_EVENTS,
    job_event_stream,
    parse_last_event_id,
    recent_events,
    sse_message,
)
from openbooktranslation.storage.project import Project

from .conftest import Api, FakeSleep, parse_sse, wait_until_idle


class Gate:
    """Holds engine calls until opened (``hold`` call numbers), optionally failing one."""

    def __init__(self, hold: set[int] | None = None) -> None:
        self.hold = hold if hold is not None else {1}
        self.opened = asyncio.Event()
        self.reached = asyncio.Event()
        self.fail: dict[int, Exception] = {}

    async def __call__(self, call: int, _req: TranslationRequest) -> None:
        if call in self.fail:
            raise self.fail[call]
        if call in self.hold:
            self.reached.set()
            await self.opened.wait()


def events_url(project: Project, job_id: int) -> str:
    return f"/api/projects/{project.slug}/jobs/{job_id}/events"


async def read_stream(api: Api, url: str, **headers: str) -> list[dict[str, str]]:
    response = await api.client.get(url, headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    return parse_sse(response.text)


def payload(message: dict[str, str]) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(message["data"])
    return data


async def start(api: Api, project: Project, **body: Any) -> dict[str, Any]:
    response = await api.client.post(f"/api/projects/{project.slug}/jobs", json=body or None)
    assert response.status_code == 201, response.text
    job: dict[str, Any] = response.json()
    return job


# ---------------------------------------------------------------- start and stream


async def test_start_then_the_stream_has_snapshot_progress_and_completion(
    api: Api, tmp_path: Path
) -> None:
    project = await api.import_md(tmp_path)
    gate = Gate()
    api.engine.hook = gate

    job = await start(api, project)
    assert job["status"] == "running"
    assert (job["engine"], job["scope"]) == ("fake", None)
    stream = asyncio.create_task(read_stream(api, events_url(project, job["id"])))
    await api.sleep.wait_for_calls(1)  # the stream is live
    await asyncio.wait_for(gate.reached.wait(), 10)
    running = (await api.client.get(f"/api/projects/{project.slug}")).json()["durations"]
    gate.opened.set()
    messages = await asyncio.wait_for(stream, 10)
    durations = (await api.client.get(f"/api/projects/{project.slug}")).json()["durations"]

    # The translation runs: its time so far is not in the sums yet.
    assert (running["current_stage"], running["translate_ms"]) == ("translate", 0)
    assert running["current_started_at"] is not None
    assert durations["current_stage"] is None
    assert durations["translate_ms"] >= 0
    snapshot = messages[0]
    assert snapshot["event"] == "snapshot"
    assert "id" not in snapshot
    assert snapshot["retry"] == "3000"
    state = payload(snapshot)
    assert state["job"]["id"] == job["id"]
    assert state["job"]["status"] == "running"
    assert state["running"] is True
    assert state["progress"] == {"done": 0, "failed": 0, "pending": 7, "total": 7}

    types = [m["event"] for m in messages[1:]]
    assert "job.progress" in types
    assert "chunk.completed" in types
    assert types[-1] == "job.completed"
    completed = payload(messages[-1])
    assert completed["data"] == {"done": 7, "failed": 0, "pending": 0, "total": 7}
    assert completed["job_id"] == job["id"]
    assert completed["project"] == project.slug
    # Ids are "<run>-<seq>" and increase.
    seqs = [int(m["id"].rsplit("-", 1)[1]) for m in messages[1:]]
    assert seqs == sorted(seqs)
    assert seqs == [payload(m)["seq"] for m in messages[1:]]


async def test_a_second_start_is_a_409(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    gate = Gate()
    api.engine.hook = gate
    first = await start(api, project)

    response = await api.client.post(f"/api/projects/{project.slug}/jobs")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "job_running"
    assert str(first["id"]) in response.json()["error"]["message"]
    gate.opened.set()
    await wait_until_idle(api, project)


async def test_a_scope_limits_the_job_to_documents(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    job = await start(api, project, scope=[1])
    await wait_until_idle(api, project)

    assert job["scope"] == [1]
    progress = (await project.repo.progress()).documents
    assert (progress[0].counts.pending, progress[1].counts.done) == (4, 3)


@pytest.mark.parametrize("scope", [[7], []])
async def test_a_bad_scope_is_a_422(api: Api, tmp_path: Path, scope: list[int]) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.post(f"/api/projects/{project.slug}/jobs", json={"scope": scope})

    assert response.status_code == 422
    assert [f["path"] for f in response.json()["error"]["fields"]] == ["scope"]
    assert await project.repo.jobs() == []


async def test_jobs_are_listed_newest_first(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    first = await start(api, project, scope=[0])
    await wait_until_idle(api, project)
    second = await start(api, project, scope=[1])
    await wait_until_idle(api, project)

    jobs = (await api.client.get(f"/api/projects/{project.slug}/jobs")).json()
    one = (await api.client.get(f"/api/projects/{project.slug}/jobs/{first['id']}")).json()

    assert [job["id"] for job in jobs] == [second["id"], first["id"]]
    assert {job["status"] for job in jobs} == {"completed"}
    assert one["finished_at"] is not None
    missing = await api.client.get(f"/api/projects/{project.slug}/jobs/999")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "job_not_found"


# ---------------------------------------------------------------- pause / resume / cancel


async def test_pause_and_resume_through_the_api(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    gate = Gate()
    api.engine.hook = gate
    job = await start(api, project)
    await gate.reached.wait()

    paused = await api.client.post(f"/api/projects/{project.slug}/jobs/{job['id']}/pause")
    gate.opened.set()
    await wait_until_idle(api, project)

    assert paused.status_code == 202
    record = (await api.client.get(f"/api/projects/{project.slug}/jobs/{job['id']}")).json()
    assert (record["status"], record["reason"]) == ("paused", "user")
    assert (await project.repo.progress()).overall.done == 4  # the in-flight chunk finished

    resumed = await api.client.post(f"/api/projects/{project.slug}/jobs/{job['id']}/resume")
    await wait_until_idle(api, project)

    assert resumed.status_code == 200
    assert resumed.json()["id"] == job["id"]
    assert resumed.json()["status"] == "running"
    final = (await api.client.get(f"/api/projects/{project.slug}/jobs/{job['id']}")).json()
    assert final["status"] == "completed"
    assert (await project.repo.progress()).overall.done == 7


async def test_control_requests_for_the_wrong_state_are_409(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    job = await start(api, project)
    await wait_until_idle(api, project)
    base = f"/api/projects/{project.slug}/jobs/{job['id']}"

    pause = await api.client.post(f"{base}/pause")
    resume = await api.client.post(f"{base}/resume")
    cancel = await api.client.post(f"{base}/cancel")

    assert [r.status_code for r in (pause, resume, cancel)] == [409, 409, 409]
    assert pause.json()["error"]["code"] == "job_not_running"
    assert resume.json()["error"]["code"] == "job_not_paused"
    assert cancel.json()["error"]["code"] == "job_not_running"
    assert (await api.client.post(f"/api/projects/{project.slug}/jobs/42/pause")).status_code == 404


async def test_pausing_another_job_than_the_running_one_is_409(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    old = await start(api, project, scope=[0])
    await wait_until_idle(api, project)
    gate = Gate()
    api.engine.hook = gate
    await start(api, project, scope=[1])

    pause = await api.client.post(f"/api/projects/{project.slug}/jobs/{old['id']}/pause")
    cancel = await api.client.post(f"/api/projects/{project.slug}/jobs/{old['id']}/cancel")

    assert (pause.status_code, cancel.status_code) == (409, 409)
    gate.opened.set()
    await wait_until_idle(api, project)


async def test_cancel_a_running_job(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    gate = Gate()
    api.engine.hook = gate
    job = await start(api, project)
    stream = asyncio.create_task(read_stream(api, events_url(project, job["id"])))
    await api.sleep.wait_for_calls(1)

    response = await api.client.post(f"/api/projects/{project.slug}/jobs/{job['id']}/cancel")
    gate.opened.set()
    messages = await asyncio.wait_for(stream, 10)

    assert response.status_code == 202
    assert messages[-1]["event"] == "job.cancelled"
    assert (await project.repo.get_job(job["id"])).status == "cancelled"


async def test_a_scripted_rate_limit_pauses_with_resume_after(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    gate = Gate()
    gate.fail[2] = RateLimited("usage limit reached", retry_after=30)
    api.engine.hook = gate
    job = await start(api, project)
    stream = asyncio.create_task(read_stream(api, events_url(project, job["id"])))
    await api.sleep.wait_for_calls(1)
    gate.opened.set()
    await wait_until_idle(api, project)

    # A paused job keeps its stream open; cancelling it ends the stream.
    record = (await api.client.get(f"/api/projects/{project.slug}/jobs/{job['id']}")).json()
    cancel = await api.client.post(f"/api/projects/{project.slug}/jobs/{job['id']}/cancel")
    messages = await asyncio.wait_for(stream, 10)

    assert (record["status"], record["reason"]) == ("paused", "rate_limited")
    assert record["resume_after"] == "2026-12-04T12:00:30Z"
    paused = next(m for m in messages if m.get("event") == "job.paused")
    data = payload(paused)["data"]
    assert data["reason"] == "rate_limited"
    assert data["resume_after"] == "2026-12-04T12:00:30+00:00"
    assert data["message"] == "usage limit reached"
    assert cancel.status_code == 202
    assert cancel.json()["status"] == "cancelled"
    assert messages[-1]["event"] == "job.cancelled"


# ---------------------------------------------------------------- SSE details


async def test_a_heartbeat_follows_each_quiet_interval(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    gate = Gate()
    api.engine.hook = gate
    job = await start(api, project)
    # Once the engine is called, the job's start-up events are all published.
    await gate.reached.wait()
    stream = asyncio.create_task(read_stream(api, events_url(project, job["id"])))

    await api.sleep.wait_for_calls(1)
    await api.sleep.release()  # 15 s pass without events
    await api.sleep.wait_for_calls(2)
    gate.opened.set()
    messages = await asyncio.wait_for(stream, 10)

    assert messages[0]["event"] == "snapshot"
    assert messages[1] == {"comment": "heartbeat"}
    assert all("comment" not in m for m in messages[2:])
    assert set(api.sleep.delays) == {15.0}


async def test_last_event_id_replays_the_missed_events(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    gate = Gate(hold=set())
    gate.fail[2] = RateLimited("limit", retry_after=60)
    api.engine.hook = gate
    with api.bus.subscribe(project=project.slug) as seen:
        job = await start(api, project)
        await wait_until_idle(api, project)
        history = [seen.get_nowait() for _ in range(len(seen))]
    run_id: str = api.app.state.obt.run_id
    # The client saw the first event (job.started), then lost the connection.
    last_seen = history[0]
    assert last_seen is not None
    assert last_seen.type == "job.started"
    missed = [event for event in history[1:] if event is not None]

    stream = asyncio.create_task(
        read_stream(
            api, events_url(project, job["id"]), **{"Last-Event-ID": f"{run_id}-{last_seen.seq}"}
        )
    )
    await api.sleep.wait_for_calls(1)
    gate.fail.clear()
    resumed = await api.client.post(f"/api/projects/{project.slug}/jobs/{job['id']}/resume")
    messages = await asyncio.wait_for(stream, 10)

    assert resumed.status_code == 200
    assert messages[0]["event"] == "snapshot"
    # The missed events follow the snapshot, so it carries no recent events of its own.
    assert payload(messages[0])["recent_events"] == []
    replayed = messages[1 : 1 + len(missed)]
    assert [m["id"] for m in replayed] == [f"{run_id}-{event.seq}" for event in missed]
    assert replayed[-1]["event"] == "job.paused"
    live = [m["event"] for m in messages[1 + len(missed) :]]
    assert live[0] == "job.resumed"
    assert live[-1] == "job.completed"
    ids = [m["id"] for m in messages[1:]]
    assert len(ids) == len(set(ids))


async def test_a_new_stream_gets_the_recent_chunks_in_its_snapshot(
    api: Api, tmp_path: Path
) -> None:
    project = await api.import_md(tmp_path)
    gate = Gate(hold=set())
    gate.fail[2] = RateLimited("limit", retry_after=60)
    api.engine.hook = gate
    job = await start(api, project)
    await wait_until_idle(api, project)

    # A screen opened (or reloaded) while the job is paused: no Last-Event-ID.
    stream = asyncio.create_task(read_stream(api, events_url(project, job["id"])))
    await api.sleep.wait_for_calls(1)
    await api.client.post(f"/api/projects/{project.slug}/jobs/{job['id']}/cancel")
    messages = await asyncio.wait_for(stream, 10)

    recent = payload(messages[0])["recent_events"]
    types = [event["type"] for event in recent]
    assert types[0] == "job.started"
    assert types[-1] == "job.paused"
    assert "chunk.completed" in types
    assert set(types) <= SNAPSHOT_EVENTS
    assert {event["job_id"] for event in recent} == {job["id"]}
    seqs = [event["seq"] for event in recent]
    assert seqs == sorted(seqs)
    # They are not sent again as events.
    assert [m["event"] for m in messages[1:]] == ["job.cancelled"]


def test_recent_events_keep_the_last_chunks_of_the_job() -> None:
    bus = EventBus(history_size=100)
    bus.publish("job.started", project="book", job_id=1)
    bus.publish("chunk.completed", project="book", job_id=1, tokens=1)
    bus.publish("job.paused", project="book", job_id=1)
    bus.publish("job.resumed", project="book", job_id=1)
    for tokens in (2, 3):
        bus.publish("job.progress", project="book", job_id=1, done=tokens)
        bus.publish("chunk.completed", project="book", job_id=1, tokens=tokens)
    bus.publish("chunk.completed", project="book", job_id=2, tokens=9)
    bus.publish("chunk.completed", project="other", job_id=1, tokens=9)
    bus.publish("job.paused", project="book", job_id=1)

    def kept(chunks: int) -> list[tuple[str, object]]:
        events = recent_events(bus, project="book", job_id=1, chunks=chunks)
        return [(event.type, event.data.get("tokens")) for event in events]

    assert kept(10) == [
        ("job.started", None),
        ("chunk.completed", 1),
        ("job.paused", None),
        ("job.resumed", None),
        ("chunk.completed", 2),
        ("chunk.completed", 3),
        ("job.paused", None),
    ]
    assert kept(2) == [("chunk.completed", 2), ("chunk.completed", 3), ("job.paused", None)]
    assert recent_events(EventBus(), project="book", job_id=1) == []


def test_recent_events_keep_the_stages_and_the_last_review_chunks() -> None:
    bus = EventBus(history_size=100)
    bus.publish("job.started", project="book", job_id=1)
    bus.publish("chunk.completed", project="book", job_id=1, tokens=1)
    bus.publish("job.progress", project="book", job_id=1, done=1)
    bus.publish("stage.started", project="book", job_id=1, stage="review")
    for done in (0, 2, 4):
        bus.publish("review.progress", project="book", job_id=1, done=done, total=4)
    bus.publish("chunk.revised", project="book", job_id=1, block_ids=["b1"])
    bus.publish("stage.completed", project="book", job_id=1, stage="review")

    def kept(chunks: int) -> list[tuple[str, object]]:
        events = recent_events(bus, project="book", job_id=1, chunks=chunks)
        return [(event.type, event.data.get("done")) for event in events]

    assert kept(10) == [
        ("job.started", None),
        ("chunk.completed", None),
        ("stage.started", None),
        ("review.progress", 0),
        ("review.progress", 2),
        ("review.progress", 4),
        ("stage.completed", None),
    ]
    assert kept(1) == [
        ("job.started", None),
        ("chunk.completed", None),
        ("stage.started", None),
        ("review.progress", 4),
        ("stage.completed", None),
    ]


async def test_a_last_event_id_from_another_run_is_ignored(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    gate = Gate(hold=set())
    gate.fail[2] = RateLimited("limit")
    api.engine.hook = gate
    job = await start(api, project)
    await wait_until_idle(api, project)

    url = events_url(project, job["id"]) + "?last_event_id=0000-1"
    stream = asyncio.create_task(read_stream(api, url))
    await api.sleep.wait_for_calls(1)
    await api.client.post(f"/api/projects/{project.slug}/jobs/{job['id']}/cancel")
    messages = await asyncio.wait_for(stream, 10)

    # No replay: the snapshot (job paused) is followed by the live cancellation only.
    assert payload(messages[0])["job"]["status"] == "paused"
    assert [m["event"] for m in messages[1:]] == ["job.cancelled"]


async def test_the_stream_of_a_finished_job_is_only_the_snapshot(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    job = await start(api, project)
    await wait_until_idle(api, project)

    messages = await read_stream(api, events_url(project, job["id"]))

    assert [m["event"] for m in messages] == ["snapshot"]
    state = payload(messages[0])
    assert state["job"]["status"] == "completed"
    assert state["running"] is False
    assert state["progress"]["done"] == 7
    assert api.sleep.delays == []


async def test_the_stream_of_an_unknown_job_is_a_404(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.get(events_url(project, 5))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "job_not_found"
    assert api.bus.subscriber_count == 0


async def test_the_stream_skips_other_jobs_and_duplicates(tmp_path: Path, api: Api) -> None:
    project = await api.import_md(tmp_path)
    job = await project.repo.create_job({"pipeline": None})
    bus = EventBus()
    sleep = FakeSleep()
    stream = job_event_stream(
        project=project,
        job_id=job.id,
        manager=JobManager(bus),
        bus=bus,
        run_id="run",
        sleep=sleep,
    )

    snapshot = await anext(stream)
    collected = asyncio.ensure_future(_collect(stream))
    await sleep.wait_for_calls(1)
    bus.publish("job.progress", project="other-book", job_id=job.id, done=1)
    bus.publish("job.progress", project=project.slug, job_id=job.id + 1, done=2)
    bus.publish("job.progress", project=project.slug, job_id=job.id, done=3)
    bus.publish("job.failed", project=project.slug, job_id=job.id, error="boom")
    messages = parse_sse("".join(await asyncio.wait_for(collected, 10)))

    assert "event: snapshot" in snapshot
    assert [m["event"] for m in messages] == ["job.progress", "job.failed"]
    assert payload(messages[0])["data"] == {"done": 3}
    assert bus.subscriber_count == 0


async def _collect(stream: Any) -> list[str]:
    return [chunk async for chunk in stream]


def test_sse_helpers() -> None:
    assert sse_message("a\nb", event="x", id="r-1") == "id: r-1\nevent: x\ndata: a\ndata: b\n\n"
    assert parse_last_event_id("run-12", "run") == 12
    assert parse_last_event_id("other-12", "run") is None
    assert parse_last_event_id("run-x", "run") is None
    assert parse_last_event_id(None, "run") is None


async def test_the_stream_ends_when_the_server_stops(tmp_path: Path, api: Api) -> None:
    project = await api.import_md(tmp_path)
    job = await project.repo.create_job({"pipeline": None})
    bus = EventBus()
    sleep = FakeSleep()
    stopping = asyncio.Event()
    stream = job_event_stream(
        project=project,
        job_id=job.id,
        manager=JobManager(bus),
        bus=bus,
        run_id="run",
        sleep=sleep,
        stopping=stopping,
    )

    await anext(stream)
    rest = asyncio.ensure_future(_collect(stream))
    await sleep.wait_for_calls(1)
    stopping.set()

    assert await asyncio.wait_for(rest, 10) == []
    assert bus.subscriber_count == 0
