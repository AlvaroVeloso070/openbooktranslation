"""``obt shortcuts``, ``obt record-install`` and ``obt uninstall`` (E14-2, E14-3), with a
temporary home folder: the real app menu and desktop are never touched."""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from openbooktranslation import desktop, instance, update_helper, updates
from openbooktranslation.cli import app
from openbooktranslation.instance import InstanceInfo

runner = CliRunner()


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every command here sees a temporary home (``Path.home()`` reads ``HOME``)."""
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setenv("HOME", str(path))
    monkeypatch.setenv("USERPROFILE", str(path))
    for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(desktop, "current_os", lambda: "linux")
    assert Path.home() == path
    return path


def entry(home: Path) -> Path:
    return home / ".local" / "share" / "applications" / "openbooktranslation.desktop"


def invoke(data_dir: Path, *args: str, stdin: str | None = None) -> Any:
    return runner.invoke(app, ["--data-dir", str(data_dir), *args], input=stdin)


# ---------------------------------------------------------------- shortcuts


def test_shortcuts_install_and_remove(home: Path, data_dir: Path) -> None:
    result = invoke(data_dir, "shortcuts", "install", "--no-desktop")

    assert result.exit_code == 0, result.output
    assert entry(home).is_file()
    launcher = desktop.find_launcher()
    assert f"Exec={desktop.exec_quote(str(launcher.path))} launch" in entry(home).read_text(
        encoding="utf-8"
    )
    assert str(entry(home)) in result.stdout

    assert invoke(data_dir, "shortcuts", "install").exit_code == 0  # idempotent

    removed = invoke(data_dir, "shortcuts", "remove")
    assert removed.exit_code == 0
    assert f"Removed {entry(home)}" in removed.stdout
    assert not entry(home).exists()
    assert "No shortcuts to remove." in invoke(data_dir, "shortcuts", "remove").stdout


def test_shortcuts_install_without_a_launcher(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(*_args: object, **_kwargs: object) -> desktop.Launcher:
        raise desktop.LauncherNotFound("cannot find the obt program")

    monkeypatch.setattr(desktop, "find_launcher", missing)

    result = invoke(data_dir, "shortcuts", "install")

    assert result.exit_code == 1
    assert "cannot find the obt program" in result.stderr


def test_shortcuts_remove_errors(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(**_kwargs: object) -> list[str]:
        raise desktop.ShortcutError("PowerShell failed")

    monkeypatch.setattr(desktop, "remove_shortcuts", broken)

    result = invoke(data_dir, "shortcuts", "remove")

    assert result.exit_code == 1
    assert "PowerShell failed" in result.stderr


# ---------------------------------------------------------------- record-install


def test_record_install_writes_install_json(data_dir: Path, tmp_path: Path) -> None:
    uv = tmp_path / "uv"

    result = invoke(data_dir, "record-install", "--uv-path", str(uv), "--tool-dir", str(tmp_path))

    assert result.exit_code == 0, result.output
    data = json.loads((data_dir / "install.json").read_text(encoding="utf-8"))
    assert data["method"] == "uv-tool"
    assert data["uv_path"] == str(uv)
    assert data["tool_dir"] == str(tmp_path)
    assert datetime.fromisoformat(data["installed_at"]).tzinfo is not None


def test_record_install_is_hidden() -> None:
    assert "record-install" not in runner.invoke(app, ["--help"]).stdout


# ---------------------------------------------------------------- uninstall


@pytest.fixture
def installed(home: Path, data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An installer-based install: shortcuts, install.json, a uv; the helper is recorded."""
    uv = tmp_path / "bin" / "uv"
    uv.parent.mkdir()
    uv.write_text("", encoding="utf-8")
    info = updates.InstallInfo(method="uv-tool", uv_path=str(uv), installed_at=datetime.now(UTC))
    updates.write_install_info(data_dir, info)
    assert invoke(data_dir, "shortcuts", "install").exit_code == 0
    (data_dir / "projects" / "my-book").mkdir(parents=True)
    monkeypatch.setattr(updates, "detect_install_method", lambda _data_dir: "uv-tool")
    return uv


@pytest.fixture
def helpers(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    started: list[dict[str, Any]] = []
    monkeypatch.setattr(updates, "start_uninstall", lambda **kwargs: started.append(kwargs))
    return started


def test_uninstall_keeps_the_books(
    home: Path, data_dir: Path, installed: Path, helpers: list[dict[str, Any]]
) -> None:
    result = invoke(data_dir, "uninstall", "--yes")

    assert result.exit_code == 0, result.output
    assert not entry(home).exists()
    assert not (data_dir / "install.json").exists()
    assert (data_dir / "projects" / "my-book").is_dir()
    assert f"Your books stay in {data_dir}" in result.stdout
    (call,) = helpers
    assert call["uv_path"] == str(installed)
    assert call["wait_pids"] == [os.getpid()]
    assert call["log"] == data_dir / "logs" / "update.log"
    assert "Removing the program" in result.stdout


def test_uninstall_asks_first(data_dir: Path, installed: Path, helpers: list[Any]) -> None:
    result = invoke(data_dir, "uninstall", stdin="n\n")

    assert result.exit_code == 1  # aborted
    assert (data_dir / "install.json").exists()
    assert helpers == []


def test_purge_lists_what_it_deletes_and_asks(
    data_dir: Path, installed: Path, helpers: list[dict[str, Any]]
) -> None:
    declined = invoke(data_dir, "uninstall", "--purge", stdin="n\n")
    assert declined.exit_code == 1
    assert str(data_dir / "projects") in declined.stdout
    assert (data_dir / "projects" / "my-book").is_dir()

    result = invoke(data_dir, "uninstall", "--purge", stdin="y\n")

    assert result.exit_code == 0, result.output
    assert not data_dir.exists()
    assert f"Deleted {data_dir}" in result.stdout
    assert helpers[0]["log"] is None  # nothing is written into the deleted folder


def test_purge_of_an_empty_data_folder(tmp_path: Path) -> None:
    missing = tmp_path / "never-created"

    result = invoke(missing, "uninstall", "--purge", "--yes")

    assert result.exit_code == 0, result.output
    assert "(empty)" in result.stdout


def test_other_installs_get_the_command(data_dir: Path, helpers: list[Any]) -> None:
    result = invoke(data_dir, "uninstall", "--yes")

    assert result.exit_code == 0, result.output
    assert "Remove the program itself with:" in result.stdout
    assert helpers == []


@pytest.mark.parametrize(
    ("method", "text"),
    [
        ("uvx", "uvx keeps no installation"),
        ("editable", "delete the checkout folder"),
        ("other", "uv tool uninstall openbooktranslation"),
    ],
)
def test_uninstall_commands_by_method(
    data_dir: Path, method: str, text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updates, "detect_install_method", lambda _data_dir: method)

    assert text in invoke(data_dir, "uninstall", "--yes").stdout


def test_uninstall_stops_the_running_app_first(
    data_dir: Path, installed: Path, helpers: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    running = InstanceInfo(pid=4242, port=8123, version="1", started_at=datetime.now(UTC))
    asked: list[str] = []
    waited: list[list[int]] = []
    monkeypatch.setattr(instance, "find_running", lambda _path: running)
    monkeypatch.setattr(instance, "request_quit", lambda url: asked.append(url) or False)

    def wait(pids: list[int], timeout: float) -> bool:
        waited.append(pids)
        return True

    monkeypatch.setattr(update_helper, "wait_for_exit", wait)

    result = invoke(data_dir, "uninstall", "--yes")

    assert result.exit_code == 0, result.output
    assert asked == ["http://127.0.0.1:8123/"]
    assert waited == [[4242]]
    assert "Stopping the running app (pid 4242)" in result.stdout
    assert "did not agree to stop" in result.stderr

    monkeypatch.setattr(update_helper, "wait_for_exit", lambda _pids, timeout: False)
    stuck = invoke(data_dir, "uninstall", "--yes")
    assert stuck.exit_code == 1
    assert "did not stop" in stuck.stderr


def test_uninstall_goes_on_when_shortcuts_cannot_be_removed(
    data_dir: Path, installed: Path, helpers: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(**_kwargs: object) -> list[str]:
        raise desktop.ShortcutError("PowerShell failed")

    monkeypatch.setattr(desktop, "remove_shortcuts", broken)

    result = invoke(data_dir, "uninstall", "--yes")

    assert result.exit_code == 0
    assert "Could not remove the shortcuts: PowerShell failed" in result.stderr
    assert len(helpers) == 1


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_request_quit_without_a_server() -> None:
    from openbooktranslation.server.serve import bind_socket

    sock = bind_socket("127.0.0.1", 0)
    try:
        assert instance.request_quit(f"http://127.0.0.1:{sock.getsockname()[1]}/", 1.0) is False
    finally:
        sock.close()


def test_help_lists_the_new_commands() -> None:
    text = runner.invoke(app, ["--help"]).stdout
    for command in ("launch", "shortcuts", "uninstall"):
        assert command in text
    assert sys.executable  # the commands run with this interpreter's environment
