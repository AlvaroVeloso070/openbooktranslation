"""Find the vendor tools (``claude``, ``codex``, ``gemini``, ``node``) beyond ``PATH`` (ADR 0012).

An app started from the macOS Finder, a Linux menu or a Windows shortcut gets a minimal
``PATH`` without ``~/.local/bin``, ``/opt/homebrew/bin`` or npm's global prefix, so a tool the
user installed correctly would look missing. :func:`find_cli` looks, in this order, at:

1. the path the user set for the engine (``engines.<id>.cli_path`` in ``settings.yaml``),
2. ``PATH`` (``shutil.which``),
3. a fixed list of standard install locations per OS (:func:`standard_dirs`).

:func:`child_env` builds the environment of the tool's process: the tool's folder and the
folder of ``node`` (found the same way) go first on ``PATH``, since npm-installed CLIs are
``#!/usr/bin/env node`` scripts.

Locating a tool only checks that an executable file exists (``stat``). Nothing here opens,
lists or reads anything in a tool's configuration or credential folders (ADR 0002): the one
folder under ``~/.claude`` in the list, ``~/.claude/local``, is the Claude CLI's legacy
*binary* folder, and only the executable's own path in it is checked.

Everything is injectable (``which``, ``platform``, ``home``, ``env``, ``root``) so tests can
run against a fake file system for any OS.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ToolSource = Literal["settings", "path", "standard"]
Which = Callable[[str], str | None]

SOURCE_LABELS: dict[ToolSource, str] = {
    "settings": "settings",
    "path": "PATH",
    "standard": "standard location",
}
"""How ``obt doctor`` names where a tool was found."""

DEFAULT_PATHEXT = ".COM;.EXE;.BAT;.CMD"
NODE = "node"

NPM_PREFIX_VARIABLES = ("npm_config_prefix", "NPM_CONFIG_PREFIX")
LOOKUP_VARIABLES = (
    *NPM_PREFIX_VARIABLES,
    "NVM_DIR",
    "NVM_SYMLINK",
    "APPDATA",
    "LOCALAPPDATA",
    "USERPROFILE",
    "ProgramFiles",
    "PATHEXT",
)
"""Environment variables :func:`standard_dirs` and :func:`find_cli` read (and nothing else)."""

_NODE_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


@dataclass(frozen=True)
class LocatedTool:
    """A tool that was found: its path and where it was found."""

    path: str
    source: ToolSource

    @property
    def source_label(self) -> str:
        return SOURCE_LABELS[self.source]


def default_home() -> Path:
    """The user's home folder (tests point it at a fake tree)."""
    return Path.home()


def default_root() -> Path:
    """Where absolute system folders such as ``/usr/local/bin`` live (tests use a fake tree)."""
    return Path("/")


def _is_windows(platform: str) -> bool:
    return platform == "win32"


def _system_dir(root: Path, absolute: str) -> Path:
    return root / absolute.lstrip("/")


def _latest_nvm_bin(nvm_dir: Path) -> Path | None:
    """``<nvm>/versions/node/<highest version>/bin``, when nvm has installed any Node.js."""
    versions = nvm_dir / "versions" / "node"
    if not versions.is_dir():
        return None
    best: tuple[tuple[int, int, int], Path] | None = None
    for entry in versions.iterdir():
        match = _NODE_VERSION.match(entry.name)
        if match is None or not entry.is_dir():
            continue
        key = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if best is None or key > best[0]:
            best = (key, entry)
    return None if best is None else best[1] / "bin"


def standard_dirs(
    *,
    platform: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
    root: Path | None = None,
) -> list[Path]:
    """The standard install folders for ``platform``, most specific first.

    - **Linux and macOS:** ``~/.local/bin`` (the Claude and Codex installers, pipx),
      ``~/.claude/local`` (the Claude CLI's legacy binary folder), npm's global prefix
      (``npm_config_prefix``, then ``~/.npm-global/bin``), ``~/.volta/bin``, the newest
      Node.js installed by nvm, Homebrew (``/opt/homebrew/bin`` on macOS,
      ``/home/linuxbrew/.linuxbrew/bin`` on Linux), ``/usr/local/bin``, ``/snap/bin`` (Linux),
      ``/usr/bin`` and, on macOS, the Ollama app bundle.
    - **Windows:** ``%APPDATA%\\npm`` (npm's global prefix, or ``npm_config_prefix``),
      ``%USERPROFILE%\\.local\\bin`` (the Claude installer), ``%LOCALAPPDATA%\\Microsoft\\WinGet\\
      Links`` (winget), ``%LOCALAPPDATA%\\Programs\\Ollama`` (Ollama's default folder),
      ``%NVM_SYMLINK%`` and ``%ProgramFiles%\\nodejs`` (Node.js).
    """
    platform = sys.platform if platform is None else platform
    home = default_home() if home is None else home
    env = os.environ if env is None else env
    root = default_root() if root is None else root
    prefix = next((env[name] for name in NPM_PREFIX_VARIABLES if env.get(name)), None)

    dirs: list[Path] = []
    if _is_windows(platform):
        appdata = env.get("APPDATA")
        local = env.get("LOCALAPPDATA")
        profile = env.get("USERPROFILE") or str(home)
        if prefix:
            dirs.append(Path(prefix))
        if appdata:
            dirs.append(Path(appdata) / "npm")
        dirs.append(Path(profile) / ".local" / "bin")
        if local:
            dirs += [
                Path(local) / "Microsoft" / "WinGet" / "Links",
                Path(local) / "Programs" / "Ollama",
            ]
        if env.get("NVM_SYMLINK"):
            dirs.append(Path(env["NVM_SYMLINK"]))
        if env.get("ProgramFiles"):
            dirs.append(Path(env["ProgramFiles"]) / "nodejs")
        return dirs

    macos = platform == "darwin"
    dirs += [home / ".local" / "bin", home / ".claude" / "local"]
    if prefix:
        dirs.append(Path(prefix) / "bin")
    dirs += [home / ".npm-global" / "bin", home / ".volta" / "bin"]
    nvm_bin = _latest_nvm_bin(Path(env["NVM_DIR"]) if env.get("NVM_DIR") else home / ".nvm")
    if nvm_bin is not None:
        dirs.append(nvm_bin)
    if macos:
        dirs.append(_system_dir(root, "/opt/homebrew/bin"))
    else:
        dirs.append(_system_dir(root, "/home/linuxbrew/.linuxbrew/bin"))
    dirs.append(_system_dir(root, "/usr/local/bin"))
    if not macos:
        dirs.append(_system_dir(root, "/snap/bin"))
    dirs.append(_system_dir(root, "/usr/bin"))
    if macos:
        dirs.append(_system_dir(root, "/Applications/Ollama.app/Contents/Resources"))
    return dirs


def _candidate_names(name: str, platform: str, env: Mapping[str, str]) -> list[str]:
    """``name`` on POSIX; on Windows, ``name`` with each ``PATHEXT`` extension (``.exe``,
    ``.cmd``, ...), or ``name`` itself when it already has one of them."""
    if not _is_windows(platform):
        return [name]
    extensions = [
        ext.lower() for ext in (env.get("PATHEXT") or DEFAULT_PATHEXT).split(";") if ext.strip()
    ]
    if Path(name).suffix.lower() in extensions:
        return [name]
    return [name + ext for ext in extensions]


def _is_executable(path: Path, platform: str) -> bool:
    """An existing file that may be run (on Windows the extension decides, not a mode bit)."""
    try:
        if not path.is_file():
            return False
    except OSError:
        return False
    return _is_windows(platform) or os.access(path, os.X_OK)


def _find_in(directory: Path, name: str, platform: str, env: Mapping[str, str]) -> Path | None:
    for candidate in _candidate_names(name, platform, env):
        path = directory / candidate
        if _is_executable(path, platform):
            return path
    return None


def find_cli(
    name: str,
    override: str | None = None,
    *,
    which: Which | None = None,
    platform: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
    root: Path | None = None,
) -> LocatedTool | None:
    """Find the tool ``name``, or ``None`` when it is nowhere to be found.

    ``override`` (the engine's ``cli_path`` setting) is an executable file, or a folder that
    holds ``name``; one that is neither is skipped, and the search goes on. ``which`` is
    ``shutil.which`` by default (looked up at call time) and its answer is trusted as is.
    """
    platform = sys.platform if platform is None else platform
    env = os.environ if env is None else env
    if override:
        path = Path(override).expanduser()
        if _is_executable(path, platform):
            return LocatedTool(str(path), "settings")
        if path.is_dir():
            found = _find_in(path, name, platform, env)
            if found is not None:
                return LocatedTool(str(found), "settings")
    on_path = (shutil.which if which is None else which)(name)
    if on_path is not None:
        return LocatedTool(on_path, "path")
    for directory in standard_dirs(platform=platform, home=home, env=env, root=root):
        found = _find_in(directory, name, platform, env)
        if found is not None:
            return LocatedTool(str(found), "standard")
    return None


def path_key(env: Mapping[str, str], platform: str | None = None) -> str:
    """The name of the ``PATH`` variable in ``env`` (Windows keeps it as ``Path`` too)."""
    platform = sys.platform if platform is None else platform
    if _is_windows(platform):
        for key in env:
            if key.upper() == "PATH":
                return key
    return "PATH"


def child_env(
    tool_path: str,
    *,
    env: Mapping[str, str] | None = None,
    which: Which | None = None,
    platform: str | None = None,
    home: Path | None = None,
    root: Path | None = None,
) -> dict[str, str]:
    """A copy of ``env`` (default: ours) for running ``tool_path``: the tool's folder and the
    folder of ``node`` (found like any tool) go first on ``PATH`` when they are not on it."""
    platform = sys.platform if platform is None else platform
    result = dict(os.environ if env is None else env)
    separator = ";" if _is_windows(platform) else ":"
    key = path_key(result, platform)
    current = [entry for entry in result.get(key, "").split(separator) if entry]

    folders: list[str] = []
    node = find_cli(NODE, which=which, platform=platform, home=home, env=result, root=root)
    for path in (tool_path, None if node is None else node.path):
        if path is None or not os.path.isabs(path):
            continue
        folder = str(Path(path).parent)
        if folder not in current and folder not in folders:
            folders.append(folder)
    result[key] = separator.join([*folders, *current])
    return result
