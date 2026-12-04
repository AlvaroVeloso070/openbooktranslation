"""``run_cli``: the subprocess helper behind the CLI engines, driven by a stub executable."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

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
    (workdir / "settings.json").write_text("{}")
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
        await run_cli([str(stub.path)], timeout=1.5)

    assert isinstance(info.value, EngineUnavailable)
    assert info.value.timeout == 1.5
    assert "did not finish within 1.5 s" in info.value.message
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
    script.write_text("not a program")
    with pytest.raises(CliNotFound):
        await run_cli([str(script)], timeout=5)


async def test_empty_args_are_rejected() -> None:
    with pytest.raises(ValueError, match="executable"):
        await run_cli([], timeout=5)


def test_isolated_workdir_is_empty_and_removed() -> None:
    with isolated_workdir(prefix="obt-x-") as path:
        assert path.is_dir()
        assert list(path.iterdir()) == []
        assert path.name.startswith("obt-x-")
        (path / "file").write_text("data")
    assert not path.exists()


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
