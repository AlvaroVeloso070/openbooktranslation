"""``run_cli``: the subprocess helper behind the CLI engines, driven by a stub executable."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from openbooktranslation.engines import subprocess_cli
from openbooktranslation.engines.errors import EngineUnavailable
from openbooktranslation.engines.subprocess_cli import (
    CliNotFound,
    CliTimeout,
    isolated_workdir,
    json_events,
    retry_after_from_text,
    run_cli,
)
from tests.helpers.stub_cli import StubCli, wait_dead

# Starting cmd.exe + python (+ a child) is slow on Windows runners; the stub must have written
# its pids before the timeout fires.
HANG_TIMEOUT = 8.0 if sys.platform == "win32" else 1.5


@pytest.fixture
def stub(tmp_path: Path) -> StubCli:
    return StubCli("tool", root=tmp_path)


async def test_streams_stdout_lines_as_they_arrive(stub: StubCli) -> None:
    stub.set(stdout=['{"type": "a"}', "plain", '{"type": "b"}'], delay=0.05)
    seen: list[tuple[str, float]] = []
    loop = asyncio.get_running_loop()

    result = await run_cli(
        [str(stub.path)], timeout=30, on_line=lambda line: seen.append((line, loop.time()))
    )

    assert result.ok
    assert result.returncode == 0
    assert result.stdout_lines == ['{"type": "a"}', "plain", '{"type": "b"}']
    assert [line for line, _ in seen] == result.stdout_lines
    # streamed: the callback saw the first line well before the last one was printed
    assert seen[-1][1] - seen[0][1] >= 0.05


async def test_passes_arguments_verbatim_and_feeds_stdin(stub: StubCli) -> None:
    tricky = ["exec", "$(touch pwned)", "; rm -rf /", "a b", "'quoted'", "*"]
    await run_cli([str(stub.path), *tricky], stdin="héllo\nworld", timeout=30)

    [call] = stub.calls()
    assert call["argv"] == tricky  # no shell: nothing was expanded or split
    assert call["stdin"] == "héllo\nworld"


async def test_runs_in_a_fresh_temp_dir_that_is_removed(stub: StubCli) -> None:
    await run_cli([str(stub.path)], timeout=30)
    await run_cli([str(stub.path)], timeout=30)

    first, second = stub.calls()
    assert first["cwd"] != second["cwd"]
    assert first["files"] == {}
    assert not Path(first["cwd"]).exists()
    assert Path(first["cwd"]).name.startswith("obt-cli-")


async def test_uses_the_given_cwd_and_env(stub: StubCli, tmp_path: Path) -> None:
    stub.record_env = ["OBT_TEST_FLAG"]
    stub.set()
    workdir = tmp_path / "work"
    workdir.mkdir()
    (workdir / "settings.json").write_text("{}", encoding="utf-8")
    env = {**os.environ, "OBT_TEST_FLAG": "on"}

    await run_cli([str(stub.path)], timeout=30, cwd=workdir, env=env)

    [call] = stub.calls()
    assert Path(call["cwd"]) == workdir
    assert call["files"] == {"settings.json": "{}"}
    assert call["env"] == {"OBT_TEST_FLAG": "on"}


async def test_non_zero_exit_is_reported_with_stderr(stub: StubCli) -> None:
    stub.set(stdout=["partial"], stderr="Error: something broke\n", exit=3)

    result = await run_cli([str(stub.path)], timeout=30)

    assert not result.ok
    assert result.returncode == 3
    assert result.stdout_lines == ["partial"]
    assert result.stderr == "Error: something broke\n"


async def test_stderr_keeps_only_the_tail(stub: StubCli, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess_cli, "STDERR_KEEP", 10)
    stub.set(stderr="x" * 200_000 + "THE END")

    result = await run_cli([str(stub.path)], timeout=30)

    assert result.stderr.endswith("THE END")
    assert len(result.stderr) <= 10 + 65536


async def test_long_lines_are_read_whole(stub: StubCli) -> None:
    line = json.dumps({"text": "é" * 300_000})
    stub.set(stdout=[line])

    result = await run_cli([str(stub.path)], timeout=30)

    assert result.stdout_lines == [line]


async def test_a_process_that_ignores_stdin_is_fine(stub: StubCli) -> None:
    stub.set(read_stdin=False, stdout=["done"])

    result = await run_cli([str(stub.path)], stdin="x" * 5_000_000, timeout=30)

    assert result.stdout_lines == ["done"]


async def test_timeout_kills_the_process_group(stub: StubCli) -> None:
    stub.set(hang=True, spawn_child=True)

    with pytest.raises(CliTimeout) as info:
        await run_cli([str(stub.path)], timeout=HANG_TIMEOUT)

    assert isinstance(info.value, EngineUnavailable)
    assert info.value.timeout == HANG_TIMEOUT
    assert f"`tool` did not finish within {HANG_TIMEOUT:g} s" in info.value.message
    pids = stub.pids()
    assert len(pids) == 2  # the stub and the child it started
    assert await wait_dead(pids)


async def test_cancel_kills_the_process_group(stub: StubCli) -> None:
    stub.set(hang=True, spawn_child=True)
    task = asyncio.create_task(run_cli([str(stub.path)], timeout=60))
    await asyncio.wait_for(stub.started(), timeout=10)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    pids = stub.pids()
    assert len(pids) == 2
    assert await wait_dead(pids)


async def test_a_failing_line_callback_kills_the_process(stub: StubCli) -> None:
    stub.set(stdout=["boom"], hang=True)

    def explode(_: str) -> None:
        raise RuntimeError("callback failed")

    with pytest.raises(RuntimeError, match="callback failed"):
        await asyncio.wait_for(run_cli([str(stub.path)], timeout=60, on_line=explode), 30)


async def test_missing_executable(tmp_path: Path) -> None:
    with pytest.raises(CliNotFound, match="Could not start `nope`"):
        await run_cli([str(tmp_path / "nope")], timeout=5)


async def test_not_executable(tmp_path: Path) -> None:
    script = tmp_path / "plain.txt"
    script.write_text("not a program", encoding="utf-8")
    with pytest.raises(CliNotFound):
        await run_cli([str(script)], timeout=5)


async def test_not_a_program(tmp_path: Path) -> None:
    """Executable bits but no valid format (ENOEXEC; on Windows, WinError 193)."""
    script = tmp_path / "garbage"
    script.write_bytes(b"\x00\x01\x02 not a program")
    script.chmod(0o755)
    with pytest.raises(CliNotFound, match="Could not start `garbage`"):
        await run_cli([str(script)], timeout=5)


async def test_empty_args_are_rejected() -> None:
    with pytest.raises(ValueError, match="executable"):
        await run_cli([], timeout=5)


def test_isolated_workdir_is_empty_and_removed() -> None:
    with isolated_workdir(prefix="obt-x-") as path:
        assert path.is_dir()
        assert list(path.iterdir()) == []
        assert path.name.startswith("obt-x-")
        (path / "file").write_text("data", encoding="utf-8")
    assert not path.exists()


@pytest.mark.parametrize(
    ("executable", "name"),
    [
        ("/usr/local/bin/codex", "codex"),
        ("codex", "codex"),
        ("C:/Users/me/AppData/Roaming/npm/codex.cmd", "codex"),
        ("gemini.CMD", "gemini"),
        ("tool.exe", "tool"),
        ("my.tool", "my.tool"),
    ],
)
def test_display_name_drops_windows_program_suffixes(executable: str, name: str) -> None:
    assert subprocess_cli._display_name(executable) == name


# ---------------------------------------------------------------- the Windows branch, on any OS


class FakeProcess:
    """Just enough of ``asyncio.subprocess.Process`` for ``_kill_group``."""

    def __init__(self, pid: int = 4242, returncode: int | None = None) -> None:
        self.pid = pid
        self.returncode = returncode
        self.killed = 0

    def kill(self) -> None:
        self.killed += 1
        if self.returncode is not None:
            raise ProcessLookupError

    async def wait(self) -> int:
        return 0


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Pretend to be on Windows; record the commands ``_kill_group`` starts."""
    started: list[tuple[Any, ...]] = []

    async def fake_exec(*args: Any, **kwargs: Any) -> FakeProcess:
        started.append(args)
        assert kwargs["stdout"] == asyncio.subprocess.DEVNULL
        return FakeProcess(pid=1)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess_cli.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setenv("SYSTEMROOT", "C:\\Windows")
    return started


def test_windows_starts_the_child_in_a_new_process_group(
    windows: list[tuple[Any, ...]],
) -> None:
    assert subprocess_cli._spawn_options() == {"creationflags": 0x00000200}


def test_posix_starts_the_child_in_a_new_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert subprocess_cli._spawn_options() == {"start_new_session": True}


async def test_windows_kills_the_whole_process_tree(windows: list[tuple[Any, ...]]) -> None:
    process = FakeProcess(pid=4242)

    await subprocess_cli._kill_group(process)  # type: ignore[arg-type]

    [command] = windows
    assert command[1:] == ("/T", "/F", "/PID", "4242")
    # an absolute path, never looked up on PATH
    assert command[0] == os.path.join("C:\\Windows", "System32", "taskkill.exe")
    assert process.killed == 1  # and the leader itself, in case taskkill could not run


async def test_windows_still_kills_the_leader_without_taskkill(
    windows: list[tuple[Any, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def missing(*_args: Any, **_kwargs: Any) -> FakeProcess:
        raise FileNotFoundError("taskkill.exe")

    monkeypatch.setattr(subprocess_cli.asyncio, "create_subprocess_exec", missing)
    process = FakeProcess()

    await subprocess_cli._kill_group(process)  # type: ignore[arg-type]

    assert process.killed == 1


async def test_windows_has_nothing_to_kill_once_the_leader_exited(
    windows: list[tuple[Any, ...]],
) -> None:
    process = FakeProcess(returncode=0)

    await subprocess_cli._kill_group(process)  # type: ignore[arg-type]

    assert windows == []
    assert process.killed == 0


def test_isolated_workdir_cleanup_never_raises() -> None:
    # e.g. Windows, where a process that is still exiting keeps the folder open
    with isolated_workdir() as path:
        path.rmdir()
        path.write_text("not a folder any more", encoding="utf-8")
    assert path.is_file()
    path.unlink()


def test_json_events_skips_non_json_lines() -> None:
    lines = ['{"type": "a"}', "", "Loading...", "[1, 2]", "{broken", '  {"type": "b"}  ']
    assert json_events(lines) == [{"type": "a"}, {"type": "b"}]


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("You've hit your usage limit. Try again in 30 seconds.", 30.0),
        ("... or try again in 2 hours 31 minutes.", 2 * 3600 + 31 * 60),
        ("try again in 1 day, 2 hours and 3 minutes", 86400 + 7200 + 180),
        ("Quota exceeded. Please retry in 30.5s.", 30.5),
        ("Your quota will reset after 1h2m3s.", 3723.0),
        ('{"@type": "RetryInfo", "retryDelay": "34s"}', 34.0),
        ("retry-after: 12", None),
        ("Retry after 250ms", 0.25),
        ("limit resets in 5 mins", 300.0),
        ("try again at 3:04 PM", None),
        ("no delay here", None),
    ],
)
def test_retry_after_from_text(text: str, seconds: float | None) -> None:
    assert retry_after_from_text(text) == (pytest.approx(seconds) if seconds else None)
