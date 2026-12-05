"""The CLI engines find their tool with ``engines/locate.py`` (ADR 0012): a tool that is only in
a standard install folder, or where the ``cli_path`` setting says, is not *not installed*."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from openbooktranslation.engines import locate
from openbooktranslation.engines.base import HealthStatus
from openbooktranslation.engines.claude_subscription import ClaudeSubscriptionEngine
from openbooktranslation.engines.codex_cli import CodexCliEngine
from openbooktranslation.engines.gemini_cli import GeminiCliEngine
from openbooktranslation.engines.locate import LocatedTool
from tests.engine_mocks import FakeQuery, assistant, result, success_messages, which_missing
from tests.helpers.cli_events import (
    CODEX_LOGGED_IN,
    CODEX_NOT_LOGGED_IN,
    GEMINI_AUTH_STDERR,
    gemini_success,
)
from tests.helpers.stub_cli import StubCli


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """This machine's home folder for the lookup: a fake one, with nothing installed."""
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setattr(locate, "default_home", lambda: path)
    return path


ON_WINDOWS = sys.platform == "win32"


def npm_global_bin(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where ``npm install -g`` puts its commands: ``%APPDATA%\\npm`` on Windows,
    ``~/.npm-global/bin`` (a user prefix) elsewhere."""
    if ON_WINDOWS:
        appdata = home / "AppData" / "Roaming"
        monkeypatch.setenv("APPDATA", str(appdata))
        return appdata / "npm"
    return home / ".npm-global" / "bin"


def node_folder(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where Node.js lives: ``%ProgramFiles%\\nodejs`` on Windows, Volta's folder elsewhere."""
    if ON_WINDOWS:
        program_files = home / "Program Files"
        monkeypatch.setenv("ProgramFiles", str(program_files))
        return program_files / "nodejs"
    return home / ".volta" / "bin"


def exe(name: str) -> str:
    """A native executable's file name on this OS (``claude.exe`` on Windows)."""
    return f"{name}.exe" if ON_WINDOWS else name


def install(stub: StubCli, folder: Path) -> Path:
    """Copy the stub wrapper into ``folder`` (as an installer would put the tool there)."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / stub.path.name
    shutil.copy2(stub.path, target)
    return target


def make_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)
    return path


# ---------------------------------------------------------------- claude-subscription


async def test_claude_in_a_standard_location_is_ok(home: Path) -> None:
    tool = make_executable(home / ".local" / "bin" / exe("claude"))
    fake = FakeQuery(success_messages("OK"))
    engine = ClaudeSubscriptionEngine(query_fn=fake, which=which_missing)

    health = await engine.health()

    assert engine.locate() == LocatedTool(str(tool), "standard")
    assert health.status is HealthStatus.OK
    assert fake.options.cli_path == str(tool)
    assert fake.options.env["PATH"].split(os.pathsep)[0] == str(tool.parent)


@pytest.mark.skipif(
    ON_WINDOWS, reason="~/.claude/local is the Claude CLI's legacy folder on Linux and macOS only"
)
async def test_claude_in_a_standard_location_needs_sign_in(home: Path) -> None:
    make_executable(home / ".claude" / "local" / "claude")  # the legacy binary folder
    fake = FakeQuery(
        [
            assistant("Please run /login", error="authentication_failed"),
            result("Please run /login", is_error=True),
        ]
    )

    health = await ClaudeSubscriptionEngine(query_fn=fake, which=which_missing).health()

    assert health.status is HealthStatus.AUTH_REQUIRED


async def test_claude_at_the_configured_path(tmp_path: Path) -> None:
    tool = make_executable(tmp_path / "custom" / "claude")
    fake = FakeQuery(success_messages("OK"))
    engine = ClaudeSubscriptionEngine(query_fn=fake, which=which_missing, cli_path=str(tool))

    assert (await engine.health()).status is HealthStatus.OK
    assert engine.locate() == LocatedTool(str(tool), "settings")
    assert fake.options.cli_path == str(tool)


# ---------------------------------------------------------------- codex-cli


async def test_codex_in_a_standard_location_is_ok(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = StubCli("codex", root=tmp_path)
    stub.record_env = ["PATH"]
    stub.set({"login": {"stdout": [CODEX_LOGGED_IN]}})
    tool = install(stub, npm_global_bin(home, monkeypatch))
    engine = CodexCliEngine(which=lambda _: None)

    health = await engine.health()

    assert engine.locate() == LocatedTool(str(tool), "standard")
    assert health.status is HealthStatus.OK
    [call] = stub.calls()
    assert call["env"]["PATH"].split(os.pathsep)[0] == str(tool.parent)


async def test_codex_in_a_standard_location_needs_sign_in(home: Path, tmp_path: Path) -> None:
    stub = StubCli("codex", root=tmp_path)
    stub.set({"login": {"stdout": [CODEX_NOT_LOGGED_IN], "exit": 1}})
    install(stub, home / ".local" / "bin")

    health = await CodexCliEngine(which=lambda _: None).health()

    assert health.status is HealthStatus.AUTH_REQUIRED


async def test_codex_at_the_configured_folder(tmp_path: Path) -> None:
    stub = StubCli("codex", root=tmp_path)
    stub.set({"login": {"stdout": [CODEX_LOGGED_IN]}})
    engine = CodexCliEngine(which=lambda _: None, cli_path=str(stub.bin_dir))

    assert (await engine.health()).status is HealthStatus.OK
    assert engine.locate() == LocatedTool(str(stub.path), "settings")


# ---------------------------------------------------------------- gemini-cli


async def test_gemini_in_a_standard_location_is_ok(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = StubCli("gemini", root=tmp_path)
    stub.record_env = ["PATH"]
    stub.set(stdout=gemini_success("OK"))
    node = make_executable(node_folder(home, monkeypatch) / exe("node"))
    if ON_WINDOWS:
        tool = install(stub, npm_global_bin(home, monkeypatch))
    else:
        tool = install(stub, home / ".nvm" / "versions" / "node" / "v22.1.0" / "bin")
    # our environment (Windows needs SYSTEMROOT & co. to start a process) with a known PATH
    engine = GeminiCliEngine(which=lambda _: None, env={**os.environ, "PATH": "/usr/bin"})

    health = await engine.health()

    assert engine.locate() == LocatedTool(str(tool), "standard")
    assert health.status is HealthStatus.OK
    [call] = stub.calls()
    # an npm-installed CLI needs `node` on PATH: both folders go first
    assert call["env"]["PATH"] == os.pathsep.join([str(tool.parent), str(node.parent), "/usr/bin"])


async def test_gemini_in_a_standard_location_needs_sign_in(home: Path, tmp_path: Path) -> None:
    stub = StubCli("gemini", root=tmp_path)
    stub.set(stderr=GEMINI_AUTH_STDERR, exit=41)
    install(stub, home / ".local" / "bin")

    health = await GeminiCliEngine(which=lambda _: None).health()

    assert health.status is HealthStatus.AUTH_REQUIRED


async def test_gemini_at_the_configured_path(tmp_path: Path) -> None:
    stub = StubCli("gemini", root=tmp_path)
    stub.set(stdout=gemini_success("OK"))
    engine = GeminiCliEngine(which=lambda _: None, cli_path=str(stub.path))

    assert (await engine.health()).status is HealthStatus.OK
    assert engine.locate() == LocatedTool(str(stub.path), "settings")
