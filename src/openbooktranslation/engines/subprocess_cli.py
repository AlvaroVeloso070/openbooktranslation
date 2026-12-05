"""A small, robust way to drive vendor command-line tools (``codex``, ``gemini``).

:func:`run_cli` spawns one process with an argument list (never through a shell), feeds it
``stdin``, streams its stdout line by line (JSONL), captures stderr, enforces a timeout and
kills the whole process group on timeout or cancellation, so no vendor process (or anything it
started) is left running. Each run gets an isolated, empty temporary working directory unless
the caller passes its own (see :func:`isolated_workdir`).

On Windows there are no process groups to signal: the child starts in a new console process
group (``CREATE_NEW_PROCESS_GROUP``) and is killed with its whole process tree through
``taskkill /T /F``. That matters because vendor tools installed with npm are ``.cmd`` shims:
killing only the ``cmd.exe`` that runs the shim would leave ``node.exe`` running.

The helpers below it are shared by the CLI engines: decoding JSONL events and reading a
"retry in ..." delay out of a vendor's rate-limit message.

Nothing here reads credentials. The child process inherits the user's environment, so the
vendor tool authenticates on its own (ADR 0002); we never inspect, log or forward it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import signal
import sys
import tempfile
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from openbooktranslation.engines.errors import EngineUnavailable

logger = logging.getLogger(__name__)

STREAM_LIMIT = 32 * 1024 * 1024
"""Longest stdout line accepted (a JSONL event can carry a whole chunk's translation)."""
STDERR_KEEP = 64 * 1024
"""Only the last bytes of stderr are kept (enough for an error message)."""
KILL_GRACE_SECONDS = 2.0
"""How long a killed process group gets to exit before we stop waiting for it."""
CREATE_NEW_PROCESS_GROUP = 0x00000200
"""``subprocess.CREATE_NEW_PROCESS_GROUP`` (only defined on Windows)."""
_WINDOWS_SUFFIXES = frozenset({".exe", ".cmd", ".bat", ".com"})


class CliNotFound(EngineUnavailable):
    """The executable could not be started (missing, or not executable)."""


class CliTimeout(EngineUnavailable):
    """The process ran longer than its timeout and was killed."""

    def __init__(self, message: str, *, timeout: float) -> None:
        super().__init__(message)
        self.timeout = timeout


@dataclass(frozen=True)
class CliResult:
    """What a finished process produced."""

    returncode: int
    stdout_lines: list[str]
    """Every stdout line, decoded as UTF-8 (invalid bytes replaced), without line endings."""
    stderr: str
    """The tail of stderr (at most :data:`STDERR_KEEP` bytes), decoded as UTF-8."""

    @property
    def ok(self) -> bool:
        return self.returncode == 0


@contextlib.contextmanager
def isolated_workdir(prefix: str = "obt-cli-") -> Generator[Path]:
    """A fresh, empty temporary directory, removed afterwards (with anything written into it).

    Removal is best effort: on Windows a process that is still exiting can keep the folder open
    for a moment, and that must not hide the run's own result or error.
    """
    with tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True) as path:
        yield Path(path)


def _display_name(executable: str) -> str:
    """``codex`` for ``/usr/bin/codex`` and for ``C:\\...\\npm\\codex.cmd``."""
    path = Path(executable)
    return path.stem if path.suffix.lower() in _WINDOWS_SUFFIXES else path.name


def _spawn_options() -> dict[str, Any]:
    """Start the child in its own process group / session, so it can be killed as a whole."""
    if sys.platform == "win32":
        return {"creationflags": CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _taskkill() -> str:
    """The absolute path of ``taskkill.exe`` (never looked up on ``PATH``)."""
    root = os.environ.get("SYSTEMROOT") or r"C:\Windows"  # Windows env names ignore case
    return os.path.join(root, "System32", "taskkill.exe")


async def _kill_tree_windows(process: asyncio.subprocess.Process) -> None:
    """Kill ``process`` and every process it started (``taskkill /T /F``), then the process
    itself in case ``taskkill`` could not run."""
    if process.returncode is not None:
        # The tree is walked from the leader: once it has exited, its children cannot be
        # found any more (unlike a POSIX process group). Nothing left to do.
        return
    try:
        killer = await asyncio.create_subprocess_exec(
            _taskkill(),
            "/T",
            "/F",
            "/PID",
            str(process.pid),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(killer.wait(), KILL_GRACE_SECONDS)
    except (OSError, TimeoutError) as exc:
        logger.debug("taskkill failed for pid %d: %s", process.pid, exc)
    with contextlib.suppress(ProcessLookupError):
        process.kill()


async def _kill_group(process: asyncio.subprocess.Process) -> None:
    """Kill the process and every process in its group; ignore those already gone."""
    # A direct sys.platform check (not a helper), so type checkers on Windows skip the POSIX
    # calls below, which do not exist there.
    if sys.platform == "win32":
        await _kill_tree_windows(process)
        return
    # With start_new_session the child leads its own group: pgid == pid. This also reaches
    # grandchildren that outlive the leader (e.g. helper processes the vendor tool started).
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)


async def _reap(process: asyncio.subprocess.Process) -> None:
    with contextlib.suppress(TimeoutError, ProcessLookupError):
        await asyncio.wait_for(process.wait(), KILL_GRACE_SECONDS)


async def _feed(process: asyncio.subprocess.Process, data: bytes | None) -> None:
    stream = process.stdin
    if stream is None:  # pragma: no cover - stdin is always a pipe here
        return
    try:
        if data:
            stream.write(data)
            await stream.drain()
    except (BrokenPipeError, ConnectionResetError):
        pass  # the process exited without reading everything; its exit status says why
    finally:
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            stream.close()


async def _read_lines(
    process: asyncio.subprocess.Process,
    lines: list[str],
    on_line: Callable[[str], None] | None,
) -> None:
    stream = process.stdout
    if stream is None:  # pragma: no cover - stdout is always a pipe here
        return
    while True:
        raw = await stream.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        lines.append(line)
        if on_line is not None:
            on_line(line)


async def _read_stderr(process: asyncio.subprocess.Process, chunks: bytearray) -> None:
    stream = process.stderr
    if stream is None:  # pragma: no cover - stderr is always a pipe here
        return
    while True:
        data = await stream.read(65536)
        if not data:
            return
        chunks.extend(data)
        if len(chunks) > STDERR_KEEP:
            del chunks[: len(chunks) - STDERR_KEEP]


async def run_cli(
    args: Sequence[str],
    *,
    stdin: str | None = None,
    timeout: float | None,  # noqa: ASYNC109 - on expiry the process group must be killed too
    cwd: str | os.PathLike[str] | None = None,
    env: Mapping[str, str] | None = None,
    on_line: Callable[[str], None] | None = None,
) -> CliResult:
    """Run ``args`` (``args[0]`` is the executable) and wait for it to finish.

    - ``stdin`` is written to the process and the pipe is closed (``None``: empty stdin).
    - stdout is read line by line; ``on_line`` is called for each line as it arrives.
    - ``timeout`` bounds the whole run; on expiry the process group is killed and
      :class:`CliTimeout` is raised. ``None`` means no limit.
    - On cancellation the process group is killed before ``CancelledError`` propagates.
      (Windows: the process tree, see the module docstring.)
    - ``cwd``: the working directory; ``None`` runs in a fresh temporary directory that is
      removed afterwards.
    - ``env``: the complete environment of the child (``None`` inherits ours).

    A non-zero exit status is *not* an error here: it is reported in :class:`CliResult` with
    stderr, and the engine decides what it means. Raises :class:`CliNotFound` when the
    executable cannot be started.
    """
    if not args:
        raise ValueError("args must name an executable")
    if cwd is None:
        with isolated_workdir() as workdir:
            return await run_cli(
                args, stdin=stdin, timeout=timeout, cwd=workdir, env=env, on_line=on_line
            )

    executable = args[0]
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=dict(env) if env is not None else None,
            limit=STREAM_LIMIT,
            **_spawn_options(),
        )
    except OSError as exc:
        # Missing, not executable, or not a program at all (ENOEXEC; WinError 193 on Windows).
        message = f"Could not start `{_display_name(executable)}`: {exc.strerror or exc}"
        raise CliNotFound(message) from exc

    lines: list[str] = []
    stderr = bytearray()
    payload = stdin.encode("utf-8") if stdin is not None else None
    try:
        async with asyncio.timeout(timeout):
            await asyncio.gather(
                _feed(process, payload),
                _read_lines(process, lines, on_line),
                _read_stderr(process, stderr),
            )
            returncode = await process.wait()
    except TimeoutError:
        await _kill_group(process)
        await _reap(process)
        limit = timeout or 0.0
        message = f"`{_display_name(executable)}` did not finish within {limit:g} s"
        raise CliTimeout(message, timeout=limit) from None
    except BaseException:
        # Cancellation (or a failing on_line callback): leave nothing running behind us.
        await _kill_group(process)
        await _reap(process)
        raise
    # The leader exited; also stop anything it left behind in its group.
    await _kill_group(process)
    return CliResult(
        returncode=returncode,
        stdout_lines=lines,
        stderr=stderr.decode("utf-8", errors="replace"),
    )


# ---------------------------------------------------------------------------- shared helpers


def json_events(lines: Sequence[str]) -> list[dict[str, Any]]:
    """Decode the JSON objects among ``lines``; other lines (banners, blanks) are skipped."""
    events: list[dict[str, Any]] = []
    for line in lines:
        text = line.strip()
        if not text.startswith("{"):
            continue
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            events.append(cast(dict[str, Any], value))
    return events


_DELAY_TRIGGER_RE = re.compile(
    r"(?:retry|try again|resets?|available again)\s+(?:in|after)\s*:?\s*"
    r"|retry[-_ ]?delay\"?\s*[:=]\s*\"?|retry[-_ ]?after\"?\s*[:=]\s*\"?",
    re.IGNORECASE,
)
_DURATION_PART_RE = re.compile(
    r"\s*,?\s*(?:and\s+)?(\d+(?:\.\d+)?)\s*"
    r"(milliseconds?|ms|days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?![a-z])",
    re.IGNORECASE,
)
_UNIT_SECONDS = {"ms": 0.001, "d": 86400.0, "h": 3600.0, "m": 60.0, "s": 1.0}


def _unit_seconds(unit: str) -> float:
    unit = unit.lower()
    if unit.startswith("ms") or unit.startswith("milli"):
        return _UNIT_SECONDS["ms"]
    if unit.startswith("min"):
        return _UNIT_SECONDS["m"]
    return _UNIT_SECONDS[unit[0]]


def retry_after_from_text(text: str) -> float | None:
    """Read a delay such as ``try again in 2 hours 5 minutes``, ``Please retry in 30.5s``,
    ``reset after 1h2m3s`` or ``"retryDelay": "30s"`` out of a vendor message, in seconds.

    Returns ``None`` when the message gives no relative delay (e.g. an absolute time).
    """
    for trigger in _DELAY_TRIGGER_RE.finditer(text):
        position = trigger.end()
        total = 0.0
        found = False
        while True:
            part = _DURATION_PART_RE.match(text, position)
            if part is None:
                break
            total += float(part.group(1)) * _unit_seconds(part.group(2))
            found = True
            position = part.end()
        if found:
            return total
    return None
