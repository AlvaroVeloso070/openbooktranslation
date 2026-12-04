from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from openbooktranslation import cli
from openbooktranslation.cli import NOT_IMPLEMENTED_MESSAGE, app

runner = CliRunner()

COMMANDS = ("version", "doctor", "translate", "projects", "serve")
STUBS = ("translate", "projects", "serve")


def _which_nothing(_name: str) -> str | None:
    return None


def test_help_lists_every_command() -> None:
    result = runner.invoke(app, ["--help"], terminal_width=200)

    assert result.exit_code == 0
    for command in COMMANDS:
        assert command in result.stdout
    assert "--data-dir" in result.stdout


def test_no_arguments_shows_help() -> None:
    result = runner.invoke(app, [], terminal_width=200)

    for command in COMMANDS:
        assert command in result.output


@pytest.mark.parametrize("command", STUBS)
def test_stub_exits_with_code_2_and_message(command: str) -> None:
    result = runner.invoke(app, [command])

    assert result.exit_code == 2
    assert NOT_IMPLEMENTED_MESSAGE == "not implemented yet (see docs/epics)"
    assert NOT_IMPLEMENTED_MESSAGE in result.stderr


@pytest.mark.parametrize("command", STUBS)
def test_stub_accepts_planned_arguments(command: str) -> None:
    result = runner.invoke(app, [command, "book.epub", "--to", "pt-BR"])

    assert result.exit_code == 2
    assert NOT_IMPLEMENTED_MESSAGE in result.stderr


def test_doctor_reports_claude_found(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_which(name: str) -> str | None:
        return "/opt/bin/claude" if name == "claude" else None

    monkeypatch.setattr(cli.shutil, "which", fake_which)

    result = runner.invoke(app, ["--data-dir", str(data_dir), "doctor"])

    assert result.exit_code == 0
    assert "claude CLI: found at /opt/bin/claude" in result.stdout


def test_doctor_reports_claude_not_found(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.shutil, "which", _which_nothing)

    result = runner.invoke(app, ["--data-dir", str(data_dir), "doctor"])

    assert result.exit_code == 0
    assert "claude CLI: not found on PATH" in result.stdout


def test_doctor_reports_python_and_data_dir(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli.shutil, "which", _which_nothing)

    result = runner.invoke(app, ["--data-dir", str(data_dir), "doctor"])

    assert "Python: 3." in result.stdout
    assert f"Data dir: {data_dir} (exists)" in result.stdout


def test_doctor_uses_env_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.shutil, "which", _which_nothing)
    missing = tmp_path / "not-yet"
    monkeypatch.setenv("OBT_DATA_DIR", str(missing))

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0
    assert f"Data dir: {missing} (will be created on first use)" in result.stdout
    assert not missing.exists()


def test_doctor_reports_invalid_settings(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text("port: nope\n", encoding="utf-8")

    result = runner.invoke(app, ["--data-dir", str(data_dir), "doctor"])

    assert result.exit_code == 1
    assert "Invalid settings file" in result.stderr
