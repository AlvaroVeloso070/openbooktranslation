"""What the routes share: settings, the project store, the job manager, the engine registry."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, cast

from fastapi import Depends, Request

from openbooktranslation.engines.install.runner import InstallRunner
from openbooktranslation.engines.registry import EngineRegistry
from openbooktranslation.pipeline.events import EventBus
from openbooktranslation.pipeline.jobs import JobManager
from openbooktranslation.server.fake_setup import FakeSetup
from openbooktranslation.server.health import DEFAULT_TTL, HealthCache
from openbooktranslation.server.model_pull import PullManager
from openbooktranslation.server.sse import HEARTBEAT_INTERVAL, SleepFn
from openbooktranslation.settings import Settings
from openbooktranslation.storage.project import Project, ProjectStore
from openbooktranslation.updates import UpdateOutcome

STATIC_DIR = Path(__file__).resolve().parent / "static"
"""Where ``pnpm -C web build`` puts the UI."""
EVENT_HISTORY = 2048
"""Events kept in memory for ``Last-Event-ID`` replays."""
RETRANSLATE_TIMEOUT = 300.0


@dataclass(frozen=True)
class ServerOptions:
    """Knobs of :func:`~openbooktranslation.server.app.create_app` (tests shrink them)."""

    max_upload_bytes: int | None = None
    """Largest accepted request body; ``None`` takes ``settings.max_upload_mb``."""
    heartbeat_interval: float = HEARTBEAT_INTERVAL
    retranslate_timeout: float = RETRANSLATE_TIMEOUT
    health_ttl: float = DEFAULT_TTL
    static_dir: Path | None = STATIC_DIR
    engine_override: str | None = None
    """``fake`` forces the fake engine for every job (``obt serve --engine-override fake``)."""
    auto_resume: bool = False
    """Resume a rate-limited job by itself at ``resume_after``."""
    latest_version: str | None = None
    """A newer version the launcher's update check found (ADR 0011)."""
    after_update: UpdateOutcome | None = None
    """How the update before this start went (``obt launch --after-update``)."""
    app_window: bool = False
    """The UI opens in the app's own window (``obt launch``, ADR 0018), whose closing stops
    the server."""


@dataclass
class AppState:
    settings: Settings
    options: ServerOptions
    store: ProjectStore
    manager: JobManager
    registry: EngineRegistry
    health: HealthCache
    run_id: str
    """Prefix of SSE event ids for this server run."""
    sleep: SleepFn = field(default=asyncio.sleep)
    stopping: asyncio.Event = field(default_factory=asyncio.Event)
    """Set when the server starts shutting down: open event streams end."""
    installs: InstallRunner = field(default_factory=InstallRunner)
    """Engine tool installs (E15), one at a time."""
    pulls: PullManager | None = None
    """Ollama model downloads (E15); set up by ``create_app``."""
    embedding_downloads: PullManager | None = None
    """In-process embedding model downloads (E17); set up by ``create_app``."""
    fake_setup: FakeSetup | None = None
    """The simulated engine setup; only under ``--engine-override fake``."""
    quit: Callable[[], None] | None = None
    """Stops the server gracefully (set by ``serve``; ``None`` when nothing runs it, e.g.
    in tests over the ASGI transport)."""
    latest_version: str | None = None
    """A newer version found by an update check during this run."""

    @property
    def bus(self) -> EventBus:
        return self.manager.bus


def get_state(request: Request) -> AppState:
    return cast(AppState, request.app.state.obt)


StateDep = Annotated[AppState, Depends(get_state)]


async def get_project(slug: str, state: StateDep) -> Project:
    """Open project ``slug`` (404/400 otherwise). The first access recovers it from a crash,
    unless another process holds its lock."""
    project = await state.store.open_project(slug)
    await state.manager.ensure_recovered(project)
    return project


ProjectDep = Annotated[Project, Depends(get_project)]
