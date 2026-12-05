from __future__ import annotations

import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from openbooktranslation import cli
from openbooktranslation.cli import app
from openbooktranslation.engines import locate
from openbooktranslation.engines.base import EngineHealth, HealthStatus
from openbooktranslation.engines.fake import FakeEngine

runner = CliRunner()

COMMANDS = ("version", "doctor", "translate", "projects", "export", "serve", "engines")

HEALTH = {
    "claude-subscription": EngineHealth(
        status=HealthStatus.AUTH_REQUIRED, message="not logged in", hint="run `claude`, then /login"
    ),
    "anthropic-api": EngineHealth(status=HealthStatus.ERROR, message="no credentials"),
    "fake": EngineHealth.ok(),
}


@pytest.fixture(autouse=True)
def fake_engines(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """``doctor`` must never probe a real engine in tests: every engine is a FakeEngine."""
    created: list[str] = []

    def create(engine_id: str, **_options: object) -> FakeEngine:
        created.append(engine_id)
        if engine_id == "broken":
            raise RuntimeError("cannot build")
        return FakeEngine(health=HEALTH.get(engine_id, EngineHealth.ok()))

    monkeypatch.setattr(cli, "create_engine", create)
    return created


def _which_nothing(_name: str) -> str | None:
    return None


def _executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)
    return path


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


def test_doctor_reports_where_each_tool_was_found(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E15-1: the resolved path and its source (settings, PATH, standard location)."""
    home = tmp_path / "home"
    monkeypatch.setattr(locate, "default_home", lambda: home)
    # the Claude installer's file on this OS (Windows runs it by its extension)
    claude = "claude.exe" if sys.platform == "win32" else "claude"
    standard = _executable(home / ".local" / "bin" / claude)
    configured = _executable(tmp_path / "custom" / "gemini")
    (data_dir / "settings.yaml").write_text(
        f"engines:\n  gemini-cli: {{cli_path: {configured}}}\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        cli.shutil, "which", lambda name: "/on/path/codex" if name == "codex" else None
    )

    result = runner.invoke(app, ["--data-dir", str(data_dir), "doctor"])

    assert result.exit_code == 0, result.output
    out = result.stdout
    assert f"claude CLI: found at {standard} (standard location)" in out
    assert "codex CLI: found at /on/path/codex (PATH)" in out
    assert f"gemini CLI: found at {configured} (settings)" in out
    assert "configured path" not in out


def test_doctor_reports_a_wrong_configured_path(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "nowhere" / "codex"
    (data_dir / "settings.yaml").write_text(
        f"engines:\n  codex-cli: {{cli_path: {missing}}}\n", encoding="utf-8"
    )
    monkeypatch.setattr(cli.shutil, "which", _which_nothing)

    result = runner.invoke(app, ["--data-dir", str(data_dir), "doctor", "--engine", "codex-cli"])

    assert result.exit_code == 0, result.output
    assert "codex CLI: not found on PATH or in the standard install folders" in result.stdout
    assert f"the configured path {missing} is not an executable file or folder" in result.stdout
    assert "claude CLI" not in result.stdout  # only the checked engine's tool


def test_doctor_checks_engines_with_their_cli_path(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (data_dir / "settings.yaml").write_text(
        "engines:\n  codex-cli: {cli_path: /opt/codex}\n", encoding="utf-8"
    )
    monkeypatch.setattr(cli.shutil, "which", _which_nothing)
    seen: dict[str, dict[str, object]] = {}

    def create(engine_id: str, **options: object) -> FakeEngine:
        seen[engine_id] = options
        return FakeEngine(health=EngineHealth.ok())

    monkeypatch.setattr(cli, "create_engine", create)

    result = runner.invoke(app, ["--data-dir", str(data_dir), "doctor"])

    assert result.exit_code == 0, result.output
    assert seen["codex-cli"] == {"cli_path": "/opt/codex"}
    assert seen["gemini-cli"] == {}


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


def test_doctor_shows_the_health_of_every_engine(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, fake_engines: list[str]
) -> None:
    monkeypatch.setattr(cli.shutil, "which", _which_nothing)

    result = runner.invoke(app, ["--data-dir", str(data_dir), "doctor"])

    assert result.exit_code == 0
    out = result.stdout
    assert "Engines:" in out
    assert "claude-subscription (Claude (your subscription)): auth_required: not logged in" in out
    assert "hint: run `claude`, then /login" in out
    assert "anthropic-api (Anthropic API): error: no credentials" in out
    assert "hint: Save your Anthropic API key in the settings" in out  # the registry's hint
    assert "credentials: " in out
    assert "fake (Fake (testing)): ok" in out
    assert fake_engines == [
        "claude-subscription",
        "anthropic-api",
        "codex-cli",
        "gemini-cli",
        "ollama",
        "fake",
    ]
    assert not (data_dir / "logs").exists()


def test_doctor_checks_one_engine(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, fake_engines: list[str]
) -> None:
    monkeypatch.setattr(cli.shutil, "which", _which_nothing)
    result = runner.invoke(app, ["--data-dir", str(data_dir), "doctor", "--engine", "fake"])
    assert result.exit_code == 0
    assert fake_engines == ["fake"]
    bad = runner.invoke(app, ["--data-dir", str(data_dir), "doctor", "--engine", "nope"])
    assert bad.exit_code == 2
    assert "unknown engine 'nope'" in bad.stderr


async def test_engine_check_errors_become_error_health(monkeypatch: pytest.MonkeyPatch) -> None:
    assert (await cli._check_engine("broken")).message == "RuntimeError: cannot build"

    class Slow(FakeEngine):
        async def health(self) -> EngineHealth:
            raise TimeoutError

    monkeypatch.setattr(cli, "create_engine", lambda engine_id: Slow())
    health = await cli._check_engine("fake")
    assert (health.status, health.message) == (HealthStatus.ERROR, "health check timed out")
