"""``obt launch`` (E14-1, E14-4): one instance at a time, the instance file, the launcher's
opt-in update check, and no request to PyPI without consent."""

from __future__ import annotations

import asyncio
import functools
import json
import os
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest
from typer.testing import CliRunner

from openbooktranslation import __version__, appwindow, desktop, instance, launcher, updates
from openbooktranslation.cli import app
from openbooktranslation.instance import InstanceInfo, instance_path, lock_path
from openbooktranslation.launcher import KEEP_OPEN, LaunchOptions, launch
from openbooktranslation.server import create_app
from openbooktranslation.server import serve as serve_module
from openbooktranslation.server.serve import ServeConfig
from openbooktranslation.settings import Settings, load_settings
from openbooktranslation.storage.lock import ProjectLock

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


class Recorder:
    """A PyPI stand-in that records every request (the network guard of these tests)."""

    def __init__(self, latest: str = "99.0.0") -> None:
        self.requests: list[httpx2.Request] = []
        self.latest = latest

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(200, json={"info": {"version": self.latest}, "releases": {}})

    def client(self, timeout: float = 3.0) -> httpx2.AsyncClient:
        return MAKE_CLIENT(timeout, transport=httpx2.MockTransport(self.handle))


MAKE_CLIENT = updates.make_client  # the real one, before a test replaces it


class FakeServe:
    """Stands in for ``serve``: records the config, reports the server ready on a port."""

    def __init__(self, port: int = 54321, during: Callable[[], None] = lambda: None) -> None:
        self.calls: list[ServeConfig] = []
        self.port = port
        self.during = during
        self.instance_seen: InstanceInfo | None = None

    def __call__(self, settings: Settings, config: ServeConfig, **kwargs: Any) -> None:
        self.calls.append(config)
        kwargs["on_ready"](self.port)
        self.instance_seen = instance.read_instance(instance_path(settings.run_dir))
        self.during()


@pytest.fixture
def settings(data_dir: Path) -> Settings:
    return load_settings(data_dir)


def write_instance(settings: Settings, pid: int = 4321, port: int = 8123) -> Path:
    path = instance_path(settings.run_dir)
    instance.write_instance(path, InstanceInfo(pid=pid, port=port, version="0.1.0", started_at=NOW))
    return path


def run_launch(
    settings: Settings,
    *,
    options: LaunchOptions | None = None,
    serve: FakeServe | None = None,
    alive: Callable[[int], bool] = lambda _pid: False,
    probe: Callable[[str, float], bool] = lambda _url, _timeout: False,
    recorder: Recorder | None = None,
    **kwargs: Any,
) -> tuple[int, list[str], list[str]]:
    said: list[str] = []
    opened: list[str] = []
    code = launch(
        settings,
        options or LaunchOptions(),
        announce=said.append,
        open_url=opened.append,
        serve_fn=serve or FakeServe(),
        alive=alive,
        probe=probe,
        client_factory=(recorder or Recorder()).client,
        **{"clock": lambda: NOW, **kwargs},
    )
    return code, said, opened


# ---------------------------------------------------------------- single instance


def test_a_live_instance_is_reused(settings: Settings) -> None:
    write_instance(settings, pid=os.getpid(), port=8123)
    serve = FakeServe()
    probed: list[tuple[str, float]] = []

    def probe(url: str, timeout: float) -> bool:
        probed.append((url, timeout))
        return True

    code, said, opened = run_launch(settings, serve=serve, alive=lambda _p: True, probe=probe)

    assert code == 0
    assert opened == ["http://127.0.0.1:8123/"]
    assert probed == [("http://127.0.0.1:8123/", 2.0)]
    assert serve.calls == []
    assert "already running at http://127.0.0.1:8123/" in said[0]


def test_a_live_instance_without_the_browser(settings: Settings) -> None:
    write_instance(settings)

    code, _said, opened = run_launch(
        settings,
        options=LaunchOptions(open_browser=False),
        alive=lambda _p: True,
        probe=lambda _u, _t: True,
    )

    assert (code, opened) == (0, [])


@pytest.mark.parametrize(
    ("alive", "answers"),
    [(False, True), (True, False)],
    ids=["dead-pid", "no-health-answer"],
)
def test_a_stale_instance_file_leads_to_a_fresh_start(
    settings: Settings, alive: bool, answers: bool
) -> None:
    path = write_instance(settings, pid=999_999)
    serve = FakeServe(port=40000)

    code, _said, _opened = run_launch(
        settings, serve=serve, alive=lambda _p: alive, probe=lambda _u, _t: answers
    )

    assert code == 0
    assert len(serve.calls) == 1
    assert serve.instance_seen == InstanceInfo(
        pid=os.getpid(), port=40000, version=__version__, started_at=NOW
    )
    assert not path.exists()  # removed on shutdown


def test_an_unreadable_instance_file_is_replaced(settings: Settings) -> None:
    path = instance_path(settings.run_dir)
    path.parent.mkdir(parents=True)
    path.write_text("{garbage", encoding="utf-8")
    serve = FakeServe()

    assert run_launch(settings, serve=serve)[0] == 0
    assert len(serve.calls) == 1
    assert not path.exists()


def test_the_server_runs_like_serve_auto_resume_on_loopback(data_dir: Path) -> None:
    (data_dir / "settings.yaml").write_text("host: 192.168.1.10\nport: 8765\n", "utf-8")
    serve = FakeServe()

    run_launch(load_settings(data_dir), serve=serve, options=LaunchOptions(open_browser=False))

    (config,) = serve.calls
    assert (config.host, config.port, config.open_browser) == ("127.0.0.1", 8765, False)
    assert config.allow_remote is False
    assert config.options.auto_resume is True


def test_a_second_launch_waits_for_the_one_that_is_starting(settings: Settings) -> None:
    settings.run_dir.mkdir(parents=True)
    write_instance(settings, port=9001)
    answers = iter([False, False, True])  # not yet, not yet, now
    serve = FakeServe()
    with ProjectLock(lock_path(settings.run_dir), "launcher"):  # another launcher holds it
        code, said, opened = run_launch(
            settings,
            serve=serve,
            alive=lambda _p: True,
            probe=lambda _u, _t: next(answers),
            startup_wait=10,
        )

    assert code == 0
    assert serve.calls == []
    assert opened == ["http://127.0.0.1:9001/"]
    assert said[0].startswith("OpenBookTranslation is starting")


def test_a_second_launch_gives_up_when_the_first_never_answers(settings: Settings) -> None:
    settings.run_dir.mkdir(parents=True)
    with ProjectLock(lock_path(settings.run_dir), "launcher"):
        code, said, _opened = run_launch(settings, startup_wait=0)

    assert code == 1
    assert "does not answer" in said[-1]


def test_wait_for_instance_times_out() -> None:
    clock = iter([0.0, 1.0, 2.0])
    slept: list[float] = []

    found = instance.wait_for_instance(
        Path("/nonexistent/instance.json"),
        timeout=1.5,
        sleep=slept.append,
        clock=lambda: next(clock),
    )

    assert found is None
    assert slept == [0.25]


def test_remove_instance_keeps_a_newer_instance_file(settings: Settings) -> None:
    path = write_instance(settings, pid=1)

    instance.remove_instance(path, pid=2)
    assert path.exists()
    instance.remove_instance(path, pid=1)
    assert not path.exists()


def test_the_instance_url_for_ipv6() -> None:
    info = InstanceInfo(pid=1, port=80, version="1", started_at=NOW, host="::1")
    assert info.url == "http://[::1]:80/"


def test_windows_consoles_are_told_to_stay_open(settings: Settings) -> None:
    _code, said, _ = run_launch(settings, os_name="windows")
    assert KEEP_OPEN in said

    _code, said, _ = run_launch(settings, os_name="windows", options=LaunchOptions(gui=True))
    assert KEEP_OPEN not in said
    _code, said, _ = run_launch(settings, os_name="linux")
    assert KEEP_OPEN not in said


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_probe_health_without_a_server() -> None:
    from openbooktranslation.server.serve import bind_socket

    sock = bind_socket("127.0.0.1", 0)  # a port nobody listens on
    try:
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/"
        assert instance.probe_health(url, 1.0) is False
    finally:
        sock.close()


# ---------------------------------------------------------------- the update check on launch


def enable_updates(data_dir: Path, last_check: datetime | None = None) -> None:
    text = "updates:\n  auto: true\n"
    if last_check is not None:
        text += f"  last_check: '{last_check.isoformat()}'\n"
    (data_dir / "settings.yaml").write_text(text, encoding="utf-8")


def uv_tool_install(data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    uv = tmp_path / "bin" / "uv"
    uv.parent.mkdir(parents=True, exist_ok=True)
    uv.write_text("", encoding="utf-8")
    info = updates.InstallInfo(method="uv-tool", uv_path=str(uv), installed_at=NOW)
    updates.write_install_info(data_dir, info)
    monkeypatch.setattr(updates, "detect_install_method", lambda _data_dir: "uv-tool")
    return uv


def test_with_updates_on_a_newer_version_is_installed_before_the_start(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    enable_updates(data_dir, last_check=NOW - timedelta(days=2))
    uv = uv_tool_install(data_dir, tmp_path, monkeypatch)
    recorder = Recorder(latest="99.0.0")
    spawned: list[list[str]] = []
    serve = FakeServe()
    obt = desktop.Launcher(tmp_path / "bin" / "obt")

    code, said, _opened = run_launch(
        load_settings(data_dir),
        serve=serve,
        recorder=recorder,
        spawn=lambda command: spawned.append(list(command)),
        find=lambda: obt,
    )

    assert code == 0
    assert serve.calls == []  # it exits, so the helper can replace the files
    assert len(recorder.requests) == 1
    (command,) = spawned
    assert command[3] == "upgrade"
    assert command[command.index("--uv") + 1] == str(uv)
    assert command[command.index("--") + 1 :] == [str(obt.path), "launch"]
    assert "Updating OpenBookTranslation to 99.0.0" in said[0]
    assert load_settings(data_dir).updates.last_check == NOW


def test_with_updates_on_other_installs_start_and_show_the_version(data_dir: Path) -> None:
    enable_updates(data_dir)
    serve = FakeServe()

    run_launch(load_settings(data_dir), serve=serve, recorder=Recorder(latest="99.0.0"))

    (config,) = serve.calls
    assert config.options.latest_version == "99.0.0"


def test_an_update_needs_the_launcher(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    enable_updates(data_dir)
    uv_tool_install(data_dir, tmp_path, monkeypatch)
    serve = FakeServe()

    def missing() -> desktop.Launcher:
        raise desktop.LauncherNotFound("no obt")

    run_launch(load_settings(data_dir), serve=serve, find=missing)

    assert len(serve.calls) == 1  # started normally


def test_the_check_runs_at_most_once_a_day(data_dir: Path) -> None:
    enable_updates(data_dir, last_check=NOW - timedelta(hours=3))
    recorder = Recorder()

    run_launch(load_settings(data_dir), recorder=recorder)

    assert recorder.requests == []


def test_after_an_update_the_outcome_reaches_the_app_and_nothing_is_checked(
    data_dir: Path,
) -> None:
    enable_updates(data_dir)
    settings = load_settings(data_dir)
    report = updates.result_path(settings.run_dir)
    report.parent.mkdir(parents=True)
    report.write_text(
        json.dumps({"ok": True, "from": "0.1.0", "to": "0.2.0", "at": NOW.isoformat()}), "utf-8"
    )
    recorder = Recorder()
    serve = FakeServe()

    run_launch(settings, serve=serve, recorder=recorder, options=LaunchOptions(after_update=True))

    (config,) = serve.calls
    outcome = config.options.after_update
    assert outcome is not None
    assert (outcome.ok, outcome.new_version) == (True, "0.2.0")
    assert not report.exists()
    assert recorder.requests == []


# ---------------------------------------------------------------- no silent network


@pytest.mark.parametrize("auto", [None, False])
async def test_no_request_to_pypi_without_consent(
    data_dir: Path, auto: bool | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``obt launch`` plus a tour of the API makes no request to PyPI when the user has not
    said yes (ADR 0011). The recorder stands in for PyPI; pytest-socket blocks any real
    connection on top."""
    if auto is not None:
        (data_dir / "settings.yaml").write_text(f"updates:\n  auto: {str(auto).lower()}\n", "utf-8")
    recorder = Recorder()
    monkeypatch.setattr(updates, "make_client", recorder.client)
    serve = FakeServe()
    settings = load_settings(data_dir)

    # In a thread, as from the command line (the launcher runs its check with asyncio.run).
    code, _said, _opened = await asyncio.to_thread(
        run_launch, settings, serve=serve, recorder=recorder
    )

    assert code == 0
    (config,) = serve.calls
    app_ = create_app(settings, options=config.options)
    transport = httpx.ASGITransport(app=app_)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
        for path in (
            "/api/health",
            "/api/settings",
            "/api/system/update",
            "/api/projects",
            "/api/engines",
            "/api/presets",
            "/api/schema/pipeline",
            "/",
        ):
            response = await client.get(path)
            assert response.status_code == 200, path
        assert (await client.get("/api/system/update")).json()["checked"] is False
    assert recorder.requests == []


async def test_the_recorder_sees_a_consented_check(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same tour with ``updates.auto: true``: the launcher asks once, the API not again
    within 24 hours (so the recorder above would have seen a request)."""
    enable_updates(data_dir)
    recorder = Recorder(latest="0.0.1")
    monkeypatch.setattr(updates, "make_client", recorder.client)
    serve = FakeServe()

    # The API compares with the real clock, so the launcher must check at the real time too.
    def now() -> datetime:
        return datetime.now(UTC)

    await asyncio.to_thread(
        run_launch, load_settings(data_dir), serve=serve, recorder=recorder, clock=now
    )
    assert len(recorder.requests) == 1

    app_ = create_app(load_settings(data_dir), options=serve.calls[0].options)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_), base_url="http://127.0.0.1:8000"
    ) as client:
        assert (await client.get("/api/system/update")).json()["checked"] is False
    assert len(recorder.requests) == 1


# ---------------------------------------------------------------- the CLI


runner = CliRunner()


def test_obt_launch_cli(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    serve = FakeServe()
    monkeypatch.setattr(serve_module, "serve", serve)

    result = runner.invoke(app, ["--data-dir", str(data_dir), "launch", "--no-browser"])

    assert result.exit_code == 0, result.output
    (config,) = serve.calls
    assert config.open_browser is False
    assert (data_dir / "logs" / "obt.log").is_file()


def test_obt_launch_cli_errors(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def busy(*_args: Any, **_kwargs: Any) -> None:
        raise OSError(98, "Address already in use")

    monkeypatch.setattr(serve_module, "serve", busy)
    result = runner.invoke(app, ["--data-dir", str(data_dir), "launch"])
    assert result.exit_code == 1
    assert "cannot start the server" in result.stderr

    def interrupted(*_args: Any, **_kwargs: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(serve_module, "serve", interrupted)
    result = runner.invoke(app, ["--data-dir", str(data_dir), "launch"])
    assert (result.exit_code, result.stdout.strip()) == (0, "Stopped.")

    monkeypatch.setattr(launcher, "launch", lambda *_a, **_k: 1)
    result = runner.invoke(app, ["--data-dir", str(data_dir), "launch"])
    assert result.exit_code == 1


def test_launch_gui_runs_launch_without_streams(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    from openbooktranslation import cli

    calls: list[tuple[list[str], str]] = []
    monkeypatch.setattr(cli, "app", lambda args, prog_name: calls.append((args, prog_name)))
    monkeypatch.setattr(cli, "_relaunch_windowless", lambda _argv: False)  # not on Windows
    monkeypatch.setattr(sys, "argv", ["obt-app", "--after-update"])
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    cli.launch_gui()

    assert calls == [(["launch", "--after-update"], "obt-app")]
    assert sys.stdout is not None
    assert sys.stderr is not None
    sys.stdout.close()
    sys.stderr.close()


def test_launch_gui_hands_over_to_the_windowless_child(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    from openbooktranslation import cli

    relaunched: list[list[str]] = []
    calls: list[object] = []
    monkeypatch.setattr(cli, "app", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(cli, "_relaunch_windowless", lambda argv: relaunched.append(argv) or True)
    monkeypatch.setattr(sys, "argv", ["obt-app", "--after-update"])

    cli.launch_gui()

    assert relaunched == [["--after-update"]]
    assert calls == []  # this process does not serve


class SpawnRecorder:
    def __init__(self, error: OSError | None = None) -> None:
        self.error = error
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, args: list[str], **kwargs: object) -> object:
        self.calls.append((args, kwargs))
        if self.error is not None:
            raise self.error
        return object()


def test_relaunch_windowless_starts_a_hidden_console_child(tmp_path: Path) -> None:
    import subprocess

    from openbooktranslation.cli import CREATE_NO_WINDOW, _relaunch_windowless

    python = tmp_path / "python.exe"
    python.write_bytes(b"")
    spawn = SpawnRecorder()

    started = _relaunch_windowless(
        ["--after-update"],
        platform="win32",
        executable=str(tmp_path / "pythonw.exe"),
        spawn=spawn,
    )

    assert started is True
    [(args, kwargs)] = spawn.calls
    assert args == [
        str(python),
        "-I",
        "-m",
        "openbooktranslation",
        "launch",
        "--windowless",
        "--after-update",
    ]
    assert kwargs["creationflags"] == CREATE_NO_WINDOW == 0x08000000
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["stdout"] is subprocess.DEVNULL
    assert kwargs["stderr"] is subprocess.DEVNULL


def test_relaunch_windowless_only_on_windows(tmp_path: Path) -> None:
    from openbooktranslation.cli import _relaunch_windowless

    (tmp_path / "python.exe").write_bytes(b"")
    spawn = SpawnRecorder()
    for platform in ("linux", "darwin"):
        started = _relaunch_windowless(
            [], platform=platform, executable=str(tmp_path / "pythonw.exe"), spawn=spawn
        )
        assert started is False
    assert spawn.calls == []


def test_relaunch_windowless_falls_back_without_a_console_python(tmp_path: Path) -> None:
    from openbooktranslation.cli import _relaunch_windowless

    spawn = SpawnRecorder()
    started = _relaunch_windowless(
        [], platform="win32", executable=str(tmp_path / "pythonw.exe"), spawn=spawn
    )
    assert started is False
    assert spawn.calls == []


def test_relaunch_windowless_falls_back_when_the_child_cannot_start(tmp_path: Path) -> None:
    from openbooktranslation.cli import _relaunch_windowless

    (tmp_path / "python.exe").write_bytes(b"")
    spawn = SpawnRecorder(OSError("denied"))
    started = _relaunch_windowless(
        [], platform="win32", executable=str(tmp_path / "pythonw.exe"), spawn=spawn
    )
    assert started is False
    assert len(spawn.calls) == 1


def test_launch_windowless_is_the_gui_launch(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path
) -> None:
    seen: list[LaunchOptions] = []

    def fake_launch(_settings: Settings, options: LaunchOptions, **_kwargs: object) -> int:
        seen.append(options)
        return 0

    monkeypatch.setattr(launcher, "launch", fake_launch)
    plain = runner.invoke(app, ["--data-dir", str(data_dir), "launch", "--no-browser"])
    hidden = runner.invoke(app, ["--data-dir", str(data_dir), "launch", "--windowless"])

    assert plain.exit_code == 0, plain.output
    assert hidden.exit_code == 0, hidden.output
    assert [options.gui for options in seen] == [False, True]


# ---------------------------------------------------------------- the real thing


@pytest.mark.slow
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_launch_serves_reuses_and_quits(settings: Settings) -> None:
    """A real launch on a free port: the instance file appears and answers, a second launch
    reuses it, ``POST /api/system/quit`` stops the server and the file goes away."""
    ready = threading.Event()
    said: list[str] = []

    def announce(text: str) -> None:
        said.append(text)
        if "running at" in text:
            ready.set()

    thread = threading.Thread(
        target=launch,
        args=(settings, LaunchOptions(open_browser=False)),
        kwargs={"announce": announce, "client_factory": Recorder().client},
        daemon=True,
    )
    thread.start()
    assert ready.wait(20), said
    path = instance_path(settings.run_dir)
    info = instance.find_running(path)
    assert info is not None
    assert info.pid == os.getpid()

    opened: list[str] = []
    second = launch(settings, LaunchOptions(), announce=said.append, open_url=opened.append)
    assert second == 0
    assert opened == [info.url]

    response = httpx.post(f"{info.url}api/system/quit", timeout=10)
    assert response.status_code == 202
    assert response.json() == {"status": "stopping"}
    thread.join(20)
    assert not thread.is_alive()
    assert not path.exists()


def test_launch_module_uses_serve_from_the_module(settings: Settings) -> None:
    assert launcher.serve_module is serve_module
    assert serve_module.ServeConfig is ServeConfig


# ---------------------------------------------------------------- the app window (ADR 0018)


BROWSER = Path("/opt/browsers/José Chrome/chrome")


class OpeningServe(FakeServe):
    """A ``serve`` stand-in that also opens the UI, as the real one does once it answers."""

    def __call__(self, settings: Settings, config: ServeConfig, **kwargs: Any) -> None:
        super().__call__(settings, config, **kwargs)
        if config.open_browser:
            kwargs["open_url"](f"http://127.0.0.1:{self.port}/")


class FakeWindow:
    def __init__(self, code: int = 0) -> None:
        self.waited = False
        self.code = code

    def wait(self) -> int:
        self.waited = True
        return self.code


class Windows:
    """Records the app windows started and the windows watched."""

    def __init__(self, error: OSError | None = None) -> None:
        self.error = error
        self.commands: list[list[str]] = []
        self.started: list[FakeWindow] = []
        self.watched: list[tuple[FakeWindow, str]] = []

    def spawn(self, command: Any) -> FakeWindow:
        self.commands.append(list(command))
        if self.error is not None:
            raise self.error
        window = FakeWindow()
        self.started.append(window)
        return window

    def watch(self, window: Any, url: str) -> None:
        self.watched.append((window, url))


def run_app_launch(
    settings: Settings,
    windows: Windows,
    *,
    browser: Path | None = BROWSER,
    options: LaunchOptions | None = None,
    serve: FakeServe | None = None,
    **kwargs: Any,
) -> tuple[int, list[str], list[str]]:
    return run_launch(
        settings,
        options=options or LaunchOptions(window="app"),
        serve=serve if serve is not None else OpeningServe(port=8124),
        find_browser=lambda: browser,
        spawn_window=windows.spawn,
        watch=windows.watch,
        **kwargs,
    )


def test_the_app_opens_in_its_own_window_and_is_watched(settings: Settings) -> None:
    windows = Windows()
    serve = OpeningServe(port=8124)

    code, _said, opened = run_app_launch(settings, windows, serve=serve)

    assert code == 0
    assert opened == []  # no browser tab
    (command,) = windows.commands
    assert command == appwindow.app_window_command(
        BROWSER, "http://127.0.0.1:8124/", settings.data_dir / "app-window"
    )
    assert windows.watched == [(windows.started[0], "http://127.0.0.1:8124/")]
    (config,) = serve.calls
    assert config.options.app_window is True


def test_without_a_chromium_browser_a_tab_opens(settings: Settings) -> None:
    windows = Windows()
    serve = OpeningServe(port=8124)

    _code, _said, opened = run_app_launch(settings, windows, browser=None, serve=serve)

    assert opened == ["http://127.0.0.1:8124/"]
    assert windows.commands == []
    assert windows.watched == []
    assert serve.calls[0].options.app_window is False


def test_a_browser_that_cannot_start_falls_back_to_a_tab(settings: Settings) -> None:
    windows = Windows(error=PermissionError("denied"))

    _code, _said, opened = run_app_launch(settings, windows)

    assert len(windows.commands) == 1
    assert opened == ["http://127.0.0.1:8124/"]
    assert windows.watched == []


@pytest.mark.parametrize(
    "options",
    [LaunchOptions(window="browser"), LaunchOptions(window="app", open_browser=False)],
    ids=["browser-mode", "no-browser"],
)
def test_no_window_is_looked_for(settings: Settings, options: LaunchOptions) -> None:
    looked: list[bool] = []
    windows = Windows()
    serve = OpeningServe(port=8124)

    run_launch(
        settings,
        options=options,
        serve=serve,
        find_browser=lambda: looked.append(True) or BROWSER,
        spawn_window=windows.spawn,
        watch=windows.watch,
    )

    assert looked == []
    assert windows.commands == []
    assert serve.calls[0].options.app_window is False


def test_a_running_app_opens_another_window_without_a_watch(settings: Settings) -> None:
    write_instance(settings, port=8123)
    windows = Windows()
    serve = OpeningServe()

    code, _said, opened = run_app_launch(
        settings, windows, serve=serve, alive=lambda _p: True, probe=lambda _u, _t: True
    )

    assert code == 0
    assert serve.calls == []
    assert opened == []
    assert [c[1] for c in windows.commands] == ["--app=http://127.0.0.1:8123/"]
    assert windows.watched == []  # the launcher that started the server watches


def test_closing_the_window_stops_the_app() -> None:
    clock = iter([100.0, 160.0])  # opened, then closed a minute later
    asked: list[str] = []
    window = FakeWindow()

    stopped = launcher.watch_window(
        window,
        "http://127.0.0.1:8124/",
        quit_app=lambda url: asked.append(url) or True,
        monotonic=lambda: next(clock),
    )

    assert stopped is True
    assert window.waited
    assert asked == ["http://127.0.0.1:8124/"]


def test_a_window_handed_to_an_unknown_browser_keeps_the_app() -> None:
    clock = iter([100.0, 100.5])  # the process ended at once
    asked: list[str] = []

    stopped = launcher.watch_window(
        FakeWindow(),
        "http://127.0.0.1:8124/",
        quit_app=lambda url: asked.append(url) or True,
        monotonic=lambda: next(clock),
    )

    assert stopped is False
    assert asked == []


def test_a_window_that_failed_at_once_opens_a_tab() -> None:
    clock = iter([100.0, 100.2])  # the browser gave up at once (no display, a broken profile)
    asked: list[str] = []
    tabs: list[str] = []

    stopped = launcher.watch_window(
        FakeWindow(code=1),
        "http://127.0.0.1:8124/",
        owner=lambda: 4321,
        alive=lambda _pid: True,
        quit_app=lambda url: asked.append(url) or True,
        fallback=tabs.append,
        monotonic=lambda: next(clock),
    )

    assert (stopped, asked, tabs) == (False, [], ["http://127.0.0.1:8124/"])


def test_a_window_closed_after_a_while_with_an_error_still_stops_the_app() -> None:
    clock = iter([100.0, 400.0])
    asked: list[str] = []
    tabs: list[str] = []

    stopped = launcher.watch_window(
        FakeWindow(code=137),
        "http://127.0.0.1:8124/",
        quit_app=lambda url: asked.append(url) or True,
        fallback=tabs.append,
        monotonic=lambda: next(clock),
    )

    assert (stopped, tabs) == (True, [])


def test_a_window_handed_to_a_dead_browser_keeps_the_app() -> None:
    clock = iter([100.0, 100.5])
    asked: list[str] = []

    stopped = launcher.watch_window(
        FakeWindow(),
        "http://127.0.0.1:8124/",
        owner=lambda: 4321,
        alive=lambda _pid: False,
        quit_app=lambda url: asked.append(url) or True,
        monotonic=lambda: next(clock),
    )

    assert (stopped, asked) == (False, [])


def test_a_window_handed_to_a_running_browser_waits_for_it() -> None:
    """After an update (or with a window left open), the browser already using the app's
    profile shows the new window: the app stops when that browser ends."""
    clock = iter([100.0, 100.5])
    checks = iter([True, True, True, False])  # the handoff check, then two polls, then gone
    slept: list[float] = []
    asked: list[str] = []

    stopped = launcher.watch_window(
        FakeWindow(),
        "http://127.0.0.1:8124/",
        owner=lambda: 4321,
        alive=lambda pid: pid == 4321 and next(checks),
        quit_app=lambda url: asked.append(url) or True,
        monotonic=lambda: next(clock),
        sleep=slept.append,
        poll_seconds=0.5,
    )

    assert stopped is True
    assert slept == [0.5, 0.5]
    assert asked == ["http://127.0.0.1:8124/"]


def test_the_default_watch_follows_the_profile(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    owners: list[Path] = []
    watched: list[tuple[object, str, int | None]] = []

    def owner_pid(profile: Path) -> int | None:
        owners.append(profile)
        return 77

    def fake_watch(window: object, url: str, *, owner: Any, alive: Any, fallback: Any) -> bool:
        watched.append((window, url, owner()))
        fallback("tab")
        return True

    monkeypatch.setattr(appwindow, "profile_owner_pid", owner_pid)
    monkeypatch.setattr(launcher, "watch_window", fake_watch)
    windows = Windows()

    _code, _said, opened = run_launch(
        settings,
        options=LaunchOptions(window="app"),
        serve=OpeningServe(port=8124),
        find_browser=lambda: BROWSER,
        spawn_window=windows.spawn,
    )

    assert watched == [(windows.started[0], "http://127.0.0.1:8124/", 77)]
    assert opened == ["tab"]  # the fallback is the launcher's own browser opener
    assert owners == [settings.data_dir / "app-window"]


@pytest.mark.parametrize(
    ("args", "setting", "expected"),
    [
        ([], None, "app"),
        ([], "browser", "browser"),
        (["--browser"], "app", "browser"),
    ],
)
def test_obt_launch_window_mode(
    monkeypatch: pytest.MonkeyPatch,
    data_dir: Path,
    args: list[str],
    setting: str | None,
    expected: str,
) -> None:
    if setting is not None:
        (data_dir / "settings.yaml").write_text(f"window: {setting}\n", encoding="utf-8")
    seen: list[LaunchOptions] = []

    def fake_launch(_settings: Settings, options: LaunchOptions, **_kwargs: object) -> int:
        seen.append(options)
        return 0

    monkeypatch.setattr(launcher, "launch", fake_launch)
    result = runner.invoke(app, ["--data-dir", str(data_dir), "launch", *args])

    assert result.exit_code == 0, result.output
    assert [options.window for options in seen] == [expected]


@pytest.mark.slow
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in browser is a shell script")
def test_closing_the_real_window_stops_the_real_server(settings: Settings, tmp_path: Path) -> None:
    """A real launch whose "browser" is a script that records its arguments and exits after a
    moment, as if the user closed the window: the server stops by itself."""
    record = tmp_path / "args.txt"
    browser = tmp_path / "fake browser"
    browser.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$@" > "{record}"\nsleep 0.5\n', encoding="utf-8"
    )
    browser.chmod(0o755)
    said: list[str] = []
    thread = threading.Thread(
        target=launch,
        args=(settings, LaunchOptions(window="app")),
        kwargs={
            "announce": said.append,
            "client_factory": Recorder().client,
            "find_browser": lambda: browser,
            "watch": functools.partial(launcher.watch_window, handoff_seconds=0.1),
        },
        daemon=True,
    )
    thread.start()
    thread.join(30)

    assert not thread.is_alive(), said
    assert not instance_path(settings.run_dir).exists()
    args = record.read_text(encoding="utf-8").splitlines()
    assert args[0].startswith("--app=http://127.0.0.1:")
    assert f"--user-data-dir={settings.data_dir / 'app-window'}" in args
