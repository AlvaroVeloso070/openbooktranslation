"""``obt engines install``, ``obt engines login`` and the install line of ``obt doctor``
(E15-3/E15-4). Installers and terminals are recorded, never run."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from typer.testing import CliRunner

from openbooktranslation import cli
from openbooktranslation.cli import app
from openbooktranslation.engines.base import EngineHealth, HealthStatus
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.install.terminal import TerminalResult
from tests.credential_guard import install_credential_guard

runner = CliRunner()
REAL_RUN_INSTALLER = cli.run_installer


@dataclass
class Recorder:
    calls: list[tuple[list[str], dict[str, str] | None]] = field(default_factory=list)
    stdins: list[str | None] = field(default_factory=list)
    code: int = 0
    opened: bool = True

    def installer(self, argv: list[str], env: dict[str, str], stdin: str | None = None) -> int:
        self.calls.append((argv, env))
        self.stdins.append(stdin)
        return self.code

    def terminal(self, argv: list[str], *, env: dict[str, str] | None = None) -> TerminalResult:
        self.calls.append((list(argv), env))
        return TerminalResult(
            opened=self.opened, command=" ".join(argv), terminal="xterm" if self.opened else None
        )


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    recorder = Recorder()
    monkeypatch.setattr(cli, "run_installer", recorder.installer)
    monkeypatch.setattr(cli, "open_terminal", recorder.terminal)
    monkeypatch.setattr(cli, "_setup_platform", lambda: "linux")
    install_credential_guard(monkeypatch)
    return recorder


def tools(monkeypatch: pytest.MonkeyPatch, **paths: str) -> None:
    monkeypatch.setattr(cli.shutil, "which", lambda name: paths.get(name))


def test_install_prints_the_command_and_asks_first(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools(monkeypatch, bash="/bin/bash", curl="/usr/bin/curl")

    result = runner.invoke(
        app, ["--data-dir", str(data_dir), "engines", "install", "claude-subscription"], input="n\n"
    )

    assert result.exit_code == 1
    assert "The Anthropic installer for `claude` will run:" in result.stdout
    assert "bash -c 'curl -fsSL https://claude.ai/install.sh | bash'" in result.stdout
    assert "Source: https://code.claude.com/docs/en/setup" in result.stdout
    assert "Nothing was run." in result.stdout
    assert recorder.calls == []


def test_install_runs_the_recipe_after_yes(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = {"installed": False}

    def which(name: str) -> str | None:
        if name == "claude":
            return "/home/me/.local/bin/claude" if state["installed"] else None
        return {"bash": "/bin/bash", "curl": "/usr/bin/curl"}.get(name)

    def installer(argv: list[str], env: dict[str, str], _stdin: str | None = None) -> int:
        recorder.calls.append((argv, env))
        state["installed"] = True
        return 0

    monkeypatch.setattr(cli.shutil, "which", which)
    monkeypatch.setattr(cli, "run_installer", installer)
    # A PATH without /bin, so the tool's folder must be put first (a runner's PATH may
    # already end with /bin, and then child_env rightly leaves it alone).
    monkeypatch.setenv("PATH", "/opt/elsewhere")

    result = runner.invoke(
        app, ["--data-dir", str(data_dir), "engines", "install", "claude-subscription"], input="y\n"
    )

    assert result.exit_code == 0, result.output
    argv, env = recorder.calls[0]
    assert argv == ["/bin/bash", "-c", "curl -fsSL https://claude.ai/install.sh | bash"]
    assert env is not None
    assert env["PATH"].startswith("/bin")
    assert "Installed: `claude` is at /home/me/.local/bin/claude." in result.stdout
    assert "obt engines login claude-subscription --open" in result.stdout


def test_install_passes_a_powershell_one_liner_on_stdin(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Microsoft Defender blocks `powershell -Command "irm … | iex"` on the command line.
    monkeypatch.setattr(cli, "_setup_platform", lambda: "win32")
    powershell = r"C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.EXE"
    tools(monkeypatch, powershell=powershell)
    # PowerShell 7's module folders would break Windows PowerShell's own modules.
    monkeypatch.setenv("PSModulePath", "C:/Program Files/PowerShell/7/Modules")

    result = runner.invoke(
        app, ["--data-dir", str(data_dir), "engines", "install", "ollama", "--yes"]
    )

    assert result.exit_code == 0, result.output
    assert 'powershell -NoProfile -Command "irm https://ollama.com/install.ps1 | iex"' in (
        result.stdout
    )
    argv, env = recorder.calls[0]
    assert argv == [powershell, "-NoProfile", "-Command", "-"]
    assert env is not None
    assert not any(key.upper() == "PSMODULEPATH" for key in env)
    assert recorder.stdins == ["irm https://ollama.com/install.ps1 | iex\n"]


def test_install_with_yes_does_not_ask(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools(monkeypatch, npm="/usr/local/bin/npm")

    result = runner.invoke(
        app, ["--data-dir", str(data_dir), "engines", "install", "gemini-cli", "--yes"]
    )

    assert result.exit_code == 0, result.output
    assert recorder.calls[0][0] == ["/usr/local/bin/npm", "install", "-g", "@google/gemini-cli"]
    assert "Run it now?" not in result.stdout
    assert "`gemini` was not found yet" in result.stdout


def test_install_reports_a_failing_installer(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder.code = 7
    tools(monkeypatch, npm="/usr/local/bin/npm")

    result = runner.invoke(
        app, ["--data-dir", str(data_dir), "engines", "install", "gemini-cli", "-y"]
    )

    assert result.exit_code == 7
    assert "the installer failed (exit code 7)" in result.output


def test_install_offers_the_prerequisite_first(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_setup_platform", lambda: "darwin")
    tools(monkeypatch, brew="/opt/homebrew/bin/brew")

    result = runner.invoke(
        app, ["--data-dir", str(data_dir), "engines", "install", "gemini-cli", "-y"]
    )

    assert result.exit_code == 0, result.output
    assert "Node.js is needed first" in result.stdout
    assert recorder.calls[0][0] == ["/opt/homebrew/bin/brew", "install", "node"]
    assert "Now run `obt engines install gemini-cli` again for `gemini`." in result.stdout


def test_install_manual_and_not_needed(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools(monkeypatch)

    manual = runner.invoke(app, ["--data-dir", str(data_dir), "engines", "install", "gemini-cli"])
    api = runner.invoke(app, ["--data-dir", str(data_dir), "engines", "install", "anthropic-api"])
    unknown = runner.invoke(app, ["--data-dir", str(data_dir), "engines", "install", "nope"])

    assert manual.exit_code == 1
    assert "Instructions: https://nodejs.org/en/download" in manual.stdout
    assert api.exit_code == 0
    assert "nothing to install" in api.stdout
    assert unknown.exit_code == 2
    assert recorder.calls == []


def test_install_when_the_tool_vanished_fails(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = {"n": 0}

    def flaky(name: str) -> str | None:
        if name != "npm":
            return None
        calls["n"] += 1
        return "/usr/local/bin/npm" if calls["n"] == 1 else None

    monkeypatch.setattr(cli.shutil, "which", flaky)

    result = runner.invoke(
        app, ["--data-dir", str(data_dir), "engines", "install", "codex-cli", "-y"]
    )

    assert result.exit_code == 1
    assert "`npm` was not found" in result.output
    assert recorder.calls == []


def test_login_prints_the_command(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools(monkeypatch, codex="/usr/local/bin/codex")

    result = runner.invoke(app, ["--data-dir", str(data_dir), "engines", "login", "codex-cli"])

    assert result.exit_code == 0, result.output
    assert "Run: /usr/local/bin/codex login" in result.stdout
    assert recorder.calls == []


def test_login_open_opens_a_terminal(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools(monkeypatch, claude="/home/me/.local/bin/claude")

    result = runner.invoke(
        app, ["--data-dir", str(data_dir), "engines", "login", "claude-subscription", "--open"]
    )

    assert result.exit_code == 0, result.output
    argv, env = recorder.calls[0]
    assert argv == ["/home/me/.local/bin/claude"]
    assert env is not None
    assert "Opened a terminal (xterm)" in result.stdout
    assert "/login" in result.stdout


def test_login_without_a_terminal_prints_the_command(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder.opened = False
    tools(monkeypatch, gemini="/usr/bin/gemini")

    result = runner.invoke(
        app, ["--data-dir", str(data_dir), "engines", "login", "gemini-cli", "--open"]
    )

    assert result.exit_code == 1
    assert "run this yourself: /usr/bin/gemini" in result.output


def test_login_errors(data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    tools(monkeypatch)

    missing = runner.invoke(app, ["--data-dir", str(data_dir), "engines", "login", "codex-cli"])
    ollama = runner.invoke(app, ["--data-dir", str(data_dir), "engines", "login", "ollama"])

    assert missing.exit_code == 1
    assert "obt engines install codex-cli" in missing.output
    assert ollama.exit_code == 2
    assert "has no sign-in command" in ollama.output


def test_doctor_suggests_the_install_recipe(
    data_dir: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    def create(engine_id: str, **_options: object) -> FakeEngine:
        status = HealthStatus.NOT_INSTALLED if engine_id != "fake" else HealthStatus.OK
        return FakeEngine(health=EngineHealth(status=status, message="missing"))

    monkeypatch.setattr(cli, "create_engine", create)
    tools(monkeypatch, bash="/bin/bash", curl="/usr/bin/curl")

    result = runner.invoke(app, ["--data-dir", str(data_dir), "doctor"])

    assert result.exit_code == 0, result.output
    out = result.stdout
    assert (
        "    install: bash -c 'curl -fsSL https://claude.ai/install.sh | bash'  "
        "(`obt engines install claude-subscription`; source: https://code.claude.com/docs/en/setup)"
    ) in out
    assert "install: Install Node.js first" in out  # gemini-cli without npm
    assert "https://nodejs.org/en/download" in out
    # anthropic-api has nothing to install
    api_block = out.split("anthropic-api", 1)[1].split("\n  ", 1)[0]
    assert "install:" not in api_block


def test_engines_help_lists_the_setup_commands() -> None:
    result = runner.invoke(app, ["engines", "--help"], terminal_width=200)

    assert result.exit_code == 0
    for command in ("install", "login", "key"):
        assert command in result.stdout


def test_run_installer_runs_in_this_terminal() -> None:
    # The real function (the suite's guard replaces it at test time), with a harmless command.
    code = REAL_RUN_INSTALLER([sys.executable, "-c", "raise SystemExit(4)"], dict(os.environ))

    assert code == 4


def test_run_installer_writes_stdin() -> None:
    script = "import sys\nraise SystemExit(0 if sys.stdin.read() == 'hello\\n' else 5)"

    code = REAL_RUN_INSTALLER([sys.executable, "-c", script], dict(os.environ), "hello\n")

    assert code == 0
