"""Download an Ollama model in the background and stream its progress (E15-5).

One download at a time. Progress reports from Ollama arrive many times a second, so
:class:`PullManager` keeps one ``progress`` event per status change and otherwise at most one
every :data:`PROGRESS_INTERVAL` seconds, then a ``finished`` event.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel

from openbooktranslation.engines.errors import EngineError
from openbooktranslation.engines.install.log import TaskLog
from openbooktranslation.engines.ollama import PullProgress

logger = logging.getLogger(__name__)

PROGRESS_INTERVAL = 0.5
MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-/:]{0,199}$")
"""An Ollama model name (``gemma3``, ``gemma3:4b``, ``library/qwen3:8b``, ``hf.co/org/m:q4``)."""

PullStatus = Literal["running", "succeeded", "failed", "cancelled"]
PullFinishedStatus = Literal["succeeded", "failed", "cancelled"]
Puller = Callable[[str], AsyncIterator[PullProgress]]


class PullRunning(Exception):
    """A model download is already running (only one at a time)."""

    def __init__(self, name: str) -> None:
        super().__init__(f"the model {name!r} is already downloading; wait or cancel it")
        self.name = name


class PullProgressEvent(BaseModel):
    """Progress of a model download."""

    type: Literal["progress"] = "progress"
    seq: int
    status: str
    """Ollama's status text (``pulling manifest``, ``pulling <digest>``, ``success``...)."""
    digest: str | None = None
    total: int | None = None
    """Bytes of the part being downloaded (``None`` between parts)."""
    completed: int | None = None


class PullFinishedEvent(BaseModel):
    """The last event of a model download."""

    type: Literal["finished"] = "finished"
    seq: int
    status: PullFinishedStatus
    message: str


PullEvent = PullProgressEvent | PullFinishedEvent


@dataclass
class ModelPull:
    id: str
    name: str
    started_at: datetime
    log: TaskLog[PullEvent] = field(default_factory=lambda: TaskLog[PullEvent]())
    status: PullStatus = "running"
    message: str | None = None
    finished_at: datetime | None = None
    task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self.status == "running"


class PullManager:
    """Runs one model download at a time and keeps the latest."""

    def __init__(
        self,
        puller: Callable[[], Puller],
        *,
        on_finished: Callable[[ModelPull], None] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """``puller()`` gives the function that downloads (asked at each start, so it follows
        the current settings)."""
        self._puller = puller
        self.on_finished = on_finished
        self._monotonic = monotonic
        self._now = now
        self.latest: ModelPull | None = None

    @property
    def current(self) -> ModelPull | None:
        pull = self.latest
        return pull if pull is not None and pull.running else None

    def start(self, name: str) -> ModelPull:
        busy = self.current
        if busy is not None:
            raise PullRunning(busy.name)
        pull = ModelPull(id=secrets.token_hex(6), name=name, started_at=self._now())
        self.latest = pull
        pull.task = asyncio.create_task(self._run(pull, self._puller()))
        return pull

    async def cancel(self) -> ModelPull | None:
        pull = self.current
        if pull is None or pull.task is None:
            return None
        pull.task.cancel()
        await asyncio.wait({pull.task})
        if pull.running:  # cancelled before it could start
            self._finish(pull, "cancelled", "Cancelled.")
        return pull

    async def wait(self, pull: ModelPull) -> None:
        if pull.task is not None:
            await asyncio.wait({pull.task})

    async def shutdown(self) -> None:
        await self.cancel()

    async def _run(self, pull: ModelPull, puller: Puller) -> None:
        last_status: str | None = None
        last_at = 0.0
        try:
            async for progress in puller(pull.name):
                now = self._monotonic()
                done = progress.total is not None and progress.completed == progress.total
                recent = now - last_at < PROGRESS_INTERVAL
                if progress.status == last_status and not done and recent:
                    continue
                last_status, last_at = progress.status, now
                pull.log.append(
                    PullProgressEvent(
                        seq=pull.log.next_seq,
                        status=progress.status,
                        digest=progress.digest,
                        total=progress.total,
                        completed=progress.completed,
                    )
                )
        except asyncio.CancelledError:
            self._finish(pull, "cancelled", "Cancelled.")
            raise
        except EngineError as exc:
            self._finish(pull, "failed", exc.message)
            return
        self._finish(pull, "succeeded", f"Downloaded {pull.name}.")

    def _finish(self, pull: ModelPull, status: PullFinishedStatus, message: str) -> None:
        pull.status = status
        pull.message = message
        pull.finished_at = self._now()
        if self.on_finished is not None:
            try:
                self.on_finished(pull)
            except Exception:  # a failing hook must not lose the finished event
                logger.exception("model download hook failed")
        logger.info("model download %s: %s", pull.name, status)
        pull.log.append(PullFinishedEvent(seq=pull.log.next_seq, status=status, message=message))
