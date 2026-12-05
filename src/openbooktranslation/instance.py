"""The running app's instance file, so that a second launch reuses the first (E14-1).

``obt launch`` writes ``<data>/run/instance.json`` (``pid``, ``port``, ``version``,
``started_at``) once the server accepts connections and removes it on a clean exit. A later
launch that finds the file checks that the process is alive and that ``GET /api/health``
answers; then it only opens the browser. A file left by a crash (dead pid, no answer) is
replaced.

Launchers also hold ``<data>/run/launch.lock`` (an OS lock, released when the process dies)
while they start and serve, so two clicks in quick succession never start two servers: the
second waits for the first one's instance file instead.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import cast

import httpx2
from pydantic import BaseModel, ConfigDict, ValidationError

from openbooktranslation.update_helper import pid_alive

logger = logging.getLogger(__name__)

INSTANCE_FILENAME = "instance.json"
LOCK_FILENAME = "launch.lock"
HEALTH_TIMEOUT_SECONDS = 2.0
STARTUP_WAIT_SECONDS = 60.0
"""How long a second launch waits for the first one to start answering."""

Probe = Callable[[str, float], bool]


class InstanceInfo(BaseModel):
    """What ``instance.json`` holds."""

    model_config = ConfigDict(extra="ignore")

    pid: int
    port: int
    version: str
    started_at: datetime
    host: str = "127.0.0.1"

    @property
    def url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}/"


def instance_path(run_dir: Path) -> Path:
    return run_dir / INSTANCE_FILENAME


def lock_path(run_dir: Path) -> Path:
    return run_dir / LOCK_FILENAME


def read_instance(path: Path) -> InstanceInfo | None:
    """The instance file's content, or ``None`` when it is missing or unreadable."""
    try:
        return InstanceInfo.model_validate_json(path.read_bytes())
    except (OSError, ValidationError, ValueError):
        return None


def write_instance(path: Path, info: InstanceInfo) -> None:
    """Write the instance file atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(info.model_dump(mode="json")), encoding="utf-8")
    os.replace(temporary, path)


def remove_instance(path: Path, pid: int) -> None:
    """Remove the instance file if it still names ``pid`` (not a newer instance's file)."""
    info = read_instance(path)
    if info is None or info.pid == pid:
        path.unlink(missing_ok=True)


def probe_health(url: str, timeout: float = HEALTH_TIMEOUT_SECONDS) -> bool:
    """Whether the app at ``url`` answers ``GET /api/health`` within ``timeout`` seconds."""
    try:
        # trust_env=False: never send a loopback request through a proxy from the environment.
        with httpx2.Client(timeout=timeout, trust_env=False) as client:
            response = client.get(f"{url}api/health")
            body: object = response.json()
    except (httpx2.HTTPError, ValueError):
        return False
    if response.status_code != 200 or not isinstance(body, dict):
        return False
    return cast("dict[str, object]", body).get("status") == "ok"


def request_quit(url: str, timeout: float = 5.0) -> bool:
    """Ask the app at ``url`` to stop (``POST /api/system/quit``); whether it agreed."""
    try:
        with httpx2.Client(timeout=timeout, trust_env=False) as client:
            response = client.post(f"{url}api/system/quit")
    except httpx2.HTTPError:
        return False
    return response.status_code == 202


def find_running(
    path: Path,
    *,
    alive: Callable[[int], bool] = pid_alive,
    probe: Probe = probe_health,
    timeout: float = HEALTH_TIMEOUT_SECONDS,
) -> InstanceInfo | None:
    """The live instance named by the file at ``path``, else ``None``.

    A stale file is left in place: only the launcher that takes the launch lock replaces it
    (a busy app that misses one health check keeps its file)."""
    info = read_instance(path)
    if info is None:
        return None
    if alive(info.pid) and probe(info.url, timeout):
        return info
    logger.info("the instance file names no live app (pid %d, port %d)", info.pid, info.port)
    return None


def wait_for_instance(
    path: Path,
    *,
    timeout: float = STARTUP_WAIT_SECONDS,
    alive: Callable[[int], bool] = pid_alive,
    probe: Probe = probe_health,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> InstanceInfo | None:
    """Wait for another launcher (which holds the lock) to write a live instance file."""
    deadline = clock() + timeout
    while True:
        info = read_instance(path)
        if info is not None and alive(info.pid) and probe(info.url, HEALTH_TIMEOUT_SECONDS):
            return info
        if clock() >= deadline:
            return None
        sleep(0.25)
