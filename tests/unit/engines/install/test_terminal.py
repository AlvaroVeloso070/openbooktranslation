"""``open_terminal``: the launcher argv for each OS and terminal (subprocess mocked), the
"copy this command" fallback, and that the window's output is never captured (E15-4)."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from openbooktranslation.engines.install.signin import SIGN_IN, sign_in_argv
from openbooktranslation.engines.install.terminal import (
    HOLD_SCRIPT,
    LINUX_TERMINALS,
    applescript_string,
    open_terminal,
    terminal_argv,
)

DISPLAY = {"DISPLAY": ":0"}
CLAUDE = ["/home/me/.local/bin/claude"]


class Recorder:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.error = error

    def __call__(self, args: list[str], **kwargs: Any) -> None:
        self.calls.append((args, kwargs))
        if self.error is not None:
            raise self.error


def which_of(*names: str) -> Any:
    return lambda name: f"/usr/bin/{name}" if name in names else None


def test_windows_prefers_windows_terminal() -> None:
    spawn = Recorder()
    argv = [r"C:\Users\me\.local\bin\claude.exe"]

    result = open_terminal(argv, platform="win32", which=which_of("wt"), env={}, spawn=spawn)

    assert result.opened
    assert result.terminal == "wt"
    assert result.command == r"C:\Users\me\.local\bin\claude.exe"
    args, kwargs = spawn.calls[0]
    assert args == ["/usr/bin/wt", "new-tab", "cmd", "/k", *argv]
    assert "start_new_session" not in kwargs


def test_windows_falls_back_to_cmd_start() -> None:
    spawn = Recorder()
    argv = ["powershell", "-NoProfile", "-Command", "irm https://ollama.com/install.ps1 | iex"]

    result = open_terminal(argv, platform="win32", which=which_of(), env={}, spawn=spawn)

    assert result.terminal == "cmd"
    assert spawn.calls[0][0] == ["cmd", "/c", "start", "", "cmd", "/k", *argv]
    assert result.command == (
        'powershell -NoProfile -Command "irm https://ollama.com/install.ps1 | iex"'
    )


def test_macos_tells_terminal_app_to_run_the_command() -> None:
    spawn = Recorder()
    argv = ["/opt/homebrew/bin/codex", "login"]

    result = open_terminal(argv, platform="darwin", which=which_of(), env={}, spawn=spawn)

    assert result.opened
    assert result.terminal == "Terminal.app"
    args, kwargs = spawn.calls[0]
    assert args == [
        "osascript",
        "-e",
        'tell application "Terminal" to do script "/opt/homebrew/bin/codex login"',
        "-e",
        'tell application "Terminal" to activate',
    ]
    assert kwargs["start_new_session"] is True


def test_applescript_strings_are_escaped() -> None:
    assert applescript_string('say "hi" \\ bye') == '"say \\"hi\\" \\\\ bye"'
    argv = ["bash", "-c", 'echo "quoted" | sh']
    launch = terminal_argv(argv, platform="darwin", which=which_of())
    assert launch is not None
    assert launch[0][2] == (
        'tell application "Terminal" to do script "bash -c \'echo \\"quoted\\" | sh\'"'
    )


@pytest.mark.parametrize(("name", "flags"), LINUX_TERMINALS)
def test_each_linux_terminal_gets_its_own_run_flag(name: str, flags: tuple[str, ...]) -> None:
    spawn = Recorder()

    result = open_terminal(CLAUDE, platform="linux", which=which_of(name), env=DISPLAY, spawn=spawn)

    assert result.opened
    assert result.terminal == name
    args, kwargs = spawn.calls[0]
    assert args == [f"/usr/bin/{name}", *flags, "sh", "-c", HOLD_SCRIPT, "sh", *CLAUDE]
    assert kwargs["start_new_session"] is True
    assert kwargs["env"] == DISPLAY


def test_linux_picks_the_first_available_terminal_in_order() -> None:
    spawn = Recorder()

    result = open_terminal(
        CLAUDE,
        platform="linux",
        which=which_of("xterm", "konsole", "ptyxis"),
        env=DISPLAY,
        spawn=spawn,
    )

    assert result.terminal == "ptyxis"


def test_the_expected_linux_flags() -> None:
    flags = dict(LINUX_TERMINALS)
    assert list(flags) == [
        "x-terminal-emulator",
        "ptyxis",
        "gnome-terminal",
        "konsole",
        "xfce4-terminal",
        "kgx",
        "xterm",
    ]
    assert flags["gnome-terminal"] == ("--",)
    assert flags["konsole"] == ("-e",)
    assert flags["xfce4-terminal"] == ("-x",)
    assert flags["xterm"] == ("-e",)


def test_no_terminal_means_copy_this_command() -> None:
    spawn = Recorder()

    result = open_terminal(
        ["/usr/bin/codex", "login"], platform="linux", which=which_of(), env=DISPLAY, spawn=spawn
    )

    assert not result.opened
    assert result.terminal is None
    assert result.command == "/usr/bin/codex login"
    assert spawn.calls == []


def test_no_display_means_copy_this_command() -> None:
    spawn = Recorder()

    result = open_terminal(CLAUDE, platform="linux", which=which_of("xterm"), env={}, spawn=spawn)

    assert not result.opened
    assert spawn.calls == []


def test_wayland_counts_as_a_display() -> None:
    spawn = Recorder()
    env = {"WAYLAND_DISPLAY": "wayland-0"}

    assert open_terminal(
        CLAUDE, platform="linux", which=which_of("kgx"), env=env, spawn=spawn
    ).opened


def test_a_terminal_that_fails_to_start_means_copy_this_command() -> None:
    spawn = Recorder(FileNotFoundError("gone"))

    result = open_terminal(
        CLAUDE, platform="linux", which=which_of("xterm"), env=DISPLAY, spawn=spawn
    )

    assert not result.opened
    assert result.command == CLAUDE[0]


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_the_terminal_output_is_never_captured(platform: str) -> None:
    spawn = Recorder()

    open_terminal(CLAUDE, platform=platform, which=which_of("xterm"), env=DISPLAY, spawn=spawn)

    _args, kwargs = spawn.calls[0]
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["stdout"] is subprocess.DEVNULL
    assert kwargs["stderr"] is subprocess.DEVNULL
    assert subprocess.PIPE not in kwargs.values()


def test_the_defaults_come_from_this_system(monkeypatch: pytest.MonkeyPatch) -> None:
    from openbooktranslation.engines.install import terminal

    spawn = Recorder()
    monkeypatch.setattr(terminal.sys, "platform", "linux")
    monkeypatch.setattr(terminal.shutil, "which", which_of("xterm"))
    monkeypatch.setenv("DISPLAY", ":1")

    result = open_terminal(CLAUDE, spawn=spawn)

    assert result.terminal == "xterm"
    assert spawn.calls[0][1]["env"] is None


def test_sign_in_commands() -> None:
    assert sign_in_argv("claude-subscription", "/bin/claude") == ["/bin/claude"]
    assert sign_in_argv("codex-cli", "/bin/codex") == ["/bin/codex", "login"]
    assert sign_in_argv("gemini-cli", "/bin/gemini") == ["/bin/gemini"]
    assert sign_in_argv("ollama", "/bin/ollama") is None
    assert "/login" in SIGN_IN["claude-subscription"].instructions
