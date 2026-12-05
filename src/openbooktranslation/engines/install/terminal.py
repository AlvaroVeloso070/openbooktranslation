"""Open a terminal window running a command (E15-4, ADR 0012 decision 3).

Used for the vendors' sign-in commands (``claude``, ``codex login``, ``gemini``) and for
``terminal`` install recipes (those that need ``sudo`` or answers). The window belongs to the
user: the app starts it and lets go. Its output is never captured (stdin, stdout and stderr of
the launcher go to ``/dev/null``), nothing is typed into it, and the result is learned only from
the engine's ``health()`` check.

- **Windows:** Windows Terminal (``wt new-tab``) when present, else ``cmd /c start "" …``; the
  command runs in ``cmd /k`` so the window stays open afterwards.
- **macOS:** ``osascript`` tells Terminal.app to ``do script`` the command.
- **Linux:** the first of :data:`LINUX_TERMINALS` that exists, each with its own "run this
  command" flag; the command runs in ``sh`` and waits for Enter before the window closes.
  Without a display (``DISPLAY`` / ``WAYLAND_DISPLAY``) or a terminal, nothing opens.

When nothing can be opened, the result says so and carries the command to copy.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from openbooktranslation.engines.install.recipes import command_text

Which = Callable[[str], str | None]
Spawn = Callable[..., Any]

HOLD_SCRIPT = '"$@"; printf "\\n%s" "Press Enter to close this window. "; read _'
"""``sh -c`` script that runs its arguments, then waits for Enter (so errors stay visible)."""

LINUX_TERMINALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("x-terminal-emulator", ("-e",)),
    ("ptyxis", ("--new-window", "--")),
    ("gnome-terminal", ("--",)),
    ("konsole", ("-e",)),
    ("xfce4-terminal", ("-x",)),
    ("kgx", ("--",)),
    ("xterm", ("-e",)),
)
"""Linux terminals in order of preference, with the flag after which the command's own
arguments follow (each takes the rest of its command line as the program and arguments)."""


@dataclass(frozen=True)
class TerminalResult:
    opened: bool
    """Whether a terminal window was started."""
    command: str
    """The command, quoted for this OS (to copy when nothing opened)."""
    terminal: str | None = None
    """The terminal used (``wt``, ``cmd``, ``Terminal.app``, ``gnome-terminal``, ...)."""


def applescript_string(text: str) -> str:
    """``text`` as an AppleScript string literal."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def terminal_argv(
    argv: Sequence[str],
    *,
    platform: str,
    which: Which,
    env: Mapping[str, str] | None = None,
) -> tuple[list[str], str] | None:
    """The launcher command that opens a window running ``argv``, and the terminal's name;
    ``None`` when no terminal is available."""
    command = list(argv)
    if platform == "win32":
        wt = which("wt")
        if wt is not None:
            return [wt, "new-tab", "cmd", "/k", *command], "wt"
        return ["cmd", "/c", "start", "", "cmd", "/k", *command], "cmd"
    if platform == "darwin":
        line = applescript_string(shlex_join(command))
        script = f'tell application "Terminal" to do script {line}'
        return (
            [
                "osascript",
                "-e",
                script,
                "-e",
                'tell application "Terminal" to activate',
            ],
            "Terminal.app",
        )
    environ = os.environ if env is None else env
    if not (environ.get("DISPLAY") or environ.get("WAYLAND_DISPLAY")):
        return None
    for name, flags in LINUX_TERMINALS:
        path = which(name)
        if path is not None:
            return [path, *flags, "sh", "-c", HOLD_SCRIPT, "sh", *command], name
    return None


def shlex_join(argv: Sequence[str]) -> str:
    return command_text(list(argv), windows=False)


def _popen(args: list[str], **kwargs: Any) -> Any:  # pragma: no cover - replaced in tests
    process = subprocess.Popen(args, **kwargs)  # noqa: S603 - an argument list, no shell
    # Reap the launcher when it exits (most return at once; the window lives on).
    threading.Thread(target=process.wait, daemon=True).start()
    return process


def open_terminal(
    argv: Sequence[str],
    *,
    platform: str | None = None,
    which: Which | None = None,
    env: Mapping[str, str] | None = None,
    spawn: Spawn | None = None,
) -> TerminalResult:
    """Open a terminal window running ``argv``; never waits for it, never reads its output.

    ``env`` is the environment of the launcher (and so, mostly, of the command). Returns
    ``opened=False`` with the command to copy when no terminal can be started.
    """
    platform = sys.platform if platform is None else platform
    which = shutil.which if which is None else which
    command = command_text(list(argv), windows=platform == "win32")
    launch = terminal_argv(argv, platform=platform, which=which, env=env)
    if launch is None:
        return TerminalResult(opened=False, command=command)
    args, name = launch
    options: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "env": None if env is None else dict(env),
        "close_fds": True,
    }
    if platform != "win32":
        options["start_new_session"] = True
    try:
        (spawn or _popen)(args, **options)
    except OSError:
        return TerminalResult(opened=False, command=command)
    return TerminalResult(opened=True, command=command, terminal=name)
