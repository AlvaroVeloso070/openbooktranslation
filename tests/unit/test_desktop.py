"""Desktop shortcuts (E14-2): the files each system gets, built for a faked OS, and install /
remove against a temporary home folder (never the real one)."""

from __future__ import annotations

import base64
import os
import plistlib
import shlex
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from openbooktranslation import desktop
from openbooktranslation.desktop import Launcher

ODD_USER = "José O'Brien Ünal"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home" / ODD_USER
    path.mkdir(parents=True)
    return path


def assert_executable(path: Path) -> None:
    """The execute bits a Linux or macOS shortcut needs. A Windows file system has none (the
    shortcut is built there only to test it), so there is nothing to check."""
    if os.name != "nt":
        assert path.stat().st_mode & 0o111


def launcher_in(home: Path) -> Launcher:
    return Launcher(home / ".local" / "share" / "uv tools" / "obt env" / "bin" / "obt")


class FakeRun:
    """Records commands instead of running them; answers like PowerShell would."""

    def __init__(self, stdout: str = "", returncode: int = 0, stderr: str = "") -> None:
        self.calls: list[list[str]] = []
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr

    def __call__(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        return subprocess.CompletedProcess(command, self.returncode, self.stdout, self.stderr)


def decode_powershell(command: list[str]) -> str:
    assert command[:6] == [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-EncodedCommand",
    ]
    return base64.b64decode(command[6]).decode("utf-16-le")


# ---------------------------------------------------------------- Linux


def exec_words(entry: str) -> list[str]:
    """Undo the desktop-entry escaping of ``Exec`` and split it like a launcher does."""
    line = next(line for line in entry.splitlines() if line.startswith("Exec="))
    value = line.removeprefix("Exec=").replace("\\\\", "\\").replace("%%", "%")
    return shlex.split(value)


def test_desktop_entry_runs_the_absolute_launcher(home: Path) -> None:
    launcher = launcher_in(home)

    entry = desktop.desktop_entry(launcher)

    assert entry.startswith("[Desktop Entry]\n")
    assert "Type=Application\n" in entry
    assert "Name=OpenBookTranslation\n" in entry
    assert "Categories=Office;\n" in entry
    assert "Icon=openbooktranslation\n" in entry
    assert "Terminal=false\n" in entry
    # the class the app window sets (appwindow.app_window_command): the dock groups it here
    assert "StartupWMClass=openbooktranslation\n" in entry
    assert exec_words(entry) == [str(launcher.path), "launch"]
    assert launcher.path.is_absolute()


@pytest.mark.parametrize(
    ("arg", "expected"),
    [
        ("/usr/bin/obt", "/usr/bin/obt"),
        ("/home/a b/obt", '"/home/a b/obt"'),
        ('/x/"q"', '"/x/\\\\"q\\\\""'),
        ("/x/$HOME`", '"/x/\\\\$HOME\\\\`"'),
        ("/x/100%", "/x/100%%"),
        ("/home/José/obt", "/home/José/obt"),
    ],
)
def test_exec_quoting(arg: str, expected: str) -> None:
    assert desktop.exec_quote(arg) == expected


def test_linux_install_writes_the_entry_and_icons(home: Path) -> None:
    env = {"XDG_DATA_HOME": str(home / "data")}
    launcher = launcher_in(home)

    written = desktop.install_shortcuts(
        launcher, version="1.0", home=home, env=env, os_name="linux", run=FakeRun()
    )

    entry = home / "data" / "applications" / "openbooktranslation.desktop"
    assert entry.read_text(encoding="utf-8") == desktop.desktop_entry(launcher)
    for size in desktop.ICON_SIZES:
        icon = home / "data" / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        assert (icon / "openbooktranslation.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert str(entry) in written
    assert len(written) == 1 + len(desktop.ICON_SIZES)  # no desktop folder in this home


def test_linux_defaults_to_dot_local_share(home: Path) -> None:
    desktop.install_shortcuts(
        launcher_in(home), version="1.0", home=home, env={}, os_name="linux", run=FakeRun()
    )

    assert (home / ".local" / "share" / "applications" / "openbooktranslation.desktop").is_file()


def test_linux_desktop_icon_goes_to_the_translated_desktop_folder(home: Path) -> None:
    folder = home / "Área de Trabalho"
    folder.mkdir()
    (home / ".config").mkdir()
    (home / ".config" / "user-dirs.dirs").write_text(
        '# comment\nXDG_DESKTOP_DIR="$HOME/Área de Trabalho"\n', encoding="utf-8"
    )
    run = FakeRun()

    written = desktop.install_shortcuts(
        launcher_in(home), version="1.0", home=home, env={}, os_name="linux", run=run
    )

    copy = folder / "openbooktranslation.desktop"
    assert str(copy) in written
    assert_executable(copy)
    if run.calls:  # only where gio exists
        assert run.calls[0][:2] == ["gio", "set"]

    desktop.install_shortcuts(
        launcher_in(home), version="1.0", home=home, env={}, os_name="linux", desktop=False
    )
    assert not copy.exists()  # --no-desktop takes an earlier one away


def test_linux_install_and_remove_are_idempotent(home: Path) -> None:
    env = {"XDG_DATA_HOME": str(home / "data")}
    launcher = launcher_in(home)
    first = desktop.install_shortcuts(
        launcher, version="1", home=home, env=env, os_name="linux", run=FakeRun()
    )
    second = desktop.install_shortcuts(
        launcher, version="1", home=home, env=env, os_name="linux", run=FakeRun()
    )
    assert first == second

    removed = desktop.remove_shortcuts(home=home, env=env, os_name="linux")
    assert sorted(removed) == sorted(first)
    assert desktop.remove_shortcuts(home=home, env=env, os_name="linux") == []
    assert not (home / "data" / "applications" / "openbooktranslation.desktop").exists()


def stale_icon_cache(data: Path) -> Path:
    """The user's ``hicolor`` folder with an ``icon-theme.cache`` another app left there, both
    dated a week ago (GTK then trusts the cache, which does not list our icon)."""
    theme = data / "icons" / "hicolor"
    theme.mkdir(parents=True)
    cache = theme / desktop.ICON_CACHE
    cache.write_bytes(b"old cache")
    week_ago = time.time() - 7 * 24 * 3600
    os.utime(cache, (week_ago, week_ago))
    os.utime(theme, (week_ago, week_ago))
    return theme


def test_linux_install_rebuilds_an_icon_cache_left_by_another_app(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = {"XDG_DATA_HOME": str(home / "data")}
    theme = stale_icon_cache(home / "data")
    tools = {"gtk4-update-icon-cache": "/usr/bin/gtk4-update-icon-cache"}
    monkeypatch.setattr(desktop.shutil, "which", tools.get)
    run = FakeRun()

    desktop.install_shortcuts(
        launcher_in(home), version="1", home=home, env=env, os_name="linux", run=run
    )

    assert run.calls == [
        [
            "/usr/bin/gtk4-update-icon-cache",
            "--force",
            "--quiet",
            "--ignore-theme-index",
            str(theme),
        ]
    ]
    # Without the tool too, the folder is newer than the cache: GTK no longer trusts it.
    assert theme.stat().st_mtime > (theme / desktop.ICON_CACHE).stat().st_mtime


def test_linux_without_the_gtk_tools_the_stale_cache_is_only_outdated(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = {"XDG_DATA_HOME": str(home / "data")}
    theme = stale_icon_cache(home / "data")
    monkeypatch.setattr(desktop.shutil, "which", lambda _name: None)
    run = FakeRun()

    desktop.install_shortcuts(
        launcher_in(home), version="1", home=home, env=env, os_name="linux", run=run
    )
    assert run.calls == []
    assert theme.stat().st_mtime > (theme / desktop.ICON_CACHE).stat().st_mtime

    week_ago = time.time() - 7 * 24 * 3600
    os.utime(theme, (week_ago, week_ago))
    desktop.remove_shortcuts(home=home, env=env, os_name="linux", run=run)
    assert theme.stat().st_mtime > week_ago + 3600  # removing refreshes it as well


def test_linux_without_an_icon_cache_nothing_is_run(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(desktop.shutil, "which", lambda name: f"/usr/bin/{name}")
    run = FakeRun()

    desktop.install_shortcuts(
        launcher_in(home), version="1", home=home, env={}, os_name="linux", run=run
    )

    assert not any("update-icon-cache" in call[0] for call in run.calls)


def test_a_relative_xdg_data_home_is_ignored(home: Path) -> None:
    paths = desktop.linux_paths(home, {"XDG_DATA_HOME": "relative/dir"})

    assert paths.entry == home / ".local" / "share" / "applications" / "openbooktranslation.desktop"


# ---------------------------------------------------------------- macOS


def test_info_plist() -> None:
    plist = plistlib.loads(desktop.info_plist("1.2.3"))

    assert plist["CFBundleExecutable"] == "launcher"
    assert plist["CFBundleIconFile"] == "icon.icns"
    assert plist["CFBundleIdentifier"] == desktop.BUNDLE_ID
    assert plist["CFBundleShortVersionString"] == "1.2.3"
    assert plist["CFBundlePackageType"] == "APPL"
    assert plist["LSUIElement"] is True


def test_macos_launcher_script_quotes_the_path(home: Path) -> None:
    launcher = launcher_in(home)

    script = desktop.macos_launcher_script(launcher)

    assert script.startswith("#!/bin/sh\n")
    command = script.splitlines()[-1]
    words = shlex.split(command)
    assert words == ["nohup", str(launcher.path), "launch", ">/dev/null", "2>&1", "&"]


def test_macos_install_builds_the_app_bundle(home: Path) -> None:
    target = home / "probe-target"
    target.touch()
    try:
        (home / "probe-link").symlink_to(target)
    except OSError:  # pragma: no cover - Windows without Developer Mode or admin rights
        pytest.skip("this account cannot create symbolic links")
    (home / "probe-link").unlink()
    target.unlink()
    (home / "Desktop").mkdir()
    launcher = launcher_in(home)

    written = desktop.install_shortcuts(launcher, version="2.0", home=home, env={}, os_name="macos")

    bundle = home / "Applications" / "OpenBookTranslation.app"
    contents = bundle / "Contents"
    assert plistlib.loads((contents / "Info.plist").read_bytes())["CFBundleVersion"] == "2.0"
    script = contents / "MacOS" / "launcher"
    assert script.read_text(encoding="utf-8") == desktop.macos_launcher_script(launcher)
    assert_executable(script)
    assert (contents / "Resources" / "icon.icns").read_bytes()[:4] == b"icns"
    link = home / "Desktop" / "OpenBookTranslation.app"
    assert link.is_symlink()
    assert link.resolve() == bundle.resolve()
    assert written == [str(bundle), str(link)]

    again = desktop.install_shortcuts(
        launcher, version="2.1", home=home, env={}, os_name="macos", desktop=False
    )
    assert again == [str(bundle)]
    assert not link.is_symlink()
    assert "2.1" in (contents / "Info.plist").read_text(encoding="utf-8")

    removed = desktop.remove_shortcuts(home=home, env={}, os_name="macos")
    assert removed == [str(bundle)]
    assert not bundle.exists()
    assert desktop.remove_shortcuts(home=home, env={}, os_name="macos") == []


# ---------------------------------------------------------------- Windows


def test_powershell_quoting() -> None:
    assert desktop.ps_quote("C:\\Users\\Ana") == "'C:\\Users\\Ana'"
    assert desktop.ps_quote("O'Brien") == "'O''Brien'"
    assert desktop.ps_quote("O\u2019Brien") == "'O\u2019\u2019Brien'"


def test_windows_shortcut_script_for_a_gui_launcher() -> None:
    launcher = Launcher(Path("C:/Users/José O'Brien/.local/bin/obt-app.exe"), (), gui=True)
    icon = Path("C:/tools/openbooktranslation/assets/icons/openbooktranslation.ico")

    script = desktop.windows_shortcut_script(launcher, icon, desktop=True)

    assert "New-Object -ComObject WScript.Shell" in script
    assert "[Environment]::GetFolderPath('Programs')" in script
    assert "$folders += $desk" in script
    assert f"$link.TargetPath = {desktop.ps_quote(str(launcher.path))}" in script
    assert "O''Brien" in script
    assert "$link.Arguments = ''" in script
    assert f"$link.IconLocation = {desktop.ps_quote(f'{icon},0')}" in script
    assert "WindowStyle" not in script  # a GUI script opens no console


def test_windows_shortcut_script_for_a_console_launcher_without_desktop() -> None:
    launcher = Launcher(Path("C:/Users/Ana/obt.exe"))

    script = desktop.windows_shortcut_script(launcher, Path("C:/i.ico"), desktop=False)

    assert "$link.Arguments = 'launch'" in script
    assert "$link.WindowStyle = 7" in script  # minimized console
    assert "$folders += $desk" not in script
    assert "Remove-Item -LiteralPath (Join-Path $desk 'OpenBookTranslation.lnk')" in script


def test_windows_install_runs_powershell_with_an_encoded_command(home: Path) -> None:
    launcher = Launcher(home / "bin" / "obt.exe")
    run = FakeRun(
        stdout="C:\\Start\\OpenBookTranslation.lnk\r\nC:\\Desk\\OpenBookTranslation.lnk\r\n"
    )

    written = desktop.install_shortcuts(
        launcher, version="1", home=home, env={}, os_name="windows", run=run
    )

    assert written == ["C:\\Start\\OpenBookTranslation.lnk", "C:\\Desk\\OpenBookTranslation.lnk"]
    (command,) = run.calls
    script = decode_powershell(command)
    assert script == desktop.windows_shortcut_script(
        launcher, desktop.ICONS_DIR / "openbooktranslation.ico", desktop=True
    )
    assert ODD_USER.replace("'", "''") in script  # non-ASCII survives the encoding


def test_windows_remove(home: Path) -> None:
    run = FakeRun(stdout="C:\\Start\\OpenBookTranslation.lnk\n")

    removed = desktop.remove_shortcuts(home=home, env={}, os_name="windows", run=run)

    assert removed == ["C:\\Start\\OpenBookTranslation.lnk"]
    script = decode_powershell(run.calls[0])
    assert "Remove-Item -LiteralPath $path" in script


def test_windows_powershell_failures_are_reported(home: Path) -> None:
    with pytest.raises(desktop.ShortcutError, match=r"exit code 1\): access denied"):
        desktop.install_shortcuts(
            Launcher(home / "obt.exe"),
            version="1",
            home=home,
            env={},
            os_name="windows",
            run=FakeRun(returncode=1, stderr="access denied\n"),
        )

    def missing(_command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("powershell.exe")

    with pytest.raises(desktop.ShortcutError, match="cannot run PowerShell"):
        desktop.remove_shortcuts(home=home, env={}, os_name="windows", run=missing)


# ---------------------------------------------------------------- the launcher


def test_find_launcher_prefers_the_gui_script_on_windows(tmp_path: Path) -> None:
    (tmp_path / "obt.exe").write_bytes(b"")
    assert desktop.find_launcher("windows", scripts_dir=tmp_path).command() == [
        str(tmp_path / "obt.exe"),
        "launch",
    ]
    (tmp_path / "obt-app.exe").write_bytes(b"")
    found = desktop.find_launcher("windows", scripts_dir=tmp_path)
    assert (found.path, found.args, found.gui) == (tmp_path / "obt-app.exe", (), True)


def test_find_launcher_next_to_python_then_on_path(tmp_path: Path) -> None:
    (tmp_path / "obt").write_text("#!/bin/sh\n", encoding="utf-8")
    assert desktop.find_launcher("linux", scripts_dir=tmp_path).path == tmp_path / "obt"

    empty = tmp_path / "empty"
    empty.mkdir()
    on_path = str(tmp_path / "elsewhere" / "obt")  # absolute on this OS
    found = desktop.find_launcher("macos", scripts_dir=empty, which=lambda _name: on_path)
    assert found.path == Path(on_path)

    with pytest.raises(desktop.LauncherNotFound, match="cannot find the obt program"):
        desktop.find_launcher("linux", scripts_dir=empty, which=lambda _name: None)


def test_find_launcher_defaults_to_this_environment() -> None:
    # The test run's own virtual environment has an `obt` console script.
    launcher = desktop.find_launcher()
    assert launcher.path.is_absolute()
    assert launcher.path.name.startswith("obt")


def test_the_current_os_is_known() -> None:
    assert desktop.current_os() in ("linux", "macos", "windows")
