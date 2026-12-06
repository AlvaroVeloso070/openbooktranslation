"""Start Ollama when it is installed but not running.

Only when the user asks to use it: the **Start Ollama** button (Settings → Engines, the
assistant, the engine select), or a translation or an analysis with a local Ollama that is
stopped (:class:`openbooktranslation.engines.ollama.OllamaEngine`). A health check never starts
it. What runs is Ollama's own app
where there is one, so it behaves as if the user had opened it (tray icon, its own settings),
and it keeps running when OpenBookTranslation stops: Ollama is the user's, not ours.

- **Windows:** ``ollama app.exe`` next to ``ollama.exe`` (the installer puts both in
  ``%LOCALAPPDATA%\\Programs\\Ollama``); without it, ``ollama serve``.
- **macOS:** ``open -a <the Ollama.app>`` for the app bundle ``ollama`` lives in, or
  ``/Applications/Ollama.app``; without one, ``ollama serve``.
- **Linux:** the install script sets Ollama up as a systemd service, which only ``sudo
  systemctl start ollama`` can start: the app shows that command instead of running anything.
  Without the service, ``ollama serve``.

The process is detached (its own session or process group, no console, no inherited
streams) and never waited for. Nothing here reads Ollama's files.
"""

from __future__ import annotations

import os
import subprocess
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from openbooktranslation.engines.install.recipes import command_text

SYSTEMD_UNITS = (
    "/etc/systemd/system/ollama.service",
    "/usr/lib/systemd/system/ollama.service",
    "/lib/systemd/system/ollama.service",
)
"""Where Ollama's Linux install script (or a distribution package) puts its service."""
SYSTEMD_COMMAND = "sudo systemctl start ollama"
MACOS_APP = "/Applications/Ollama.app"
WINDOWS_APP = "ollama app.exe"

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
"""``subprocess`` constants that only exist on Windows."""

Exists = Callable[[str], bool]
Spawn = Callable[..., Any]


@dataclass(frozen=True)
class StartPlan:
    """How to start Ollama here: ``argv`` to run, or a ``manual`` command for the user."""

    argv: tuple[str, ...] = ()
    manual: str | None = None
    """A command the user has to run (it needs ``sudo``); ``argv`` is then empty."""


def start_plan(ollama_path: str, platform: str, *, exists: Exists = os.path.exists) -> StartPlan:
    """How to start the Ollama whose command is ``ollama_path`` on ``platform``."""
    if platform == "win32":
        app = str(PureWindowsPath(ollama_path).with_name(WINDOWS_APP))
        if exists(app):
            return StartPlan(argv=(app,))
        return StartPlan(argv=(ollama_path, "serve"))
    if platform == "darwin":
        bundle = _bundle_of(ollama_path)
        if bundle is None and exists(MACOS_APP):
            bundle = MACOS_APP
        if bundle is not None:
            return StartPlan(argv=("open", "-a", bundle))
        return StartPlan(argv=(ollama_path, "serve"))
    if any(exists(unit) for unit in SYSTEMD_UNITS):
        return StartPlan(manual=SYSTEMD_COMMAND)
    return StartPlan(argv=(ollama_path, "serve"))


def _bundle_of(path: str) -> str | None:
    """The ``.app`` bundle that holds ``path`` (``…/Ollama.app/Contents/Resources/ollama``)."""
    parts = PurePosixPath(path).parts
    for index, part in enumerate(parts):
        if part.endswith(".app"):
            return str(PurePosixPath(*parts[: index + 1]))
    return None


def _popen(args: list[str], **kwargs: Any) -> Any:  # pragma: no cover - replaced in tests
    process = subprocess.Popen(args, **kwargs)  # noqa: S603 - an argument list, no shell
    # Reap it if it ever exits while the app runs (Ollama normally outlives the app).
    threading.Thread(target=process.wait, daemon=True).start()
    return process


def start_detached(
    argv: tuple[str, ...],
    platform: str,
    *,
    env: Mapping[str, str] | None = None,
    spawn: Spawn | None = None,
) -> None:
    """Run ``argv`` detached from the app; raises ``OSError`` when it cannot start."""
    options: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "cwd": str(Path.home()),
        "env": None if env is None else dict(env),
        "close_fds": True,
    }
    if platform == "win32":
        options["creationflags"] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    (spawn or _popen)(list(argv), **options)


def display(plan: StartPlan, platform: str) -> str:
    """The plan as one line of text (what ran, or what the user should run)."""
    if plan.manual is not None:
        return plan.manual
    return command_text(list(plan.argv), windows=platform == "win32")
