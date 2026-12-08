"""Desktop shortcuts: an app-menu icon that runs ``obt launch`` (E14-2).

Pure functions build each system's files (:func:`desktop_entry`, :func:`info_plist`,
:func:`macos_launcher_script`, :func:`windows_shortcut_script`); :func:`install_shortcuts` and
:func:`remove_shortcuts` write or delete them under a given home folder.

- **Linux:** ``$XDG_DATA_HOME/applications/openbooktranslation.desktop`` (default
  ``~/.local/share``) and PNG icons in ``$XDG_DATA_HOME/icons/hicolor/<size>/apps/``; with
  ``desktop``, a copy in the XDG desktop folder when there is one. An icon cache that another
  app left in that ``hicolor`` folder is rebuilt (:func:`refresh_icon_cache`), or GNOME would
  not find the icon.
- **macOS:** ``~/Applications/OpenBookTranslation.app`` (``Info.plist``, a shell launcher,
  ``icon.icns``); with ``desktop``, a link to it on the desktop. Written locally, so it carries
  no quarantine attribute.
- **Windows:** ``OpenBookTranslation.lnk`` in the Start menu (and on the desktop), made by a
  PowerShell ``WScript.Shell`` call; no ``pywin32``.

Every shortcut runs the launcher's **absolute path** resolved now: apps started from a menu do
not get the shell's ``PATH``.
"""

from __future__ import annotations

import base64
import contextlib
import os
import plistlib
import re
import shutil
import subprocess
import sys
import sysconfig
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

APP_ID = "openbooktranslation"
APP_NAME = "OpenBookTranslation"
BUNDLE_ID = "io.github.alvaroveloso070.openbooktranslation"
COMMENT = "Translate whole books with the AI services you already use"
ICONS_DIR = Path(__file__).resolve().parent / "assets" / "icons"
ICON_SIZES = (16, 32, 48, 64, 128, 256, 512)
WINDOWS_LINK = f"{APP_NAME}.lnk"
MACOS_BUNDLE = f"{APP_NAME}.app"

OsName = Literal["linux", "macos", "windows"]
Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


class LauncherNotFound(Exception):
    """No ``obt`` executable to point a shortcut at."""


class ShortcutError(Exception):
    """A shortcut could not be written (e.g. PowerShell failed)."""


def current_os() -> OsName:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


# ---------------------------------------------------------------- the launcher


@dataclass(frozen=True)
class Launcher:
    """The command a shortcut runs."""

    path: Path
    """Absolute path of the executable."""
    args: tuple[str, ...] = ("launch",)
    gui: bool = False
    """A GUI script (``obt-app``): no console window on Windows."""

    def command(self) -> list[str]:
        return [str(self.path), *self.args]


def find_launcher(
    os_name: OsName | None = None,
    *,
    scripts_dir: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> Launcher:
    """The ``obt`` of this installation: the one next to this Python (a uv tool or virtual
    environment), else the one on ``PATH``. On Windows, ``obt-app.exe`` (no console window) when
    the installer exposed it."""
    os_name = os_name or current_os()
    folder = Path(sysconfig.get_path("scripts")) if scripts_dir is None else scripts_dir
    if os_name == "windows":
        gui = folder / "obt-app.exe"
        if gui.is_file():
            return Launcher(gui.absolute(), (), gui=True)
        console = folder / "obt.exe"
    else:
        console = folder / "obt"
    if console.is_file():
        return Launcher(console.absolute())
    found = which("obt")
    if found:
        return Launcher(Path(found).absolute())
    raise LauncherNotFound(
        f"cannot find the obt program (looked in {folder} and on PATH); install the app with "
        "the installer script or `uv tool install openbooktranslation` first"
    )


# ---------------------------------------------------------------- Linux


_EXEC_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")


def exec_quote(arg: str) -> str:
    """One argument of a desktop entry's ``Exec`` key, quoted as the XDG spec asks.

    Inside double quotes, ``"``, `````, ``$`` and ``\\`` take a backslash; then the whole value is
    escaped as a string value (``\\`` doubled), and ``%`` is doubled (field codes)."""
    if arg and not (_EXEC_RESERVED & set(arg)):
        quoted = arg
    else:
        quoted = '"' + re.sub(r'(["`$\\])', r"\\\1", arg) + '"'
    return quoted.replace("\\", "\\\\").replace("%", "%%")


def _string_value(text: str) -> str:
    """A desktop entry string value (no newlines)."""
    return text.replace("\\", "\\\\").replace("\n", " ")


def desktop_entry(launcher: Launcher) -> str:
    """The ``.desktop`` file (Desktop Entry Specification 1.5)."""
    exec_line = " ".join(exec_quote(part) for part in launcher.command())
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.5\n"
        f"Name={APP_NAME}\n"
        f"Comment={_string_value(COMMENT)}\n"
        f"Exec={exec_line}\n"
        f"TryExec={exec_quote(str(launcher.path))}\n"
        f"Icon={APP_ID}\n"
        "Terminal=false\n"
        "Categories=Office;\n"
        "Keywords=translate;translation;book;epub;ebook;\n"
        "StartupNotify=false\n"
        # The app window (appwindow.py) sets this class, so the dock shows it under this icon.
        f"StartupWMClass={APP_ID}\n"
    )


def _xdg_data_home(home: Path, env: Mapping[str, str]) -> Path:
    value = env.get("XDG_DATA_HOME", "")
    return Path(value) if value and os.path.isabs(value) else home / ".local" / "share"


def linux_desktop_dir(home: Path, env: Mapping[str, str]) -> Path | None:
    """The XDG desktop folder (``XDG_DESKTOP_DIR`` in ``user-dirs.dirs``, which is translated on
    many systems), if it exists."""
    config = env.get("XDG_CONFIG_HOME", "")
    config_home = Path(config) if config and os.path.isabs(config) else home / ".config"
    candidate = home / "Desktop"
    try:
        text = (config_home / "user-dirs.dirs").read_text(encoding="utf-8")
    except OSError:
        text = ""
    match = re.search(r'^XDG_DESKTOP_DIR="([^"]*)"', text, re.MULTILINE)
    if match:
        value = match.group(1).replace("$HOME", str(home))
        candidate = Path(value) if os.path.isabs(value) else home / value
    return candidate if candidate.is_dir() and candidate != home else None


@dataclass(frozen=True)
class LinuxPaths:
    entry: Path
    icons: dict[int, Path]
    desktop: Path | None

    @property
    def theme(self) -> Path:
        """The user's ``hicolor`` icon theme folder."""
        return next(iter(self.icons.values())).parents[2]


ICON_CACHE = "icon-theme.cache"
ICON_CACHE_TOOLS = ("gtk-update-icon-cache", "gtk4-update-icon-cache")


def refresh_icon_cache(
    theme: Path, run: Runner, which: Callable[[str], str | None] | None = None
) -> None:
    """Make GTK see the icons just added to (or removed from) the ``theme`` folder.

    Some apps run ``gtk-update-icon-cache`` on the user's ``hicolor`` folder, leaving an
    ``icon-theme.cache`` there. GTK trusts that cache while it is not older than the folder,
    and adding a file to ``hicolor/48x48/apps`` leaves ``hicolor``'s own time alone: the cache,
    which does not list our icon, keeps winning and GNOME shows a blank one. So the folder's time
    is moved to now (the cache is then stale and GTK reads the folders), and the cache is rebuilt
    when one of the GTK tools is installed."""
    with contextlib.suppress(OSError):
        os.utime(theme)
    if not (theme / ICON_CACHE).is_file():
        return
    find = which or shutil.which
    tool = next((found for name in ICON_CACHE_TOOLS if (found := find(name))), None)
    if tool is not None:
        _quiet(run, [tool, "--force", "--quiet", "--ignore-theme-index", str(theme)])


def linux_paths(home: Path, env: Mapping[str, str]) -> LinuxPaths:
    data = _xdg_data_home(home, env)
    desktop_dir = linux_desktop_dir(home, env)
    return LinuxPaths(
        entry=data / "applications" / f"{APP_ID}.desktop",
        icons={
            size: data / "icons" / "hicolor" / f"{size}x{size}" / "apps" / f"{APP_ID}.png"
            for size in ICON_SIZES
        },
        desktop=None if desktop_dir is None else desktop_dir / f"{APP_ID}.desktop",
    )


def _install_linux(
    launcher: Launcher, home: Path, env: Mapping[str, str], desktop: bool, run: Runner
) -> list[str]:
    paths = linux_paths(home, env)
    content = desktop_entry(launcher)
    written: list[str] = []
    paths.entry.parent.mkdir(parents=True, exist_ok=True)
    paths.entry.write_text(content, encoding="utf-8")
    written.append(str(paths.entry))
    for size, target in paths.icons.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ICONS_DIR / f"{APP_ID}-{size}.png", target)
        written.append(str(target))
    refresh_icon_cache(paths.theme, run)
    if paths.desktop is not None:
        if desktop:
            paths.desktop.write_text(content, encoding="utf-8")
            paths.desktop.chmod(0o755)
            # GNOME asks before running a desktop file unless it is marked trusted.
            if shutil.which("gio"):
                _quiet(run, ["gio", "set", str(paths.desktop), "metadata::trusted", "true"])
            written.append(str(paths.desktop))
        else:
            paths.desktop.unlink(missing_ok=True)
    return written


def _remove_linux(home: Path, env: Mapping[str, str], run: Runner) -> list[str]:
    paths = linux_paths(home, env)
    targets = [paths.entry, *paths.icons.values()]
    if paths.desktop is not None:
        targets.append(paths.desktop)
    removed = _unlink_all(targets)
    if paths.theme.is_dir():
        refresh_icon_cache(paths.theme, run)
    return removed


# ---------------------------------------------------------------- macOS


def info_plist(version: str) -> bytes:
    """The app bundle's ``Info.plist``. ``LSUIElement``: no Dock icon for the launcher script,
    which exits at once (the app itself lives in the browser)."""
    return plistlib.dumps(
        {
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleIdentifier": BUNDLE_ID,
            "CFBundleExecutable": "launcher",
            "CFBundleIconFile": "icon.icns",
            "CFBundlePackageType": "APPL",
            "CFBundleInfoDictionaryVersion": "6.0",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "LSUIElement": True,
            "LSApplicationCategoryType": "public.app-category.productivity",
            "NSHighResolutionCapable": True,
        }
    )


def sh_quote(arg: str) -> str:
    """``arg`` in single quotes for a POSIX shell."""
    return "'" + arg.replace("'", "'\\''") + "'"


def macos_launcher_script(launcher: Launcher) -> str:
    """``Contents/MacOS/launcher``: starts ``obt launch`` in the background and exits, so every
    click runs it again (``obt launch`` reuses a running app)."""
    command = " ".join(sh_quote(part) for part in launcher.command())
    return (
        "#!/bin/sh\n"
        f"# Starts {APP_NAME}. Written by `obt shortcuts install`, which rewrites it.\n"
        f"nohup {command} >/dev/null 2>&1 &\n"
    )


@dataclass(frozen=True)
class MacPaths:
    bundle: Path
    desktop: Path


def macos_paths(home: Path) -> MacPaths:
    return MacPaths(
        bundle=home / "Applications" / MACOS_BUNDLE, desktop=home / "Desktop" / MACOS_BUNDLE
    )


def _install_macos(launcher: Launcher, home: Path, desktop: bool, version: str) -> list[str]:
    paths = macos_paths(home)
    if paths.bundle.exists():
        shutil.rmtree(paths.bundle)
    contents = paths.bundle / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    (contents / "Info.plist").write_bytes(info_plist(version))
    (contents / "PkgInfo").write_text("APPL????", encoding="ascii")
    script = contents / "MacOS" / "launcher"
    script.write_text(macos_launcher_script(launcher), encoding="utf-8")
    script.chmod(0o755)
    shutil.copyfile(ICONS_DIR / f"{APP_ID}.icns", contents / "Resources" / "icon.icns")
    written = [str(paths.bundle)]
    if paths.desktop.is_symlink() or paths.desktop.exists():
        _unlink_all([paths.desktop])
    if desktop and paths.desktop.parent.is_dir():
        paths.desktop.symlink_to(paths.bundle, target_is_directory=True)
        written.append(str(paths.desktop))
    return written


def _remove_macos(home: Path) -> list[str]:
    paths = macos_paths(home)
    removed = _unlink_all([paths.desktop])
    if paths.bundle.is_dir():
        shutil.rmtree(paths.bundle)
        removed.append(str(paths.bundle))
    return removed


# ---------------------------------------------------------------- Windows


_PS_QUOTES = re.compile("(['\\u2018\\u2019\\u201a\\u201b])")


def ps_quote(text: str) -> str:
    """``text`` as a PowerShell single-quoted string. PowerShell also takes the typographic
    single quotes (U+2018 to U+201B) as quotes, so they are doubled too."""
    return "'" + _PS_QUOTES.sub(r"\1\1", text) + "'"


def windows_shortcut_script(launcher: Launcher, icon: Path, *, desktop: bool) -> str:
    """PowerShell that writes the ``.lnk`` files (Start menu, and the desktop with ``desktop``)
    and prints their paths. A console launcher starts minimized (``WindowStyle`` 7)."""
    lines = [
        "$ErrorActionPreference = 'Stop'",
        "$shell = New-Object -ComObject WScript.Shell",
        "$programs = [Environment]::GetFolderPath('Programs')",
        "$desk = [Environment]::GetFolderPath('Desktop')",
        "$folders = @($programs)",
        "$folders += $desk"
        if desktop
        else f"Remove-Item -LiteralPath (Join-Path $desk {ps_quote(WINDOWS_LINK)}) "
        "-ErrorAction SilentlyContinue",
        "foreach ($folder in $folders) {",
        f"  $path = Join-Path $folder {ps_quote(WINDOWS_LINK)}",
        "  $link = $shell.CreateShortcut($path)",
        f"  $link.TargetPath = {ps_quote(str(launcher.path))}",
        f"  $link.Arguments = {ps_quote(' '.join(launcher.args))}",
        "  $link.WorkingDirectory = $env:USERPROFILE",
        f"  $link.IconLocation = {ps_quote(f'{icon},0')}",
        f"  $link.Description = {ps_quote(COMMENT)}",
    ]
    if not launcher.gui:
        lines.append("  $link.WindowStyle = 7")
    lines += ["  $link.Save()", "  Write-Output $path", "}"]
    return "\n".join(lines) + "\n"


def windows_remove_script() -> str:
    """PowerShell that deletes the ``.lnk`` files and prints the ones it deleted."""
    return (
        "foreach ($folder in @([Environment]::GetFolderPath('Programs'), "
        "[Environment]::GetFolderPath('Desktop'))) {\n"
        f"  $path = Join-Path $folder {ps_quote(WINDOWS_LINK)}\n"
        "  if (Test-Path -LiteralPath $path) {\n"
        "    Remove-Item -LiteralPath $path\n"
        "    Write-Output $path\n"
        "  }\n"
        "}\n"
    )


def powershell_command(script: str) -> list[str]:
    """Run ``script`` with Windows PowerShell. ``-EncodedCommand`` (UTF-16LE, base64) keeps
    paths with spaces, quotes or non-ASCII letters intact, whatever the console code page."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-EncodedCommand",
        encoded,
    ]


def _run_powershell(run: Runner, script: str) -> list[str]:
    try:
        completed = run(powershell_command(script))
    except OSError as exc:
        raise ShortcutError(f"cannot run PowerShell: {exc}") from exc
    if completed.returncode != 0:
        raise ShortcutError(
            f"PowerShell failed (exit code {completed.returncode}): {completed.stderr.strip()}"
        )
    return [line.strip() for line in completed.stdout.splitlines() if line.strip()]


# ---------------------------------------------------------------- the thin layer


def _default_run(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed commands built above
        list(command), capture_output=True, text=True, check=False, timeout=60
    )


def _quiet(run: Runner, command: Sequence[str]) -> None:
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        run(command)


def _unlink_all(paths: Sequence[Path]) -> list[str]:
    removed: list[str] = []
    for path in paths:
        if path.is_symlink() or path.is_file():
            path.unlink()
            removed.append(str(path))
    return removed


def install_shortcuts(
    launcher: Launcher,
    *,
    version: str,
    home: Path,
    env: Mapping[str, str],
    os_name: OsName | None = None,
    desktop: bool = True,
    run: Runner = _default_run,
) -> list[str]:
    """Write (or rewrite) the shortcuts; returns what was written. Idempotent."""
    os_name = os_name or current_os()
    if os_name == "windows":
        icon = ICONS_DIR / f"{APP_ID}.ico"
        return _run_powershell(run, windows_shortcut_script(launcher, icon, desktop=desktop))
    if os_name == "macos":
        return _install_macos(launcher, home, desktop, version)
    return _install_linux(launcher, home, env, desktop, run)


def remove_shortcuts(
    *,
    home: Path,
    env: Mapping[str, str],
    os_name: OsName | None = None,
    run: Runner = _default_run,
) -> list[str]:
    """Delete the shortcuts; returns what was deleted. Idempotent."""
    os_name = os_name or current_os()
    if os_name == "windows":
        return _run_powershell(run, windows_remove_script())
    if os_name == "macos":
        return _remove_macos(home)
    return _remove_linux(home, env, run)
