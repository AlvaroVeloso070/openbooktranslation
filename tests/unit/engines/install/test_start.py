"""Starting Ollama when it is installed but not running: what runs on each OS, detached.
Nothing is started for real (the suite's conftest refuses it)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from openbooktranslation.engines.install import start as start_module
from openbooktranslation.engines.install.start import (
    MACOS_APP,
    SYSTEMD_COMMAND,
    StartPlan,
    display,
    start_detached,
    start_plan,
)

WINDOWS_OLLAMA = r"C:\Users\me\AppData\Local\Programs\Ollama\ollama.exe"


def only(*paths: str):
    return lambda path: path in paths


def test_windows_opens_the_ollama_app_next_to_the_command() -> None:
    app = r"C:\Users\me\AppData\Local\Programs\Ollama\ollama app.exe"

    plan = start_plan(WINDOWS_OLLAMA, "win32", exists=only(app))

    assert plan == StartPlan(argv=(app,))
    assert display(plan, "win32") == f'"{app}"'


def test_windows_without_the_app_runs_ollama_serve() -> None:
    plan = start_plan(WINDOWS_OLLAMA, "win32", exists=only())

    assert plan.argv == (WINDOWS_OLLAMA, "serve")


def test_macos_opens_the_bundle_the_command_lives_in() -> None:
    path = "/Applications/Ollama.app/Contents/Resources/ollama"

    assert start_plan(path, "darwin", exists=only()).argv == (
        "open",
        "-a",
        "/Applications/Ollama.app",
    )


def test_macos_opens_the_app_in_applications_for_a_linked_command() -> None:
    plan = start_plan("/usr/local/bin/ollama", "darwin", exists=only(MACOS_APP))

    assert plan.argv == ("open", "-a", MACOS_APP)


def test_macos_without_the_app_runs_ollama_serve() -> None:
    plan = start_plan("/opt/homebrew/bin/ollama", "darwin", exists=only())

    assert plan.argv == ("/opt/homebrew/bin/ollama", "serve")


def test_linux_with_the_systemd_service_asks_the_user() -> None:
    plan = start_plan(
        "/usr/local/bin/ollama", "linux", exists=only("/etc/systemd/system/ollama.service")
    )

    assert plan == StartPlan(manual=SYSTEMD_COMMAND)
    assert display(plan, "linux") == "sudo systemctl start ollama"


def test_linux_without_a_service_runs_ollama_serve() -> None:
    plan = start_plan("/home/me/bin/ollama", "linux", exists=only())

    assert plan.argv == ("/home/me/bin/ollama", "serve")
    assert display(plan, "linux") == "/home/me/bin/ollama serve"


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
def test_start_detached_never_waits_nor_shares_streams(platform: str) -> None:
    calls: list[tuple[list[str], dict[str, Any]]] = []

    start_detached(
        ("ollama", "serve"),
        platform,
        env={"A": "1"},
        spawn=lambda args, **kw: calls.append((args, kw)),
    )

    (args, options), *_ = calls
    assert args == ["ollama", "serve"]
    assert options["stdin"] == options["stdout"] == options["stderr"] == subprocess.DEVNULL
    assert options["cwd"] == str(Path.home())
    assert options["env"] == {"A": "1"}
    if platform == "win32":
        assert options["creationflags"] == (
            start_module.DETACHED_PROCESS | start_module.CREATE_NEW_PROCESS_GROUP
        )
        assert "start_new_session" not in options
    else:
        assert options["start_new_session"] is True


def test_start_detached_passes_start_errors_on() -> None:
    def refused(_args: list[str], **_kw: object) -> None:
        raise PermissionError(13, "Access denied")

    with pytest.raises(OSError, match="Access denied"):
        start_detached(("ollama app.exe",), "win32", spawn=refused)


def test_the_suite_refuses_to_start_anything() -> None:
    with pytest.raises(AssertionError, match="start a real program"):
        start_detached(("ollama", "serve"), "linux")
