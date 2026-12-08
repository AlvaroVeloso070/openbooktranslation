"""The app's own window (ADR 0018): finding a Chromium-based browser on each system (faked), the
command line it runs, and falling back when it cannot start. No browser is ever started."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from openbooktranslation import appwindow
from openbooktranslation.appwindow import app_window_command, find_chromium, open_app_window

ODD = "José O'Brien Ünal"


def existing(*paths: Path) -> Callable[[Path], bool]:
    wanted = set(paths)
    return lambda path: path in wanted


def never_sandboxed(_path: Path) -> bool:
    return False


# ---------------------------------------------------------------- Linux


def test_linux_prefers_chrome_then_the_others() -> None:
    found = {"chromium": "/usr/bin/chromium", "google-chrome": "/usr/bin/google-chrome"}

    browser = find_chromium("linux", which=found.get, sandboxed=never_sandboxed)

    assert browser == Path("/usr/bin/google-chrome")


@pytest.mark.parametrize(
    "command", ["chromium-browser", "microsoft-edge-stable", "brave-browser", "brave"]
)
def test_linux_finds_any_chromium_based_browser(command: str) -> None:
    browser = find_chromium(
        "linux", which={command: f"/usr/bin/{command}"}.get, sandboxed=never_sandboxed
    )

    assert browser == Path(f"/usr/bin/{command}")


def test_linux_without_a_browser() -> None:
    assert find_chromium("linux", which=lambda _name: None, sandboxed=never_sandboxed) is None


def test_linux_skips_snaps_and_flatpaks() -> None:
    found = {"chromium-browser": "/usr/bin/chromium-browser", "brave": "/usr/bin/brave"}

    browser = find_chromium(
        "linux", which=found.get, sandboxed=lambda path: path.name == "chromium-browser"
    )

    assert browser == Path("/usr/bin/brave")


def test_a_snap_is_sandboxed() -> None:
    assert appwindow.is_sandboxed(Path("/snap/bin/chromium"))


@pytest.mark.parametrize(
    ("script", "sandboxed"),
    [
        (b'#!/bin/sh\nexec /snap/bin/chromium "$@"\n', True),
        (b'#!/bin/sh\nexec flatpak run com.brave.Browser "$@"\n', True),
        (b'#!/bin/sh\nexec /opt/google/chrome/chrome "$@"\n', False),
    ],
)
def test_wrapper_scripts_are_read(tmp_path: Path, script: bytes, sandboxed: bool) -> None:
    wrapper = tmp_path / "chromium-browser"
    wrapper.write_bytes(script)

    assert appwindow.is_sandboxed(wrapper) is sandboxed


def test_a_big_binary_is_not_read(tmp_path: Path) -> None:
    binary = tmp_path / "chrome"
    binary.write_bytes(b"/snap/" + b"\0" * (70 * 1024))

    assert not appwindow.is_sandboxed(binary)


def test_a_missing_file_is_not_sandboxed(tmp_path: Path) -> None:
    assert not appwindow.is_sandboxed(tmp_path / "gone")


# ---------------------------------------------------------------- macOS


def test_macos_looks_in_both_applications_folders(tmp_path: Path) -> None:
    home = tmp_path / ODD
    edge = home / "Applications" / "Microsoft Edge.app" / "Contents" / "MacOS" / "Microsoft Edge"

    assert find_chromium("macos", home=home, exists=existing(edge)) == edge


def test_macos_prefers_the_system_folder(tmp_path: Path) -> None:
    home = tmp_path / ODD
    chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    brave = home / "Applications" / "Brave Browser.app" / "Contents" / "MacOS" / "Brave Browser"

    assert find_chromium("macos", home=home, exists=existing(chrome, brave)) == chrome


def test_macos_without_a_browser(tmp_path: Path) -> None:
    assert find_chromium("macos", home=tmp_path, exists=existing()) is None


# ---------------------------------------------------------------- Windows


def test_windows_finds_edge() -> None:
    env = {"ProgramFiles": r"C:\Program Files", "ProgramFiles(x86)": r"C:\Program Files (x86)"}
    edge = Path(r"C:\Program Files (x86)", "Microsoft", "Edge", "Application", "msedge.exe")

    assert find_chromium("windows", env=env, exists=existing(edge)) == edge


def test_windows_prefers_chrome_in_the_user_folder_over_edge() -> None:
    env = {"LOCALAPPDATA": rf"C:\Users\{ODD}\AppData\Local", "ProgramFiles(x86)": r"C:\x86"}
    chrome = Path(env["LOCALAPPDATA"], "Google", "Chrome", "Application", "chrome.exe")
    edge = Path(r"C:\x86", "Microsoft", "Edge", "Application", "msedge.exe")

    assert find_chromium("windows", env=env, exists=existing(chrome, edge)) == chrome


def test_windows_skips_missing_folders() -> None:
    assert find_chromium("windows", env={}, exists=lambda _p: True) is None


def test_the_current_system_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(appwindow, "current_os", lambda: "linux")

    assert find_chromium(which=lambda _name: None) is None


# ---------------------------------------------------------------- the command


def test_the_command_opens_an_app_window_with_its_own_profile(tmp_path: Path) -> None:
    browser = tmp_path / "Program Files" / "chrome.exe"
    profile = tmp_path / ODD / "app-window"

    command = app_window_command(browser, "http://127.0.0.1:8123/", profile)

    assert command[0] == str(browser)
    assert "--app=http://127.0.0.1:8123/" in command
    assert f"--user-data-dir={profile}" in command
    assert "--class=openbooktranslation" in command
    assert "--no-first-run" in command
    assert "--no-default-browser-check" in command
    assert "--disable-features=Translate" in command
    assert "--window-size=1280,860" in command


def test_the_profile_lives_in_the_data_folder(tmp_path: Path) -> None:
    assert appwindow.profile_dir(tmp_path) == tmp_path / "app-window"


class FakeWindow:
    def wait(self) -> int:
        return 0


def test_open_app_window_runs_the_command(tmp_path: Path) -> None:
    ran: list[list[str]] = []
    window = FakeWindow()

    def run(command: Sequence[str]) -> FakeWindow:
        ran.append(list(command))
        return window

    profile = tmp_path / ODD / "app-window"
    opened = open_app_window(
        "http://127.0.0.1:1/", browser=Path("/usr/bin/chrome"), profile=profile, run=run
    )

    assert opened is window
    assert ran == [app_window_command(Path("/usr/bin/chrome"), "http://127.0.0.1:1/", profile)]
    assert profile.is_dir()


def test_open_app_window_when_the_browser_cannot_start(tmp_path: Path) -> None:
    def run(_command: Sequence[str]) -> FakeWindow:
        raise FileNotFoundError("gone")

    opened = open_app_window(
        "http://127.0.0.1:1/", browser=tmp_path / "chrome", profile=tmp_path / "p", run=run
    )

    assert opened is None


def test_spawn_starts_a_waitable_process() -> None:
    """The real spawner, with this Python standing in for the browser."""
    window = appwindow.spawn([sys.executable, "-c", "pass"])

    assert isinstance(window, subprocess.Popen)
    assert window.wait() == 0


# ---------------------------------------------------------------- the browser using the profile


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps no SingletonLock link")
def test_the_profile_owner_comes_from_the_singleton_lock(tmp_path: Path) -> None:
    profile = tmp_path / ODD
    profile.mkdir()
    (profile / "SingletonLock").symlink_to("my-host.local-31337")

    assert appwindow.profile_owner_pid(profile) == 31337


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps no SingletonLock link")
def test_an_odd_singleton_lock_names_nobody(tmp_path: Path) -> None:
    (tmp_path / "SingletonLock").symlink_to("not-a-pid")

    assert appwindow.profile_owner_pid(tmp_path) is None


def test_a_profile_without_a_browser_has_no_owner(tmp_path: Path) -> None:
    assert appwindow.profile_owner_pid(tmp_path) is None
