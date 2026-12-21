"""Upgrade, extend, restart or uninstall the app from outside its own environment (ADR 0011,
ADR 0019).

:func:`openbooktranslation.updates.apply_update`, :mod:`openbooktranslation.addons` and ``obt
uninstall`` copy this file to a temporary folder and start it, detached, with the *base*
interpreter: not the tool's virtual environment, whose files ``uv tool upgrade`` replaces
(Windows locks files in use). So this module uses the standard library only and never imports
the package.

``upgrade``: wait until the app's process has exited, run ``<uv> tool upgrade
openbooktranslation``, write the outcome to ``--result`` (read by ``obt launch
--after-update``) and to the log, then start the app again with ``--after-update``. If the upgrade
fails, the old version is still installed and starts the same way, and the error is reported.

``addon``: the same, but the command is ``<uv> tool install [--python X] [--with R]
openbooktranslation[<extras>]<specifier>`` (an add-on such as ``embed``, ADR 0019). Without
``--upgrade``, uv keeps the installed version and only adds what the extras need; the receipt
then lists the extras, so later upgrades keep them.

``restart``: wait until the app's process has exited, then start it again (no uv, no report).

``uninstall``: wait for the app's processes, then run ``<uv> tool uninstall
openbooktranslation``.

Usage::

    python -I helper.py upgrade --wait-pid PID --uv UV --log LOG --result RESULT \\
        --old-version 0.1.0 -- /path/to/obt launch
    python -I helper.py addon --wait-pid PID --uv UV --log LOG --result RESULT \\
        --old-version 0.3.0 --addon embed --spec 'openbooktranslation[embed]' --python 3.12 \\
        -- /path/to/obt launch
    python -I helper.py restart --wait-pid PID --log LOG -- /path/to/obt launch
    python -I helper.py uninstall --wait-pid PID --uv UV --log LOG
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PACKAGE = "openbooktranslation"
WAIT_TIMEOUT_SECONDS = 120.0
"""How long to wait for the app to exit before giving up."""
UV_TIMEOUT_SECONDS = 1800.0
"""``uv tool upgrade`` may download a lot (the first update after a long time)."""
POLL_SECONDS = 0.2
SETTLE_SECONDS = 2.0 if sys.platform == "win32" else 0.0

ACTIONS = ("upgrade", "addon", "restart", "uninstall")

Runner = Callable[[Sequence[str], float], tuple[int, str]]
Spawner = Callable[[Sequence[str]], None]


# ---------------------------------------------------------------- processes


if sys.platform == "win32":  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _STILL_ACTIVE = 259
    _ERROR_ACCESS_DENIED = 5

    def pid_alive(pid: int) -> bool:
        """Whether a process with this id exists (and has not exited)."""
        if pid <= 0:
            return False
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)

    _HIDDEN: int = subprocess.CREATE_NO_WINDOW
    _DETACHED: int = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

else:
    _HIDDEN = 0
    _DETACHED = 0

    def pid_alive(pid: int) -> bool:
        """Whether a process with this id exists (and has not exited)."""
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:  # it exists, but belongs to someone else
            return True
        return True


def wait_for_exit(
    pids: Sequence[int],
    timeout: float = WAIT_TIMEOUT_SECONDS,
    *,
    alive: Callable[[int], bool] = pid_alive,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    settle: float | None = None,
) -> bool:
    """Wait until none of ``pids`` runs any more; ``False`` if one still runs at the timeout.

    Then wait ``settle`` seconds more (default: 2 s on Windows, where the ``obt.exe`` launcher
    that started the app exits just after it and must release its file too)."""
    deadline = clock() + timeout
    while any(alive(pid) for pid in pids):
        if clock() >= deadline:
            return False
        sleep(POLL_SECONDS)
    pause = SETTLE_SECONDS if settle is None else settle
    if pause and pids:
        sleep(pause)
    return True


def run_command(command: Sequence[str], timeout: float) -> tuple[int, str]:
    """Run ``command`` without a window; its exit code and its combined output."""
    try:
        completed = subprocess.run(  # noqa: S603 - our own command line
            list(command),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
            creationflags=_HIDDEN,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, f"{type(exc).__name__}: {exc}"
    output = completed.stdout.decode("utf-8", "replace") if completed.stdout else ""
    return completed.returncode, output


_detached: list[subprocess.Popen[bytes]] = []
"""Processes started by :func:`spawn_detached`, kept so that they are not reported as "still
running" when collected: this process exits soon after, and they live on."""


def spawn_detached(command: Sequence[str]) -> None:
    """Start ``command`` in the background, detached from this process and its console."""
    process = subprocess.Popen(  # noqa: S603 - our own command line
        list(command),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,  # POSIX: own session, so the app's exit does not stop it
        creationflags=_DETACHED,  # Windows: no console, own process group
    )
    _detached.append(process)


# ---------------------------------------------------------------- reporting


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def log(path: Path | None, message: str) -> None:
    """Append ``message`` to the log file (never fails)."""
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{_now()} {message.rstrip()}\n")
    except OSError:
        pass


def write_result(path: Path | None, result: dict[str, Any]) -> None:
    """Write the outcome for ``obt launch --after-update`` (never fails)."""
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(result), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        pass


def _version_program(program: str) -> str:
    """The program to ask for the version: for the windowless ``obt-app``, the console script
    ``obt`` beside it, because a GUI program prints nothing on Windows."""
    path = Path(program)
    if path.stem.lower() == "obt-app":
        console = path.with_name("obt" + path.suffix)
        if console.is_file():
            return str(console)
    return program


def _installed_version(launcher: Sequence[str], runner: Runner) -> str | None:
    """The version the launcher reports now (``obt --version`` prints ``obt X``)."""
    if not launcher:
        return None
    code, output = runner([_version_program(launcher[0]), "--version"], 60.0)
    words = output.split()
    if code != 0 or len(words) < 2 or words[0] != "obt":
        return None
    return words[1]


# ---------------------------------------------------------------- actions


def _install_and_relaunch(
    args: argparse.Namespace,
    command: list[str],
    *,
    what: str,
    stuck: str,
    report: dict[str, Any],
    runner: Runner,
    spawn: Spawner,
    wait: Callable[[Sequence[int]], bool],
) -> int:
    """Wait for the app, run ``command`` (uv), report how it went and start the app again with
    ``--after-update`` (the old environment if uv failed). ``what`` names the action in the log,
    ``stuck`` says what did not happen when the app does not stop, and ``report`` holds the
    result's fields besides the outcome."""
    log_path: Path | None = args.log
    relaunch: list[str] = list(args.relaunch)
    log(log_path, f"{what}: waiting for the app (pid {', '.join(map(str, args.wait_pid))}) to exit")
    if not wait(args.wait_pid):
        message = f"the app did not stop, so {stuck}"
        log(log_path, f"{what} failed: {message}")
        write_result(
            args.result,
            {**report, "ok": False, "from": args.old_version, "error": message, "at": _now()},
        )
        return 1
    log(log_path, f"{what}: running " + " ".join(command))
    code, output = runner(command, UV_TIMEOUT_SECONDS)
    log(log_path, output or "(no output)")
    new_version = _installed_version(relaunch, runner) if code == 0 else None
    if code == 0:
        log(log_path, f"{what}: done ({args.old_version} -> {new_version or 'unknown'})")
        result: dict[str, Any] = {**report, "ok": True, "from": args.old_version, "to": new_version}
    else:
        lines = [line for line in output.strip().splitlines() if line.strip()]
        error = lines[-1] if lines else f"uv exited with code {code}"
        log(log_path, f"{what} failed (exit code {code}): {error}")
        result = {**report, "ok": False, "from": args.old_version, "error": error}
    result["at"] = _now()
    write_result(args.result, result)
    if relaunch:
        try:
            spawn([*relaunch, "--after-update"])
        except OSError as exc:
            log(log_path, f"could not start the app again: {exc}")
            return 1
    return 0 if code == 0 else 1


def upgrade(
    args: argparse.Namespace,
    *,
    runner: Runner = run_command,
    spawn: Spawner = spawn_detached,
    wait: Callable[[Sequence[int]], bool] = wait_for_exit,
) -> int:
    return _install_and_relaunch(
        args,
        [args.uv, "tool", "upgrade", PACKAGE],
        what="update",
        stuck="it was not updated",
        report={},
        runner=runner,
        spawn=spawn,
        wait=wait,
    )


def addon_command(args: argparse.Namespace) -> list[str]:
    """``<uv> tool install [--python X] [--with R]... <spec>``: no ``--upgrade``, so the
    installed version stays."""
    command = [args.uv, "tool", "install"]
    if args.python:
        command += ["--python", args.python]
    for requirement in args.with_:
        command += ["--with", requirement]
    return [*command, args.spec]


def addon(
    args: argparse.Namespace,
    *,
    runner: Runner = run_command,
    spawn: Spawner = spawn_detached,
    wait: Callable[[Sequence[int]], bool] = wait_for_exit,
) -> int:
    return _install_and_relaunch(
        args,
        addon_command(args),
        what="add-on install",
        stuck="the add-on was not installed",
        report={"action": "addon", "addon": args.addon},
        runner=runner,
        spawn=spawn,
        wait=wait,
    )


def restart(
    args: argparse.Namespace,
    *,
    spawn: Spawner = spawn_detached,
    wait: Callable[[Sequence[int]], bool] = wait_for_exit,
) -> int:
    """Wait for the app to exit, then start it again."""
    log_path: Path | None = args.log
    if not wait(args.wait_pid):
        log(log_path, "restart failed: the app did not stop")
        return 1
    log(log_path, "restart: starting the app again")
    try:
        spawn(list(args.relaunch))
    except OSError as exc:
        log(log_path, f"could not start the app again: {exc}")
        return 1
    return 0


def uninstall(
    args: argparse.Namespace,
    *,
    runner: Runner = run_command,
    wait: Callable[[Sequence[int]], bool] = wait_for_exit,
) -> int:
    log_path: Path | None = args.log
    if not wait(args.wait_pid):
        log(log_path, "uninstall failed: the app did not stop")
        return 1
    command = [args.uv, "tool", "uninstall", PACKAGE]
    log(log_path, "uninstall: running " + " ".join(command))
    code, output = runner(command, UV_TIMEOUT_SECONDS)
    log(log_path, output or "(no output)")
    log(log_path, "uninstall: done" if code == 0 else f"uninstall failed (exit code {code})")
    return 0 if code == 0 else 1


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="obt-update-helper", description=__doc__)
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("--wait-pid", type=int, action="append", default=[])
    parser.add_argument("--uv", default=None, help="Absolute path of uv (not for restart).")
    parser.add_argument("--log", type=Path, default=None)
    parser.add_argument("--result", type=Path, default=None)
    parser.add_argument("--old-version", default="unknown")
    parser.add_argument("--addon", default=None, help="addon: the add-on's name, for the report.")
    parser.add_argument("--spec", default=None, help="addon: the requirement to install.")
    parser.add_argument("--python", default=None, help="addon: the tool's Python request.")
    parser.add_argument(
        "--with", dest="with_", action="append", default=[], help="addon: a --with requirement."
    )
    parser.add_argument("relaunch", nargs="*", help="The command that starts the app.")
    args = parser.parse_args(list(argv))
    if args.action != "restart" and not args.uv:
        parser.error(f"{args.action} needs --uv")
    if args.action == "addon" and not (args.spec and args.addon):
        parser.error("addon needs --spec and --addon")
    if args.action == "restart" and not args.relaunch:
        parser.error("restart needs the command that starts the app")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.action == "upgrade":
        return upgrade(args)
    if args.action == "addon":
        return addon(args)
    if args.action == "restart":
        return restart(args)
    return uninstall(args)


if __name__ == "__main__":
    sys.exit(main())
