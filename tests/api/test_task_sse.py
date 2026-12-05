"""The SSE stream of a setup task (``server/sse.py::task_event_stream``): heartbeats, the end
of the log, a resume past the end and server shutdown."""

from __future__ import annotations

import asyncio

import pytest

from openbooktranslation.engines.install.log import TaskLog
from openbooktranslation.engines.install.runner import InstallFinishedEvent, InstallLineEvent
from openbooktranslation.server.model_pull import PullManager, PullRunning
from openbooktranslation.server.sse import HEARTBEAT, parse_task_event_id, task_event_stream

from .conftest import FakeSleep

Event = InstallLineEvent | InstallFinishedEvent


def finished(seq: int) -> InstallFinishedEvent:
    return InstallFinishedEvent(seq=seq, status="succeeded", exit_code=0, message="ok")


async def test_heartbeats_while_waiting_then_events_until_finished() -> None:
    log: TaskLog[Event] = TaskLog()
    sleep = FakeSleep()
    stream = task_event_stream(log, task_id="abc", heartbeat_interval=15, sleep=sleep)

    first = asyncio.ensure_future(anext(stream))
    await sleep.wait_for_calls(1)
    await sleep.release()
    assert await first == HEARTBEAT

    second = asyncio.ensure_future(anext(stream))
    await sleep.wait_for_calls(2)
    log.append(InstallLineEvent(seq=1, text="hello"))
    message = await second
    assert message.startswith("retry: 3000\nid: abc-1\nevent: line\n")
    log.append(finished(2))
    assert "event: finished" in await anext(stream)
    assert [m async for m in stream] == []


async def test_a_resume_past_the_end_closes_at_once() -> None:
    log: TaskLog[Event] = TaskLog()
    log.append(InstallLineEvent(seq=1, text="hello"))
    log.append(finished(2))

    messages = [m async for m in task_event_stream(log, task_id="abc", last_event_id="abc-2")]

    assert messages == []


async def test_server_shutdown_ends_the_stream() -> None:
    log: TaskLog[Event] = TaskLog()
    stopping = asyncio.Event()
    stream = task_event_stream(log, task_id="abc", sleep=FakeSleep(), stopping=stopping)

    pending = asyncio.ensure_future(anext(stream, None))
    await asyncio.sleep(0)
    stopping.set()

    assert await pending is None


def test_parse_task_event_id() -> None:
    assert parse_task_event_id(None, "abc") == 0
    assert parse_task_event_id("abc-7", "abc") == 7
    assert parse_task_event_id("other-7", "abc") == 0
    assert parse_task_event_id("abc-x", "abc") == 0


async def test_the_pull_manager_runs_one_download_at_a_time() -> None:
    gate = asyncio.Event()

    async def pull(_name: str):  # type: ignore[no-untyped-def]
        await gate.wait()
        if False:  # pragma: no cover - makes this an async generator
            yield

    manager = PullManager(lambda: pull)
    first = manager.start("gemma3:4b")
    with pytest.raises(PullRunning) as error:
        manager.start("qwen3:8b")
    assert error.value.name == "gemma3:4b"
    await manager.shutdown()
    assert first.status == "cancelled"
    assert await manager.cancel() is None
