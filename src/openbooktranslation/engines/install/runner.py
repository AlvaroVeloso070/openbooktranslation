"""Run a ``background`` install recipe and stream its output (E15-3, ADR 0012).

- One install at a time, for the whole app (:class:`InstallRunning` otherwise).
- The recipe runs as an argument list (``argv[0]`` resolved like any tool), with no shell
  beyond the vendor's documented one-liner, stdin closed (a prompt fails instead of hanging) or
  carrying only a PowerShell one-liner and then closed (:func:`~.recipes.stdin_form`), stdout
  and stderr merged into one stream of lines.
- Never elevated: nothing here asks for administrator rights. ``terminal`` recipes do not come
  here; they open a terminal window (:mod:`.terminal`).
- Cancel and the timeout (:data:`INSTALL_TIMEOUT`, 15 minutes) kill the installer and the
  processes it started (its process group on Linux and macOS, ``taskkill /T`` on Windows).
- The events (``line``, then one ``finished``) go to a :class:`~.log.TaskLog` that SSE
  streams follow.

The installer's output is shown to the user only; it is never parsed for, or logged with,
anything that looks like a credential, and installers do not handle any.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import secrets
import signal
import subprocess
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from openbooktranslation.engines.install.log import TaskLog
from openbooktranslation.engines.install.recipes import InstallRecipe

logger = logging.getLogger(__name__)

INSTALL_TIMEOUT = 15 * 60.0
"""Seconds an installer may run before it is stopped."""
KILL_GRACE_SECONDS = 5.0
MAX_LINE_CHARS = 2000
READ_CHUNK = 65536

InstallStatus = Literal["running", "succeeded", "failed", "cancelled", "timed_out"]
FinishedStatus = Literal["succeeded", "failed", "cancelled", "timed_out"]

_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")


class InstallRunning(Exception):
    """Another install is running (only one at a time)."""

    def __init__(self, engine_id: str) -> None:
        super().__init__(f"an install is already running (for {engine_id}); wait or cancel it")
        self.engine_id = engine_id


class InstallLineEvent(BaseModel):
    """One line of the installer's output (stdout and stderr together)."""

    type: Literal["line"] = "line"
    seq: int
    text: str
    """Without line ending or terminal colour codes; at most 2000 characters."""


class InstallFinishedEvent(BaseModel):
    """The last event of an install."""

    type: Literal["finished"] = "finished"
    seq: int
    status: FinishedStatus
    exit_code: int | None
    """The installer's exit code (``None`` when it could not start, timed out or was
    cancelled)."""
    message: str
    tool_path: str | None = None
    """Where the installed tool was found afterwards (``None``: not found)."""


InstallEvent = InstallLineEvent | InstallFinishedEvent
OnFinished = Callable[["InstallRun"], str | None]
"""Called when an install ends, before its ``finished`` event: drop cached state and return
where the tool is now (``None``: not found)."""
Spawn = Callable[..., Awaitable[asyncio.subprocess.Process]]


def fallback_encoding(platform: str) -> str:
    """How to read output that is not UTF-8: Windows PowerShell 5.1 and other console
    programs write in the console's OEM code page (cp850 for Portuguese), not UTF-8."""
    return "oem" if platform == "win32" else "utf-8"


def decode_line(raw: bytes, fallback: str) -> str:
    """One line of output: UTF-8 when it is valid UTF-8, else ``fallback`` (an unknown
    ``fallback`` means UTF-8 with replacement characters)."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode(fallback, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def clean_line(raw: str) -> str:
    """A display line: terminal escape codes removed, only the text after the last carriage
    return (progress bars redraw a line with ``\\r``), at most :data:`MAX_LINE_CHARS`."""
    text = _ANSI.sub("", raw).rstrip("\r")
    if "\r" in text:
        text = text.rsplit("\r", 1)[1]
    return text[:MAX_LINE_CHARS]


@dataclass
class InstallRun:
    """One install: the recipe, its state and its event log."""

    id: str
    engine_id: str
    recipe: InstallRecipe
    started_at: datetime
    log: TaskLog[InstallEvent] = field(default_factory=lambda: TaskLog[InstallEvent]())
    status: InstallStatus = "running"
    exit_code: int | None = None
    message: str | None = None
    tool_path: str | None = None
    finished_at: datetime | None = None
    task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self.status == "running"

    def add_line(self, text: str) -> None:
        self.log.append(InstallLineEvent(seq=self.log.next_seq, text=text))


async def spawn_process(*args: str, **kwargs: Any) -> asyncio.subprocess.Process:
    """Start the installer (the test suite replaces this to refuse anything but its fakes)."""
    return await asyncio.create_subprocess_exec(*args, **kwargs)


def spawn_options(platform: str) -> dict[str, Any]:
    """Start the installer in its own process group, so it can be stopped as a whole."""
    if platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)}
    return {"start_new_session": True}


def kill_tree(
    process: asyncio.subprocess.Process,
    platform: str,
    *,
    run: Callable[..., Any] = subprocess.run,
) -> None:
    """Stop the installer and everything it started; ignore processes already gone."""
    if platform == "win32":
        # taskkill /T ends the whole tree; it is part of every Windows installation.
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=KILL_GRACE_SECONDS,
                check=False,
            )
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        return
    if sys.platform == "win32":  # pragma: no cover - a POSIX platform faked on Windows
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)


ERROR_ACCESS_DENIED = 5
"""The Windows error an antivirus causes when it blocks a process from starting."""


def start_failure(program: str, exc: OSError) -> str:
    """The message for an installer that could not start."""
    message = f"Could not start `{program}`: {exc.strerror or exc}"
    if getattr(exc, "winerror", None) == ERROR_ACCESS_DENIED:
        message += ". Windows refused to start it; an antivirus may have blocked it."
    return message


async def _feed(process: asyncio.subprocess.Process, text: str | None) -> None:
    """Write ``text`` to the installer's standard input and close it (an installer that exits
    without reading it is not an error here; its exit code tells)."""
    if text is None or process.stdin is None:
        return
    with contextlib.suppress(ConnectionError):
        process.stdin.write(text.encode("utf-8"))
        await process.stdin.drain()
    with contextlib.suppress(ConnectionError):
        process.stdin.close()


class InstallRunner:
    """Runs one install at a time and keeps the latest run of each engine."""

    def __init__(
        self,
        *,
        timeout: float = INSTALL_TIMEOUT,
        on_finished: OnFinished | None = None,
        platform: str | None = None,
        spawn: Spawn | None = None,
        cwd: Path | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.timeout = timeout
        self.on_finished = on_finished
        self.platform = sys.platform if platform is None else platform
        self._spawn = spawn
        self._cwd = cwd
        self._now = now
        self._current: InstallRun | None = None
        self._latest: dict[str, InstallRun] = {}

    @property
    def current(self) -> InstallRun | None:
        """The running install, if any."""
        run = self._current
        return run if run is not None and run.running else None

    def now(self) -> datetime:
        return self._now()

    def latest(self, engine_id: str) -> InstallRun | None:
        """The engine's latest install (running or finished) in this server run."""
        return self._latest.get(engine_id)

    def start(
        self,
        engine_id: str,
        recipe: InstallRecipe,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
    ) -> InstallRun:
        """Start ``argv`` (the recipe's ``argv`` with ``argv[0]`` resolved) in the background.

        ``stdin`` is written to the installer's standard input, which is then closed (``None``:
        it starts closed). Raises :class:`InstallRunning` while another install runs.
        """
        if recipe.mode != "background":
            raise ValueError(f"recipe {recipe.id} runs in a terminal, not in the background")
        busy = self.current
        if busy is not None:
            raise InstallRunning(busy.engine_id)
        run = InstallRun(
            id=secrets.token_hex(6), engine_id=engine_id, recipe=recipe, started_at=self._now()
        )
        self._current = run
        self._latest[engine_id] = run
        run.task = asyncio.create_task(self._run(run, list(argv), env, stdin))
        return run

    async def cancel(self, engine_id: str) -> InstallRun | None:
        """Stop the engine's running install; ``None`` when none runs."""
        run = self.current
        if run is None or run.engine_id != engine_id or run.task is None:
            return None
        run.task.cancel()
        await asyncio.wait({run.task})
        if run.running:  # cancelled before it could start
            self._finish(run, "cancelled", None, "Cancelled.")
        return run

    async def wait(self, run: InstallRun) -> None:
        if run.task is not None:
            await asyncio.wait({run.task})

    async def shutdown(self) -> None:
        """Stop a running install (server shutdown)."""
        run = self.current
        if run is not None:
            await self.cancel(run.engine_id)

    # ---------------------------------------------------------------- internals

    async def _run(
        self,
        run: InstallRun,
        argv: list[str],
        env: Mapping[str, str] | None,
        stdin: str | None,
    ) -> None:
        spawn = self._spawn or spawn_process
        logger.info("install %s for %s started", run.recipe.id, run.engine_id)
        try:
            process = await spawn(
                *argv,
                stdin=asyncio.subprocess.DEVNULL if stdin is None else asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=str(self._cwd or Path.home()),
                env=None if env is None else dict(env),
                **spawn_options(self.platform),
            )
        except OSError as exc:
            self._finish(run, "failed", None, start_failure(argv[0], exc))
            return
        try:
            async with asyncio.timeout(self.timeout):
                await _feed(process, stdin)
                await self._read(process, run)
                code = await process.wait()
        except TimeoutError:
            await self._stop(process)
            minutes = self.timeout / 60
            message = f"The installer did not finish within {minutes:g} minutes and was stopped."
            self._finish(run, "timed_out", None, message)
            return
        except asyncio.CancelledError:
            await self._stop(process)
            self._finish(run, "cancelled", None, "Cancelled.")
            raise
        if code == 0:
            self._finish(run, "succeeded", code, "The installer finished.")
        else:
            self._finish(run, "failed", code, f"The installer failed (exit code {code}).")

    async def _read(self, process: asyncio.subprocess.Process, run: InstallRun) -> None:
        stream = process.stdout
        if stream is None:  # pragma: no cover - stdout is always a pipe here
            return
        fallback = fallback_encoding(self.platform)
        pending = b""
        while True:
            chunk = await stream.read(READ_CHUNK)
            if not chunk:
                break
            pending += chunk
            *complete, pending = pending.split(b"\n")
            for raw in complete:
                run.add_line(clean_line(decode_line(raw, fallback)))
            if len(pending) > MAX_LINE_CHARS * 4:
                run.add_line(clean_line(decode_line(pending, fallback)))
                pending = b""
        if pending:
            run.add_line(clean_line(decode_line(pending, fallback)))

    async def _stop(self, process: asyncio.subprocess.Process) -> None:
        kill_tree(process, self.platform)
        with contextlib.suppress(TimeoutError, ProcessLookupError):
            await asyncio.wait_for(process.wait(), KILL_GRACE_SECONDS)

    def _finish(
        self, run: InstallRun, status: FinishedStatus, code: int | None, message: str
    ) -> None:
        run.status = status
        run.exit_code = code
        run.finished_at = self._now()
        tool_path: str | None = None
        if self.on_finished is not None:
            try:
                tool_path = self.on_finished(run)
            except Exception:  # a failing hook must not lose the finished event
                logger.exception("install hook failed")
        run.tool_path = tool_path
        if status == "succeeded":
            if tool_path is not None:
                message = f"Installed. `{run.recipe.tool}` is at {tool_path}."
            else:
                message = (
                    f"The installer finished, but `{run.recipe.tool}` was not found yet. Restart "
                    "the app, or set its location in Settings → Engines."
                )
        run.message = message
        logger.info("install %s for %s: %s", run.recipe.id, run.engine_id, status)
        run.log.append(
            InstallFinishedEvent(
                seq=run.log.next_seq,
                status=status,
                exit_code=code,
                message=message,
                tool_path=tool_path,
            )
        )
