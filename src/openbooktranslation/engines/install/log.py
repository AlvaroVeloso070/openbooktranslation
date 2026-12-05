"""A numbered, bounded event log that streams can follow (an install's output, a model
download's progress).

Events carry a ``seq`` (1, 2, ...) and a ``type``; the log ends with one ``finished`` event.
:meth:`TaskLog.next_events` waits for events after a given ``seq``, so any number of
subscribers (SSE streams) can follow it and a reconnecting one resumes where it left off, as
long as its events are still in the buffer.
"""

from __future__ import annotations

import asyncio
from collections import deque
from typing import Protocol

DEFAULT_MAX_EVENTS = 5000
FINISHED = "finished"


class TaskEvent(Protocol):
    @property
    def seq(self) -> int: ...

    @property
    def type(self) -> str: ...

    def model_dump_json(self) -> str: ...


class TaskLog[E: TaskEvent]:
    """Events of one task, oldest first; the oldest are dropped past ``max_events``."""

    def __init__(self, max_events: int = DEFAULT_MAX_EVENTS) -> None:
        self._events: deque[E] = deque(maxlen=max_events)
        self._next = 1
        self._closed = False
        self._changed = asyncio.Event()

    @property
    def next_seq(self) -> int:
        """The ``seq`` the next event gets."""
        return self._next

    @property
    def closed(self) -> bool:
        """Whether the ``finished`` event was added."""
        return self._closed

    def events(self, after: int = 0) -> list[E]:
        return [event for event in self._events if event.seq > after]

    def append(self, event: E) -> None:
        if self._closed:
            raise RuntimeError("the task has finished")
        if event.seq != self._next:
            raise ValueError(f"expected seq {self._next}, got {event.seq}")
        self._events.append(event)
        self._next += 1
        if event.type == FINISHED:
            self._closed = True
        changed, self._changed = self._changed, asyncio.Event()
        changed.set()

    async def next_events(self, after: int) -> list[E]:
        """The events after ``after``, waiting for one if there is none yet; an empty list
        once the log is closed and nothing is left."""
        while True:
            pending = self.events(after)
            if pending or self._closed:
                return pending
            await self._changed.wait()
