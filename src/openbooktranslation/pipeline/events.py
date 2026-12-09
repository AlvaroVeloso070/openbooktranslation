"""In-process pub/sub for pipeline events (architecture §4); E05 streams them over SSE.

Publishing never blocks: every subscriber has a bounded queue of its own. When a slow
subscriber's queue is full, the oldest *progress* event in it (``job.progress``,
``chunk.completed``, ``chunk.failed``) is dropped to make room. Lifecycle events
(``job.started``, ``job.paused``, ``job.resumed`` and the terminal ones) are never dropped: if
the queue holds nothing droppable, it grows past its bound for them.

With ``history_size``, the bus also keeps the last events in a ring buffer, so a subscriber
that reconnects (SSE ``Last-Event-ID``) can replay what it missed (:meth:`EventBus.since`).
"""

from __future__ import annotations

import asyncio
import itertools
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

EventType = Literal[
    "job.started",
    "job.progress",
    "chunk.completed",
    "chunk.failed",
    "job.paused",
    "job.resumed",
    "job.completed",
    "job.failed",
    "job.cancelled",
    "stage.started",
    "stage.completed",
    "stage.failed",
    "chunk.revised",
    "review.progress",
]
"""``stage.*`` report the analyze and review stages of a job (E07) and its title and authors
suggestion (E16, ``metadata``) in ``data.stage``; ``chunk.revised`` lists the blocks the LLM
review pass corrected; ``review.progress`` follows that pass: ``done`` of ``total`` blocks sent
(the follow-up round adds its blocks to ``total``), ``blocks`` in the last chunk (0 at the start
of a round) and ``corrected`` blocks so far."""

PROGRESS_EVENTS: frozenset[EventType] = frozenset(
    {"job.progress", "chunk.completed", "chunk.failed", "chunk.revised", "review.progress"}
)
"""Events a slow subscriber may lose (a later one carries the same information)."""
TERMINAL_EVENTS: frozenset[EventType] = frozenset({"job.completed", "job.failed", "job.cancelled"})
"""Events after which the job's task has ended (``job.paused`` also ends the task)."""

DEFAULT_QUEUE_SIZE = 256


class Event(BaseModel):
    """One pipeline event."""

    model_config = ConfigDict(frozen=True)

    seq: int
    """Bus-wide sequence number: events are delivered in this order."""
    type: EventType
    project: str
    """The project slug."""
    job_id: int | None = None
    at: datetime
    data: dict[str, Any] = Field(default_factory=dict[str, Any])

    @property
    def droppable(self) -> bool:
        return self.type in PROGRESS_EVENTS


class SubscriptionClosed(Exception):
    """Raised by :meth:`Subscription.get` once the subscription is closed and drained."""


class Subscription:
    """A subscriber's bounded queue. Iterate it (``async for``) or call :meth:`get`."""

    def __init__(
        self,
        bus: EventBus,
        maxsize: int,
        project: str | None,
    ) -> None:
        if maxsize < 1:
            raise ValueError("maxsize must be >= 1")
        self._bus = bus
        self.maxsize = maxsize
        self.project = project
        self._items: deque[Event] = deque()
        self._ready = asyncio.Event()
        self._closed = False
        self.dropped = 0
        """Number of progress events dropped because this subscriber was too slow."""

    def wants(self, event: Event) -> bool:
        return self.project is None or event.project == self.project

    def _offer(self, event: Event) -> None:
        if self._closed:
            return
        if len(self._items) >= self.maxsize:
            oldest = next((item for item in self._items if item.droppable), None)
            if oldest is not None:
                self._items.remove(oldest)
                self.dropped += 1
            elif event.droppable:
                self.dropped += 1
                return
        self._items.append(event)
        self._ready.set()

    def __len__(self) -> int:
        return len(self._items)

    def get_nowait(self) -> Event | None:
        """The next queued event, or ``None`` if the queue is empty."""
        return self._items.popleft() if self._items else None

    async def get(self) -> Event:
        """Wait for the next event. Raises :class:`SubscriptionClosed` after :meth:`close`
        once the queue is drained."""
        while not self._items:
            if self._closed:
                raise SubscriptionClosed
            self._ready.clear()
            await self._ready.wait()
        return self._items.popleft()

    def close(self) -> None:
        """Stop receiving events. Already queued events can still be read."""
        if not self._closed:
            self._closed = True
            self._bus.unsubscribe(self)
            self._ready.set()

    @property
    def closed(self) -> bool:
        return self._closed

    def __aiter__(self) -> Subscription:
        return self

    async def __anext__(self) -> Event:
        try:
            return await self.get()
        except SubscriptionClosed:
            raise StopAsyncIteration from None

    def __enter__(self) -> Subscription:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


class EventBus:
    """Async pub/sub with bounded per-subscriber queues. Use it from one event loop."""

    def __init__(
        self,
        *,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        clock: Callable[[], datetime] | None = None,
        history_size: int = 0,
    ) -> None:
        if history_size < 0:
            raise ValueError("history_size must be >= 0")
        self.queue_size = queue_size
        self._clock = clock or (lambda: datetime.now(UTC))
        self._seq = itertools.count(1)
        self._subscribers: list[Subscription] = []
        self._history: deque[Event] = deque(maxlen=history_size or None)
        self._keep_history = history_size > 0

    def subscribe(self, *, project: str | None = None, maxsize: int | None = None) -> Subscription:
        """A new subscription to every event, or to one project's events."""
        size = self.queue_size if maxsize is None else maxsize
        subscription = Subscription(self, size, project)
        self._subscribers.append(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        if subscription in self._subscribers:
            self._subscribers.remove(subscription)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def publish(
        self, type: EventType, *, project: str, job_id: int | None = None, **data: Any
    ) -> Event:
        """Deliver an event to every interested subscriber. Never blocks."""
        event = Event(
            seq=next(self._seq),
            type=type,
            project=project,
            job_id=job_id,
            at=self._clock(),
            data=data,
        )
        if self._keep_history:
            self._history.append(event)
        for subscription in list(self._subscribers):
            if subscription.wants(event):
                subscription._offer(event)  # pyright: ignore[reportPrivateUsage]
        return event

    def since(
        self, seq: int, *, project: str | None = None, job_id: int | None = None
    ) -> tuple[list[Event], bool]:
        """The kept events after ``seq`` (optionally of one project and job), oldest first,
        and whether the history is complete (no event after ``seq`` was evicted)."""
        if not self._keep_history:
            return [], False
        events = list(self._history)
        complete = not events or events[0].seq <= seq + 1
        selected = [
            event
            for event in events
            if event.seq > seq
            and (project is None or event.project == project)
            and (job_id is None or event.job_id == job_id)
        ]
        return selected, complete
