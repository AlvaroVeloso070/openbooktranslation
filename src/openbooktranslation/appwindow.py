"""The app's own window: a Chromium-based browser in app mode (ADR 0018).

``obt launch`` opens the UI in a window of its own (no tabs, no address bar, the app's icon)
when Chrome, Chromium, Edge or Brave is installed, and falls back to the default browser
otherwise. Pure functions find the browser (:func:`find_chromium`) and build its command line
(:func:`app_window_command`); :func:`open_app_window` starts it.

The window runs with a **profile of its own** (``<data>/app-window``), apart from the user's
everyday browser profile. So the browser process started here lives exactly as long as the app's
windows: the launcher waits for it and stops the server when the last window closes. When a
browser already runs with that profile (a window left open by an earlier run, or by the run
before an update), the new process hands the window over to it and ends at once; on Linux and
macOS :func:`profile_owner_pid` then names the process to wait for instead.

Browsers packaged as a snap or a Flatpak are skipped: their sandbox cannot use a profile folder
in the app's data directory.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Literal, Protocol

from openbooktranslation.desktop import APP_ID, OsName, current_os

logger = logging.getLogger(__name__)

WindowMode = Literal["app", "browser"]
"""``app``: the app's own window when a Chromium-based browser is installed; ``browser``: a tab
of the default browser."""
DEFAULT_WINDOW_MODE: WindowMode = "app"
PROFILE_FOLDER = "app-window"
WINDOW_SIZE = (1280, 860)

LINUX_COMMANDS = (
    "google-chrome-stable",
    "google-chrome",
    "chromium-browser",
    "chromium",
    "microsoft-edge-stable",
    "microsoft-edge",
    "brave-browser",
    "brave",
)
MACOS_APPS = ("Google Chrome", "Chromium", "Microsoft Edge", "Brave Browser")
WINDOWS_EXES = (
    ("ProgramFiles", r"Google\Chrome\Application\chrome.exe"),
    ("ProgramFiles(x86)", r"Google\Chrome\Application\chrome.exe"),
    ("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe"),
    ("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"),
    ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe"),
    ("ProgramFiles", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
    ("LOCALAPPDATA", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
    ("LOCALAPPDATA", r"Chromium\Application\chrome.exe"),
)
_SANDBOX_MARKERS = (b"/snap/", b"flatpak run")
SINGLETON_LOCK = "SingletonLock"
"""Linux and macOS: a symbolic link in the profile folder to ``<hostname>-<pid>`` of the browser
process that uses the profile."""
_LOCK_TARGET = re.compile(r"-(\d+)$")
_SCRIPT_LIMIT = 64 * 1024


class AppWindow(Protocol):
    """The browser process showing the app (a :class:`subprocess.Popen`)."""

    def wait(self) -> int: ...


Spawner = Callable[[Sequence[str]], AppWindow]


def profile_dir(data_dir: Path) -> Path:
    """The window's own browser profile."""
    return data_dir / PROFILE_FOLDER


def profile_owner_pid(profile: Path) -> int | None:
    """The browser process using ``profile``, from its ``SingletonLock`` (``None`` on Windows,
    which keeps no such link, or when no browser uses it)."""
    try:
        target = os.readlink(profile / SINGLETON_LOCK)
    except OSError:
        return None
    match = _LOCK_TARGET.search(target)
    return int(match.group(1)) if match else None


def _read_head(path: Path) -> bytes:
    try:
        if path.stat().st_size > _SCRIPT_LIMIT:
            return b""  # a real browser binary, not a wrapper script
        return path.read_bytes()
    except OSError:
        return b""


def is_sandboxed(path: Path, read: Callable[[Path], bytes] = _read_head) -> bool:
    """Whether ``path`` is (or is a wrapper script for) a snap or a Flatpak."""
    resolved = os.path.realpath(path)
    # Compare as a POSIX path: on Windows (where tests run too) realpath adds a drive and
    # backslashes, so "/snap/bin/chromium" becomes "D:\snap\bin\chromium".
    posix = os.path.splitdrive(resolved)[1].replace(os.sep, "/")
    if posix.startswith("/snap/") or "/flatpak/" in posix:
        return True
    head = read(Path(resolved))
    return any(marker in head for marker in _SANDBOX_MARKERS)


def find_chromium(
    os_name: OsName | None = None,
    *,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
    exists: Callable[[Path], bool] = Path.is_file,
    sandboxed: Callable[[Path], bool] = is_sandboxed,
) -> Path | None:
    """The first Chrome, Chromium, Edge or Brave installed, else ``None``."""
    os_name = os_name or current_os()
    env = os.environ if env is None else env
    if os_name == "windows":
        for variable, relative in WINDOWS_EXES:
            root = env.get(variable, "")
            if root:
                candidate = Path(root, *relative.split("\\"))
                if exists(candidate):
                    return candidate
        return None
    if os_name == "macos":
        home = Path.home() if home is None else home
        for folder in (Path("/Applications"), home / "Applications"):
            for name in MACOS_APPS:
                candidate = folder / f"{name}.app" / "Contents" / "MacOS" / name
                if exists(candidate):
                    return candidate
        return None
    for command in LINUX_COMMANDS:
        found = which(command)
        if found is None:
            continue
        path = Path(found)
        if sandboxed(path):
            logger.debug("skipping %s: a snap or Flatpak cannot use the app's profile", path)
            continue
        return path
    return None


def app_window_command(browser: Path, url: str, profile: Path) -> list[str]:
    """The command line that opens ``url`` in an app window with the app's own profile."""
    width, height = WINDOW_SIZE
    return [
        str(browser),
        f"--app={url}",
        f"--user-data-dir={profile}",
        f"--class={APP_ID}",  # Linux: the window class the desktop entry names
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate",  # the page says so too (index.html); not in this window
        f"--window-size={width},{height}",
    ]


if os.name == "nt":  # pragma: no cover - Windows only
    _CREATION_FLAGS: int = subprocess.CREATE_NEW_PROCESS_GROUP
else:
    _CREATION_FLAGS = 0


def spawn(command: Sequence[str]) -> AppWindow:
    """Start the browser quietly (its own session, so a Ctrl-C meant for the server does not
    reach it), keeping the process so that the launcher can wait for it."""
    return subprocess.Popen(  # noqa: S603 - a browser found above, with fixed arguments
        list(command),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
        creationflags=_CREATION_FLAGS,
    )


def open_app_window(
    url: str, *, browser: Path, profile: Path, run: Spawner = spawn
) -> AppWindow | None:
    """Open ``url`` in an app window; ``None`` when the browser cannot be started."""
    try:
        profile.mkdir(parents=True, exist_ok=True)
        return run(app_window_command(browser, url, profile))
    except OSError as exc:
        logger.warning("cannot open the app window with %s: %s", browser, exc)
        return None
