"""The in-process EventBus: ordering, filtering, bounded queues and the drop policy."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from openbooktranslation.pipeline.events import (
    PROGRESS_EVENTS,
    TERMINAL_EVENTS,
    EventBus,
    SubscriptionClosed,
)

FIXED = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def bus(queue_size: int = 256) -> EventBus:
    return EventBus(queue_size=queue_size, clock=lambda: FIXED)


async def test_events_arrive_in_publish_order() -> None:
    events = bus()
    with events.subscribe() as sub:
        events.publish("job.started", project="p", job_id=1, total=3)
        for done in range(1, 4):
            events.publish("job.progress", project="p", job_id=1, done=done, total=3)
        events.publish("job.completed", project="p", job_id=1)
        received = [await sub.get() for _ in range(5)]
    assert [e.type for e in received] == ["job.started"] + ["job.progress"] * 3 + ["job.completed"]
    assert [e.seq for e in received] == sorted(e.seq for e in received)
    assert [e.data.get("done") for e in received[1:4]] == [1, 2, 3]
    assert received[0].at == FIXED
    assert received[0].job_id == 1


async def test_every_subscriber_gets_every_event_and_project_filters_apply() -> None:
    events = bus()
    everything = events.subscribe()
    only_a = events.subscribe(project="a")
    events.publish("job.started", project="a")
    events.publish("job.started", project="b")
    received = [everything.get_nowait(), everything.get_nowait()]
    assert [e.project for e in received if e is not None] == ["a", "b"]
    first = only_a.get_nowait()
    assert first is not None
    assert first.project == "a"
    assert only_a.get_nowait() is None


async def test_get_waits_for_the_next_event() -> None:
    events = bus()
    sub = events.subscribe()
    getter = asyncio.create_task(sub.get())
    await asyncio.sleep(0)
    assert not getter.done()
    events.publish("job.resumed", project="p")
    assert (await getter).type == "job.resumed"


async def test_slow_subscriber_drops_only_progress_events() -> None:
    events = bus(queue_size=3)
    slow = events.subscribe()
    events.publish("job.started", project="p")
    for done in range(10):
        events.publish("job.progress", project="p", done=done)
        events.publish("chunk.completed", project="p", block_ids=[str(done)])
    events.publish("chunk.failed", project="p", block_ids=["x"])
    events.publish("job.paused", project="p", reason="rate_limited")
    events.publish("job.resumed", project="p")
    events.publish("job.completed", project="p")

    received = []
    while (event := slow.get_nowait()) is not None:
        received.append(event)
    types = [e.type for e in received]
    # Lifecycle events all survive, in order, even beyond the bound.
    assert [t for t in types if t not in PROGRESS_EVENTS] == [
        "job.started",
        "job.paused",
        "job.resumed",
        "job.completed",
    ]
    assert slow.dropped > 0
    assert len(received) + slow.dropped == 1 + 20 + 1 + 3
    assert [e.seq for e in received] == sorted(e.seq for e in received)


async def test_full_queue_of_lifecycle_events_drops_new_progress_events() -> None:
    events = bus(queue_size=2)
    sub = events.subscribe()
    events.publish("job.started", project="p")
    events.publish("job.paused", project="p")
    events.publish("job.progress", project="p", done=1)
    assert sub.dropped == 1
    events.publish("job.cancelled", project="p")  # terminal: delivered beyond the bound
    assert [sub.get_nowait().type for _ in range(3)] == [  # type: ignore[union-attr]
        "job.started",
        "job.paused",
        "job.cancelled",
    ]


async def test_a_fast_subscriber_is_not_affected_by_a_slow_one() -> None:
    events = bus(queue_size=2)
    slow = events.subscribe()
    fast = events.subscribe(maxsize=100)
    for done in range(5):
        events.publish("job.progress", project="p", done=done)
    assert len(fast) == 5
    assert len(slow) == 2
    assert [slow.get_nowait().data["done"] for _ in range(2)] == [3, 4]  # type: ignore[union-attr]


async def test_close_drains_then_stops_iteration() -> None:
    events = bus()
    sub = events.subscribe()
    events.publish("job.started", project="p")
    events.publish("job.completed", project="p")
    sub.close()
    assert sub.closed
    assert events.subscriber_count == 0
    events.publish("job.started", project="p")  # not delivered after close
    assert [e.type async for e in sub] == ["job.started", "job.completed"]
    with pytest.raises(SubscriptionClosed):
        await sub.get()
    sub.close()  # idempotent


async def test_close_wakes_a_waiting_getter() -> None:
    events = bus()
    sub = events.subscribe()
    getter = asyncio.create_task(sub.get())
    await asyncio.sleep(0)
    sub.close()
    with pytest.raises(SubscriptionClosed):
        await getter


def test_event_classes() -> None:
    assert {"job.completed", "job.failed", "job.cancelled"} == TERMINAL_EVENTS
    assert PROGRESS_EVENTS.isdisjoint(TERMINAL_EVENTS)
    with pytest.raises(ValueError, match="maxsize"):
        EventBus().subscribe(maxsize=0)


def test_default_clock_is_utc() -> None:
    event = EventBus().publish("job.started", project="p")
    assert event.at.tzinfo is UTC
    assert event.droppable is False


def test_without_history_nothing_can_be_replayed() -> None:
    events = EventBus()
    events.publish("job.started", project="p", job_id=1)

    assert events.since(0) == ([], False)


def test_the_history_replays_events_after_a_seq() -> None:
    events = EventBus(history_size=10)
    first = events.publish("job.started", project="p", job_id=1)
    events.publish("job.started", project="q", job_id=1)
    events.publish("job.progress", project="p", job_id=2)
    third = events.publish("job.progress", project="p", job_id=1)

    replay, complete = events.since(first.seq, project="p", job_id=1)

    assert complete
    assert replay == [third]
    assert len(events.since(0)[0]) == 4
    assert events.since(third.seq) == ([], True)


def test_the_history_is_a_bounded_ring_buffer() -> None:
    events = EventBus(history_size=2)
    published = [events.publish("job.progress", project="p", job_id=1) for _ in range(5)]

    replay, complete = events.since(published[0].seq)

    assert replay == published[-2:]
    assert not complete  # events 2 and 3 were evicted
    assert events.since(published[2].seq) == (published[-2:], True)
    with pytest.raises(ValueError, match="history_size"):
        EventBus(history_size=-1)
