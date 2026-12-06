"""The install runner with fake installers (``python -c``): streamed lines, exit codes, the
timeout, cancel and the one-at-a-time rule (E15-3). Nothing real is installed."""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from openbooktranslation.engines.install import runner as runner_module
from openbooktranslation.engines.install.log import TaskLog
from openbooktranslation.engines.install.recipes import InstallRecipe
from openbooktranslation.engines.install.runner import (
    InstallFinishedEvent,
    InstallLineEvent,
    InstallRun,
    InstallRunner,
    InstallRunning,
    clean_line,
    decode_line,
    fallback_encoding,
    kill_tree,
    spawn_options,
)

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def recipe(mode: str = "background") -> InstallRecipe:
    return InstallRecipe(
        id="codex-cli.linux.npm",
        engine_id="codex-cli",
        tool="codex",
        vendor="Test",
        os="linux",
        method="npm",
        argv=("npm", "install", "-g", "@openai/codex"),
        documented_command="npm install -g @openai/codex",
        requires=("npm",),
        mode=mode,  # type: ignore[arg-type]
        source_url="https://example.com/docs",
    )


def python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def make_runner(tmp_path: Path, **kwargs: Any) -> InstallRunner:
    return InstallRunner(cwd=tmp_path, now=lambda: NOW, **kwargs)


async def finish(runner: InstallRunner, run: InstallRun) -> InstallFinishedEvent:
    await asyncio.wait_for(runner.wait(run), 30)
    last = run.log.events()[-1]
    assert isinstance(last, InstallFinishedEvent)
    return last


def lines(run: InstallRun) -> list[str]:
    return [e.text for e in run.log.events() if isinstance(e, InstallLineEvent)]


async def test_lines_stream_and_the_exit_code_is_reported(tmp_path: Path) -> None:
    located: list[str] = []

    def on_finished(run: InstallRun) -> str | None:
        located.append(run.status)
        return "/home/me/.local/bin/codex"

    runner = make_runner(tmp_path, on_finished=on_finished)
    code = "import sys\nprint('one')\nprint('two', file=sys.stderr, flush=True)\nprint('three')\n"
    run = runner.start("codex-cli", recipe(), python(code))

    assert runner.current is run
    finished = await finish(runner, run)

    assert sorted(lines(run)) == ["one", "three", "two"]
    assert finished.status == "succeeded"
    assert finished.exit_code == 0
    assert finished.tool_path == "/home/me/.local/bin/codex"
    assert "/home/me/.local/bin/codex" in finished.message
    assert located == ["succeeded"]
    assert run.finished_at == NOW
    assert runner.current is None
    assert runner.latest("codex-cli") is run
    assert [e.seq for e in run.log.events()] == list(range(1, len(run.log.events()) + 1))


async def test_a_failing_installer_reports_its_exit_code(tmp_path: Path) -> None:
    runner = make_runner(tmp_path)
    run = runner.start(
        "codex-cli", recipe(), python("print('npm ERR! EACCES')\nraise SystemExit(3)")
    )

    finished = await finish(runner, run)

    assert finished.status == "failed"
    assert finished.exit_code == 3
    assert "exit code 3" in finished.message
    assert lines(run) == ["npm ERR! EACCES"]


async def test_success_without_finding_the_tool_says_so(tmp_path: Path) -> None:
    runner = make_runner(tmp_path, on_finished=lambda _run: None)
    run = runner.start("codex-cli", recipe(), python("pass"))

    finished = await finish(runner, run)

    assert finished.status == "succeeded"
    assert finished.tool_path is None
    assert "was not found yet" in finished.message


async def test_a_failing_hook_does_not_lose_the_finished_event(tmp_path: Path) -> None:
    def broken(_run: InstallRun) -> str | None:
        raise RuntimeError("boom")

    runner = make_runner(tmp_path, on_finished=broken)
    run = runner.start("codex-cli", recipe(), python("pass"))

    assert (await finish(runner, run)).status == "succeeded"


async def test_the_timeout_stops_the_installer(tmp_path: Path) -> None:
    runner = make_runner(tmp_path, timeout=0.5)
    run = runner.start(
        "codex-cli", recipe(), python("import time\nprint('start', flush=True)\ntime.sleep(60)")
    )

    finished = await finish(runner, run)

    assert finished.status == "timed_out"
    assert finished.exit_code is None
    assert "did not finish within" in finished.message
    assert lines(run) == ["start"]


async def test_cancel_stops_the_installer_and_its_children(tmp_path: Path) -> None:
    marker = tmp_path / "child.pid"
    code = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(marker)!r}, 'w').write(str(child.pid))\n"
        "print('started', flush=True)\n"
        "time.sleep(60)\n"
    )
    runner = make_runner(tmp_path)
    run = runner.start("codex-cli", recipe(), python(code))
    await asyncio.wait_for(run.log.next_events(0), 30)

    cancelled = await runner.cancel("codex-cli")

    assert cancelled is run
    assert run.status == "cancelled"
    last = run.log.events()[-1]
    assert isinstance(last, InstallFinishedEvent)
    assert last.status == "cancelled"
    if sys.platform != "win32":
        child = int(marker.read_text())
        for _ in range(100):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            await asyncio.sleep(0.05)
        else:  # pragma: no cover - only when the child survived
            pytest.fail("the installer's child process survived the cancel")


async def test_only_one_install_runs_at_a_time(tmp_path: Path) -> None:
    runner = make_runner(tmp_path)
    first = runner.start("codex-cli", recipe(), python("import time\ntime.sleep(60)"))

    with pytest.raises(InstallRunning) as error:
        runner.start("gemini-cli", recipe(), python("pass"))
    assert error.value.engine_id == "codex-cli"

    assert await runner.cancel("gemini-cli") is None  # not the running engine
    await runner.shutdown()
    assert first.status == "cancelled"
    second = runner.start("gemini-cli", recipe(), python("pass"))
    assert (await finish(runner, second)).status == "succeeded"


async def test_cancel_without_a_running_install_returns_none(tmp_path: Path) -> None:
    runner = make_runner(tmp_path)
    assert await runner.cancel("codex-cli") is None
    await runner.shutdown()


async def test_a_missing_executable_fails_cleanly(tmp_path: Path) -> None:
    async def missing(*_args: str, **_kwargs: object) -> asyncio.subprocess.Process:
        raise FileNotFoundError(2, "No such file or directory")

    runner = make_runner(tmp_path, spawn=missing)
    run = runner.start("codex-cli", recipe(), [str(tmp_path / "no-such-npm"), "install"])

    finished = await finish(runner, run)

    assert finished.status == "failed"
    assert "Could not start" in finished.message
    assert "No such file or directory" in finished.message


async def test_access_denied_on_windows_suggests_an_antivirus(tmp_path: Path) -> None:
    # Microsoft Defender blocking a command line surfaces as ERROR_ACCESS_DENIED (5).
    async def blocked(*_args: str, **_kwargs: object) -> asyncio.subprocess.Process:
        error = PermissionError(13, "Access denied")
        setattr(error, "winerror", 5)  # noqa: B010 - only set on Windows by CPython
        raise error

    runner = make_runner(tmp_path, spawn=blocked)
    run = runner.start("codex-cli", recipe(), ["powershell", "-Command", "-"], stdin="x\n")

    finished = await finish(runner, run)

    assert finished.status == "failed"
    assert "Could not start `powershell`: Access denied" in finished.message
    assert "an antivirus may have blocked it" in finished.message


def test_other_start_failures_get_no_antivirus_hint() -> None:
    message = runner_module.start_failure("npm", PermissionError(13, "Permission denied"))

    assert message == "Could not start `npm`: Permission denied"


async def test_the_suite_refuses_to_run_anything_but_its_python_fakes() -> None:
    with pytest.raises(AssertionError, match="real installer"):
        await runner_module.spawn_process("bash", "-c", "curl -fsSL https://claude.ai/install.sh")


async def test_terminal_recipes_are_refused(tmp_path: Path) -> None:
    runner = make_runner(tmp_path)
    with pytest.raises(ValueError, match="terminal"):
        runner.start("ollama", recipe("terminal"), python("pass"))


async def test_stdin_is_closed_so_prompts_fail_instead_of_hanging(tmp_path: Path) -> None:
    runner = make_runner(tmp_path)
    code = "import sys\nprint(repr(sys.stdin.read()))\n"
    run = runner.start("codex-cli", recipe(), python(code))

    await finish(runner, run)

    assert lines(run) == ["''"]


async def test_stdin_text_is_written_then_closed(tmp_path: Path) -> None:
    # How a PowerShell one-liner reaches `powershell -Command -` (recipes.stdin_form).
    runner = make_runner(tmp_path)
    code = "import sys\nprint(repr(sys.stdin.read()))\n"
    run = runner.start("codex-cli", recipe(), python(code), stdin="irm x | iex\n")

    finished = await finish(runner, run)

    assert finished.status == "succeeded"
    assert lines(run) == [repr("irm x | iex\n")]


async def test_an_installer_that_ignores_its_stdin_still_finishes(tmp_path: Path) -> None:
    runner = make_runner(tmp_path)
    run = runner.start(
        "codex-cli", recipe(), python("raise SystemExit(2)"), stdin="x" * (8 * 1024 * 1024)
    )

    finished = await finish(runner, run)

    assert finished.status == "failed"
    assert finished.exit_code == 2


async def test_the_environment_and_working_folder_are_passed(tmp_path: Path) -> None:
    runner = make_runner(tmp_path)
    code = "import os\nprint(os.environ['OBT_TEST_VALUE'])\nprint(os.getcwd())\n"
    env = {**os.environ, "OBT_TEST_VALUE": "seen"}
    run = runner.start("codex-cli", recipe(), python(code), env=env)

    await finish(runner, run)

    assert lines(run) == ["seen", str(tmp_path)]


async def test_long_and_unterminated_output_is_split(tmp_path: Path) -> None:
    runner = make_runner(tmp_path)
    code = (
        "import sys, time\nsys.stdout.write('x' * 9000)\nsys.stdout.flush()\ntime.sleep(0.3)\n"
        "sys.stdout.write('tail')\n"
    )
    run = runner.start("codex-cli", recipe(), python(code))

    await finish(runner, run)

    output = lines(run)
    assert output[-1].endswith("tail")
    assert all(len(line) <= runner_module.MAX_LINE_CHARS for line in output)


def test_clean_line_strips_colours_and_progress_redraws() -> None:
    assert clean_line("\x1b[32mdone\x1b[0m") == "done"
    assert clean_line("10%\r50%\r100%") == "100%"
    assert clean_line("windows line\r") == "windows line"
    assert len(clean_line("y" * 5000)) == runner_module.MAX_LINE_CHARS


def test_spawn_options_per_os() -> None:
    assert spawn_options("linux") == {"start_new_session": True}
    assert spawn_options("darwin") == {"start_new_session": True}
    assert "creationflags" in spawn_options("win32")


class FakeProcess:
    pid = 4242

    def __init__(self) -> None:
        self.killed = False

    def kill(self) -> None:
        self.killed = True


def test_kill_tree_on_windows_uses_taskkill() -> None:
    calls: list[list[str]] = []
    process = FakeProcess()

    def run(args: list[str], **_kwargs: object) -> None:
        calls.append(args)

    kill_tree(process, "win32", run=run)  # type: ignore[arg-type]

    assert calls == [["taskkill", "/F", "/T", "/PID", "4242"]]
    assert process.killed


def test_kill_tree_on_windows_survives_a_missing_taskkill() -> None:
    process = FakeProcess()

    def run(_args: list[str], **_kwargs: object) -> None:
        raise FileNotFoundError("taskkill")

    kill_tree(process, "win32", run=run)  # type: ignore[arg-type]

    assert process.killed


def test_kill_tree_ignores_a_process_already_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(_pid: int, _sig: int) -> None:
        raise ProcessLookupError

    monkeypatch.setattr(runner_module.os, "killpg", gone, raising=False)
    kill_tree(FakeProcess(), "linux")  # type: ignore[arg-type]


async def test_task_log_rules() -> None:
    log: TaskLog[InstallLineEvent] = TaskLog(max_events=2)
    with pytest.raises(ValueError, match="expected seq 1"):
        log.append(InstallLineEvent(seq=5, text="x"))
    waiter = asyncio.ensure_future(log.next_events(0))
    await asyncio.sleep(0)
    for seq in (1, 2, 3):
        log.append(InstallLineEvent(seq=seq, text=str(seq)))
    assert [e.seq for e in await waiter] == [2, 3]
    assert [e.seq for e in log.events()] == [2, 3]  # the oldest was dropped
    log.append(InstallFinishedEvent(seq=4, status="succeeded", exit_code=0, message="ok"))  # type: ignore[arg-type]
    assert log.closed
    assert await log.next_events(4) == []
    with pytest.raises(RuntimeError):
        log.append(InstallLineEvent(seq=5, text="late"))


def test_output_that_is_not_utf8_is_read_in_the_console_code_page() -> None:
    # Windows PowerShell 5.1 writes in the OEM code page: "módulo", "não" in cp850.
    assert decode_line("módulo".encode(), "cp850") == "módulo"
    assert decode_line("m\xa2dulo n\xc6o".encode("latin-1"), "cp850") == "módulo não"
    assert decode_line(b"m\xa2dulo", "no-such-codec") == "m\ufffddulo"


def test_the_fallback_encoding_per_os() -> None:
    assert fallback_encoding("win32") == "oem"
    assert fallback_encoding("linux") == "utf-8"
    assert fallback_encoding("darwin") == "utf-8"


async def test_the_runner_decodes_console_output(tmp_path: Path) -> None:
    runner = make_runner(tmp_path, platform="linux")
    code = "import sys\nsys.stdout.buffer.write(b'caf\\xe9\\n')\n"
    run = runner.start("codex-cli", recipe(), python(code))

    await finish(runner, run)

    assert lines(run) == ["caf\ufffd"]  # not UTF-8, and the fallback off Windows is UTF-8
