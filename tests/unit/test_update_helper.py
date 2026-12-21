"""The update helper (E14-4): driven with a fake ``uv`` that records its arguments. It waits for
the app to exit, upgrades, reports and starts the app again with ``--after-update``; a failed
upgrade starts the old version and writes ``update.log``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from openbooktranslation import update_helper, updates
from openbooktranslation.update_helper import parse_args

POSIX_ONLY = pytest.mark.skipif(
    sys.platform == "win32", reason="the fake uv and obt are POSIX shell scripts"
)


class FakeRunner:
    def __init__(self, *answers: tuple[int, str]) -> None:
        self.answers = list(answers)
        self.calls: list[list[str]] = []

    def __call__(self, command: Sequence[str], _timeout: float) -> tuple[int, str]:
        self.calls.append(list(command))
        return self.answers.pop(0)


def args_for(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "upgrade",
        "--uv",
        "/bin/uv",
        "--wait-pid",
        "123",
        "--log",
        str(tmp_path / "logs" / "update.log"),
        "--result",
        str(tmp_path / "run" / "update-result.json"),
        "--old-version",
        "0.1.0",
        *extra,
        "--",
        "/opt/obt",
        "launch",
    ]


def result(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "run" / "update-result.json").read_text(encoding="utf-8"))


def test_parse_args(tmp_path: Path) -> None:
    args = parse_args(args_for(tmp_path))

    assert args.action == "upgrade"
    assert args.wait_pid == [123]
    assert args.relaunch == ["/opt/obt", "launch"]
    assert parse_args(["uninstall", "--uv", "u"]).relaunch == []


def test_a_successful_upgrade_relaunches_with_after_update(tmp_path: Path) -> None:
    runner = FakeRunner((0, "Updated openbooktranslation v0.1.0 -> v0.2.0\n"), (0, "obt 0.2.0\n"))
    spawned: list[list[str]] = []
    waited: list[list[int]] = []

    def wait(pids: Sequence[int]) -> bool:
        waited.append(list(pids))
        return True

    code = update_helper.upgrade(
        parse_args(args_for(tmp_path)),
        runner=runner,
        spawn=lambda c: spawned.append(list(c)),
        wait=wait,
    )

    assert code == 0
    assert waited == [[123]]
    assert runner.calls == [
        ["/bin/uv", "tool", "upgrade", "openbooktranslation"],
        ["/opt/obt", "--version"],
    ]
    assert spawned == [["/opt/obt", "launch", "--after-update"]]
    report = result(tmp_path)
    assert (report["ok"], report["from"], report["to"]) == (True, "0.1.0", "0.2.0")
    log = (tmp_path / "logs" / "update.log").read_text(encoding="utf-8")
    assert "Updated openbooktranslation v0.1.0 -> v0.2.0" in log
    assert "update: done (0.1.0 -> 0.2.0)" in log


@pytest.mark.parametrize("suffix", ["", ".exe"])
def test_the_version_comes_from_obt_beside_the_windowless_launcher(
    tmp_path: Path, suffix: str
) -> None:
    """On Windows the app starts again as ``obt-app.exe``, a GUI program that prints nothing:
    ``--version`` goes to ``obt.exe`` beside it (the v0.1.0 release run reported "unknown")."""
    gui = tmp_path / f"obt-app{suffix}"
    console = tmp_path / f"obt{suffix}"
    gui.touch()
    console.touch()
    runner = FakeRunner((0, "Updated\n"), (0, "obt 0.2.0\n"))
    spawned: list[list[str]] = []
    args = parse_args([*args_for(tmp_path)[:-2], str(gui)])

    update_helper.upgrade(
        args, runner=runner, spawn=lambda c: spawned.append(list(c)), wait=lambda _p: True
    )

    assert runner.calls[1] == [str(console), "--version"]
    assert spawned == [[str(gui), "--after-update"]]
    assert result(tmp_path)["to"] == "0.2.0"


def test_a_windowless_launcher_alone_is_asked_itself(tmp_path: Path) -> None:
    gui = tmp_path / "obt-app"
    gui.touch()
    runner = FakeRunner((0, "Updated\n"), (0, "obt 0.2.0\n"))
    args = parse_args([*args_for(tmp_path)[:-2], str(gui)])

    update_helper.upgrade(args, runner=runner, spawn=lambda _c: None, wait=lambda _p: True)

    assert runner.calls[1] == [str(gui), "--version"]


def test_a_failed_upgrade_starts_the_old_version_and_logs_why(tmp_path: Path) -> None:
    runner = FakeRunner((2, "Resolving...\nerror: Failed to fetch: network unreachable\n"))
    spawned: list[list[str]] = []

    code = update_helper.upgrade(
        parse_args(args_for(tmp_path)),
        runner=runner,
        spawn=lambda c: spawned.append(list(c)),
        wait=lambda _p: True,
    )

    assert code == 1
    assert spawned == [["/opt/obt", "launch", "--after-update"]]
    report = result(tmp_path)
    assert report["ok"] is False
    assert report["error"] == "error: Failed to fetch: network unreachable"
    log = (tmp_path / "logs" / "update.log").read_text(encoding="utf-8")
    assert "update failed (exit code 2)" in log


def test_no_output_and_an_odd_version_answer(tmp_path: Path) -> None:
    runner = FakeRunner((0, ""), (0, "something else"))
    update_helper.upgrade(
        parse_args(args_for(tmp_path)), runner=runner, spawn=lambda _c: None, wait=lambda _p: True
    )
    assert result(tmp_path)["to"] is None

    runner = FakeRunner((5, ""))
    update_helper.upgrade(
        parse_args(args_for(tmp_path)), runner=runner, spawn=lambda _c: None, wait=lambda _p: True
    )
    assert result(tmp_path)["error"] == "uv exited with code 5"


def test_an_app_that_does_not_stop_is_not_updated(tmp_path: Path) -> None:
    runner = FakeRunner()
    spawned: list[list[str]] = []

    code = update_helper.upgrade(
        parse_args(args_for(tmp_path)),
        runner=runner,
        spawn=lambda c: spawned.append(list(c)),
        wait=lambda _p: False,
    )

    assert code == 1
    assert runner.calls == []
    assert spawned == []
    assert result(tmp_path)["error"] == "the app did not stop, so it was not updated"


def test_a_relaunch_that_cannot_start_is_logged(tmp_path: Path) -> None:
    def broken(_command: Sequence[str]) -> None:
        raise FileNotFoundError("/opt/obt")

    code = update_helper.upgrade(
        parse_args(args_for(tmp_path)),
        runner=FakeRunner((0, "ok"), (1, "")),
        spawn=broken,
        wait=lambda _p: True,
    )

    assert code == 1
    assert "could not start the app again" in (tmp_path / "logs" / "update.log").read_text(
        encoding="utf-8"
    )


def test_uninstall(tmp_path: Path) -> None:
    log = tmp_path / "update.log"
    args = parse_args(["uninstall", "--uv", "/bin/uv", "--wait-pid", "9", "--log", str(log)])

    runner = FakeRunner((0, "Uninstalled 1 executable: obt"))
    assert update_helper.uninstall(args, runner=runner, wait=lambda _p: True) == 0
    assert runner.calls == [["/bin/uv", "tool", "uninstall", "openbooktranslation"]]
    assert update_helper.uninstall(args, runner=FakeRunner((1, "")), wait=lambda _p: True) == 1
    assert update_helper.uninstall(args, runner=FakeRunner(), wait=lambda _p: False) == 1
    assert "uninstall: done" in log.read_text(encoding="utf-8")


def test_wait_for_exit_polls_until_the_processes_are_gone() -> None:
    polls_left = {1: 3, 2: 1}  # how many more polls each pid answers "alive"
    slept: list[float] = []

    def is_alive(pid: int) -> bool:
        polls_left[pid] -= 1
        return polls_left[pid] >= 0

    assert update_helper.wait_for_exit([1, 2], alive=is_alive, sleep=slept.append, settle=0)
    assert slept == [update_helper.POLL_SECONDS] * 4  # 3 polls for pid 1, then 1 for pid 2

    slept.clear()
    assert update_helper.wait_for_exit([3], alive=lambda _p: False, sleep=slept.append, settle=2)
    assert slept == [2]  # Windows: let the launcher that wrapped the app exit too

    clock = iter([0.0, 5.0, 11.0])
    assert not update_helper.wait_for_exit(
        [1], 10.0, alive=lambda _pid: True, sleep=lambda _s: None, clock=lambda: next(clock)
    )


def test_pid_alive() -> None:
    assert update_helper.pid_alive(os.getpid())
    assert not update_helper.pid_alive(0)
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    assert not update_helper.pid_alive(process.pid)


def test_log_and_result_never_fail(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8")
    update_helper.log(blocker / "sub" / "update.log", "message")  # parent is a file
    update_helper.write_result(blocker / "sub" / "result.json", {"ok": True})
    update_helper.log(None, "nowhere")
    update_helper.write_result(None, {})


def test_run_command_reports_a_missing_program(tmp_path: Path) -> None:
    code, output = update_helper.run_command([str(tmp_path / "no-uv")], 5)
    assert code == 127
    assert "FileNotFoundError" in output

    code, output = update_helper.run_command([sys.executable, "-c", "print('hi')"], 30)
    assert (code, output.strip()) == (0, "hi")


# ---------------------------------------------------------------- the real thing


def fake_tools(tmp_path: Path, uv_exit: int) -> tuple[Path, Path, Path]:
    """A fake ``uv`` and ``obt`` that record their arguments in ``record/``."""
    record = tmp_path / "record"
    record.mkdir()
    uv = tmp_path / "bin" / "uv"
    uv.parent.mkdir()
    uv.write_text(
        "#!/bin/sh\n"
        f'if [ -e "{record}/app-exited" ]; then echo exited >> "{record}/uv.args"; fi\n'
        f'echo "$@" >> "{record}/uv.args"\n'
        f"exit {uv_exit}\n",
        encoding="utf-8",
    )
    obt = tmp_path / "bin" / "obt"
    obt.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then echo "obt 9.9.9"; exit 0; fi\n'
        f'echo "$@" >> "{record}/obt.args"\n',
        encoding="utf-8",
    )
    uv.chmod(0o755)
    obt.chmod(0o755)
    return uv, obt, record


def wait_for_file(path: Path, timeout: float = 20.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file() and path.read_text(encoding="utf-8").strip():
            return path.read_text(encoding="utf-8")
        time.sleep(0.05)
    raise AssertionError(f"{path} never appeared")


@POSIX_ONLY
@pytest.mark.slow
@pytest.mark.parametrize("uv_exit", [0, 1])
def test_the_helper_as_a_detached_process(tmp_path: Path, uv_exit: int) -> None:
    """``apply_update`` copies the helper out and starts it detached; it waits for the "app"
    (a short-lived child) to exit, runs the fake uv, and relaunches the fake obt."""
    uv, obt, record = fake_tools(tmp_path, uv_exit)
    data_dir = tmp_path / "data"
    app = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import pathlib, sys, time; time.sleep(0.8); pathlib.Path(sys.argv[1]).touch()",
            str(record / "app-exited"),
        ]
    )

    updates.apply_update(
        uv_path=str(uv),
        data_dir=data_dir,
        relaunch=[str(obt), "launch"],
        current="0.1.0",
        wait_pid=app.pid,
        temp_root=tmp_path,
    )
    app.wait()  # reap it, so its pid disappears

    relaunched = wait_for_file(record / "obt.args")
    assert relaunched.strip() == "launch --after-update"
    uv_lines = (record / "uv.args").read_text(encoding="utf-8").splitlines()
    assert uv_lines == ["exited", "tool upgrade openbooktranslation"]  # only after the app quit
    report = json.loads((data_dir / "run" / "update-result.json").read_text(encoding="utf-8"))
    log = (data_dir / "logs" / "update.log").read_text(encoding="utf-8")
    if uv_exit == 0:
        assert (report["ok"], report["to"]) == (True, "9.9.9")
    else:
        assert report["ok"] is False
        assert "update failed (exit code 1)" in log


@POSIX_ONLY
def test_main_runs_an_uninstall(tmp_path: Path) -> None:
    uv, _obt, record = fake_tools(tmp_path, 0)

    assert update_helper.main(["uninstall", "--uv", str(uv)]) == 0
    assert (record / "uv.args").read_text(
        encoding="utf-8"
    ) == "tool uninstall openbooktranslation\n"


@POSIX_ONLY
def test_main_runs_an_upgrade(tmp_path: Path) -> None:
    uv, obt, record = fake_tools(tmp_path, 0)

    assert update_helper.main(["upgrade", "--uv", str(uv), "--", str(obt), "launch"]) == 0
    assert wait_for_file(record / "obt.args").strip() == "launch --after-update"


# ---------------------------------------------------------------- add-ons and restart (ADR 0019)


def addon_args(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "addon",
        "--uv",
        "/bin/uv",
        "--wait-pid",
        "123",
        "--log",
        str(tmp_path / "logs" / "update.log"),
        "--result",
        str(tmp_path / "run" / "update-result.json"),
        "--old-version",
        "0.3.0",
        "--addon",
        "embed",
        "--spec",
        "openbooktranslation[embed,pdf]",
        *extra,
        "--",
        "/opt/obt",
        "launch",
    ]


def test_an_addon_install_keeps_the_version_and_relaunches(tmp_path: Path) -> None:
    runner = FakeRunner((0, "+ onnxruntime==1.32.0\n"), (0, "obt 0.3.0\n"))
    spawned: list[list[str]] = []
    args = parse_args(
        addon_args(tmp_path, "--python", "3.12", "--with", "rich", "--with", "httpx>=1")
    )

    code = update_helper.addon(
        args, runner=runner, spawn=lambda c: spawned.append(list(c)), wait=lambda _p: True
    )

    assert code == 0
    assert runner.calls[0] == [
        "/bin/uv",
        "tool",
        "install",
        "--python",
        "3.12",
        "--with",
        "rich",
        "--with",
        "httpx>=1",
        "openbooktranslation[embed,pdf]",
    ]
    assert "--upgrade" not in runner.calls[0]  # the installed version stays
    assert spawned == [["/opt/obt", "launch", "--after-update"]]
    report = result(tmp_path)
    assert {k: report[k] for k in ("ok", "from", "to", "action", "addon")} == {
        "ok": True,
        "from": "0.3.0",
        "to": "0.3.0",
        "action": "addon",
        "addon": "embed",
    }
    assert "add-on install: done (0.3.0 -> 0.3.0)" in (tmp_path / "logs" / "update.log").read_text(
        encoding="utf-8"
    )


def test_a_plain_addon_command(tmp_path: Path) -> None:
    args = parse_args(addon_args(tmp_path))

    assert update_helper.addon_command(args) == [
        "/bin/uv",
        "tool",
        "install",
        "openbooktranslation[embed,pdf]",
    ]


def test_a_failed_addon_install_still_starts_the_app(tmp_path: Path) -> None:
    runner = FakeRunner((1, "error: no network\n"))
    spawned: list[list[str]] = []

    code = update_helper.addon(
        parse_args(addon_args(tmp_path)),
        runner=runner,
        spawn=lambda c: spawned.append(list(c)),
        wait=lambda _p: True,
    )

    assert code == 1
    assert spawned == [["/opt/obt", "launch", "--after-update"]]
    report = result(tmp_path)
    assert (report["ok"], report["error"], report["action"]) == (
        False,
        "error: no network",
        "addon",
    )


def test_an_addon_install_waits_for_the_app(tmp_path: Path) -> None:
    runner = FakeRunner()

    code = update_helper.addon(
        parse_args(addon_args(tmp_path)),
        runner=runner,
        spawn=lambda _c: None,
        wait=lambda _p: False,
    )

    assert code == 1
    assert runner.calls == []
    report = result(tmp_path)
    assert report["error"] == "the app did not stop, so the add-on was not installed"
    assert report["addon"] == "embed"


def test_restart_starts_the_app_again_without_a_report(tmp_path: Path) -> None:
    log = tmp_path / "restart.log"
    args = parse_args(["restart", "--wait-pid", "9", "--log", str(log), "--", "/opt/obt", "launch"])
    spawned: list[list[str]] = []

    assert (
        update_helper.restart(args, spawn=lambda c: spawned.append(list(c)), wait=lambda _p: True)
        == 0
    )
    assert spawned == [["/opt/obt", "launch"]]  # no --after-update: there is nothing to report
    assert update_helper.restart(args, spawn=lambda _c: None, wait=lambda _p: False) == 1

    def broken(_command: Sequence[str]) -> None:
        raise OSError("gone")

    assert update_helper.restart(args, spawn=broken, wait=lambda _p: True) == 1
    text = log.read_text(encoding="utf-8")
    assert "restart failed: the app did not stop" in text
    assert "could not start the app again: gone" in text


@pytest.mark.parametrize(
    ("argv", "problem"),
    [
        (["upgrade"], "upgrade needs --uv"),
        (["uninstall"], "uninstall needs --uv"),
        (["addon", "--uv", "u", "--addon", "embed"], "addon needs --spec and --addon"),
        (["addon", "--uv", "u", "--spec", "x"], "addon needs --spec and --addon"),
        (["restart"], "restart needs the command"),
    ],
)
def test_each_action_checks_its_arguments(
    argv: list[str], problem: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        parse_args(argv)
    assert problem in capsys.readouterr().err


@POSIX_ONLY
def test_main_runs_an_addon_install_and_a_restart(tmp_path: Path) -> None:
    uv, obt, record = fake_tools(tmp_path, 0)
    argv = ["addon", "--uv", str(uv), "--addon", "embed", "--spec", "openbooktranslation[embed]"]

    assert update_helper.main([*argv, "--", str(obt), "launch"]) == 0
    assert wait_for_file(record / "obt.args").strip() == "launch --after-update"
    assert (record / "uv.args").read_text(
        encoding="utf-8"
    ) == "tool install openbooktranslation[embed]\n"

    (record / "obt.args").unlink()
    assert update_helper.main(["restart", "--", str(obt), "launch"]) == 0
    assert wait_for_file(record / "obt.args").strip() == "launch"
