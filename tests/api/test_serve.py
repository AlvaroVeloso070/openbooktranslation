"""``obt serve``: bind address rules, options, browser opening; a real subprocess smoke test."""

from __future__ import annotations

import errno
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from typer.testing import CliRunner

from openbooktranslation.cli import app
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.server import serve as serve_module
from openbooktranslation.server.fake_script import FAKE_SCRIPT_ENV
from openbooktranslation.server.serve import (
    SO_EXCLUSIVEADDRUSE,
    RemoteBindRefused,
    ServeConfig,
    _Server,  # pyright: ignore[reportPrivateUsage]
    address_option,
    bind_socket,
    check_bind_host,
    ctrl_break_as_ctrl_c,
    url_for,
)
from openbooktranslation.settings import Settings

runner = CliRunner()


class FakeSocket:
    def __init__(self, host: str, port: int) -> None:
        self.address = (host, port or 54321)
        self.closed = False

    def getsockname(self) -> tuple[str, int]:
        return self.address

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Run ``serve`` without a socket or uvicorn: records what would have been served."""
    record: dict[str, Any] = {"opened": []}

    def fake_bind(host: str, port: int) -> FakeSocket:
        record["bind"] = (host, port)
        record["socket"] = FakeSocket(host, port)
        return record["socket"]

    def fake_run(server: uvicorn.Server, sock: FakeSocket) -> None:
        record["server"] = server
        record["app"] = server.config.app
        # Pretend uvicorn started: the startup hook announces and opens the browser.
        server.started = True
        server._on_started()  # type: ignore[attr-defined]

    original = serve_module.serve

    def patched(settings: Settings, config: ServeConfig, **kwargs: Any) -> None:
        record["settings"] = settings
        record["config"] = config
        kwargs.setdefault("open_url", lambda url: record["opened"].append(url))
        original(settings, config, runner=fake_run, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(serve_module, "bind_socket", fake_bind)
    monkeypatch.setattr(serve_module, "serve", patched)
    monkeypatch.setattr(serve_module.threading, "Thread", _InlineThread)
    return record


class _InlineThread:
    def __init__(self, target: Any, args: tuple[Any, ...], daemon: bool) -> None:
        self.target, self.args = target, args

    def start(self) -> None:
        self.target(*self.args)


def test_serve_binds_loopback_by_default(data_dir: Path, served: dict[str, Any]) -> None:
    result = runner.invoke(app, ["--data-dir", str(data_dir), "serve"])

    assert result.exit_code == 0, result.output
    assert served["bind"] == ("127.0.0.1", 0)
    assert "running at http://127.0.0.1:54321/" in result.stdout
    assert served["opened"] == ["http://127.0.0.1:54321/"]
    assert served["socket"].closed
    config = served["server"].config
    assert config.log_config is None
    assert config.server_header is False
    assert (data_dir / "logs" / "obt.log").is_file()  # configure_logging was called


def test_serve_takes_the_address_from_settings(data_dir: Path, served: dict[str, Any]) -> None:
    (data_dir / "settings.yaml").write_text("port: 8765\nhost: localhost\n", encoding="utf-8")

    result = runner.invoke(app, ["--data-dir", str(data_dir), "serve", "--no-browser"])

    assert result.exit_code == 0, result.output
    assert served["bind"] == ("localhost", 8765)
    assert served["opened"] == []


def test_serve_options_reach_the_app(data_dir: Path, served: dict[str, Any]) -> None:
    result = runner.invoke(
        app,
        [
            "--data-dir",
            str(data_dir),
            "serve",
            "--port",
            "9000",
            "--no-browser",
            "--engine-override",
            "fake",
            "--auto-resume",
        ],
    )

    assert result.exit_code == 0, result.output
    assert served["bind"] == ("127.0.0.1", 9000)
    state = served["app"].state.obt
    assert state.options.engine_override == "fake"
    assert state.manager.auto_resume is True


def test_a_remote_bind_without_the_flag_is_an_error(data_dir: Path, served: dict[str, Any]) -> None:
    result = runner.invoke(app, ["--data-dir", str(data_dir), "serve", "--host", "0.0.0.0"])  # noqa: S104 - refused on purpose

    assert result.exit_code == 2
    assert "refusing to listen on 0.0.0.0" in result.stderr
    assert "bind" not in served


def test_a_remote_bind_with_the_flag_warns(
    data_dir: Path, served: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    result = runner.invoke(
        app,
        [
            "--data-dir",
            str(data_dir),
            "serve",
            "--host",
            "192.168.1.10",
            "--no-browser",
            "--i-understand-remote-access",
        ],
    )

    assert result.exit_code == 0, result.output
    assert served["bind"] == ("192.168.1.10", 0)
    # The app accepts the bind address as a Host (besides the loopback names).
    assert served["app"].state.obt.settings.host == "192.168.1.10"
    assert any("other machines" in record.message for record in caplog.records)


def test_only_the_fake_engine_can_be_forced(data_dir: Path, served: dict[str, Any]) -> None:
    result = runner.invoke(
        app,
        ["--data-dir", str(data_dir), "serve", "--engine-override", "claude-subscription"],
    )

    assert result.exit_code == 2
    assert "only accepts fake" in result.stderr


def test_a_port_in_use_is_reported(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def busy(_host: str, _port: int) -> socket.socket:
        raise OSError(98, "Address already in use")

    monkeypatch.setattr(serve_module, "bind_socket", busy)

    result = runner.invoke(app, ["--data-dir", str(data_dir), "serve", "--port", "8000"])

    assert result.exit_code == 1
    assert "cannot listen on 127.0.0.1:8000" in result.stderr


def test_bind_host_rules() -> None:
    check_bind_host("127.0.0.1", allow_remote=False)
    check_bind_host("localhost", allow_remote=False)
    check_bind_host("::1", allow_remote=False)
    with pytest.raises(RemoteBindRefused):
        check_bind_host("192.168.1.10", allow_remote=False)
    check_bind_host("192.168.1.10", allow_remote=True)


def test_urls() -> None:
    assert url_for("127.0.0.1", 8000) == "http://127.0.0.1:8000/"
    assert url_for("::1", 8000) == "http://[::1]:8000/"
    assert url_for("0.0.0.0", 8000) == "http://127.0.0.1:8000/"  # noqa: S104 - under test


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_bind_socket_picks_a_free_port() -> None:
    sock = bind_socket("127.0.0.1", 0)
    try:
        assert sock.getsockname()[1] > 0
    finally:
        sock.close()


# ---------------------------------------------------------------- the real thing


@pytest.mark.slow
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_obt_serve_answers_on_an_ephemeral_port(data_dir: Path, tmp_path: Path) -> None:
    """Start ``obt serve`` in a subprocess (loopback only), call ``/api/health``, run a job
    and keep its event stream open, then stop the server with Ctrl-C (SIGINT; on Windows,
    Ctrl-Break to the server's own process group)."""
    script = tmp_path / "fake.json"
    script.write_text(json.dumps({"latency": 60}), encoding="utf-8")  # the job keeps running
    book = tmp_path / "book.md"
    book.write_text("# One\n\nHello there.\n", encoding="utf-8")
    env = {**os.environ, "PYTHONUNBUFFERED": "1", FAKE_SCRIPT_ENV: str(script)}
    command = [
        sys.executable,
        "-m",
        "openbooktranslation",
        "--data-dir",
        str(data_dir),
        "serve",
        "--no-browser",
        "--port",
        "0",
        "--engine-override",
        "fake",
    ]
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    try:
        url = _wait_for_url(process)
        response = httpx.get(f"{url}api/health", timeout=10)
        foreign = httpx.get(f"{url}api/health", headers={"Host": "evil.example"}, timeout=10)
        with httpx.Client(base_url=url, timeout=10) as client:
            files = {"file": ("book.md", book.read_bytes(), "text/markdown")}
            slug = client.post(
                "/api/projects", data={"target_language": "pt-BR"}, files=files
            ).json()["slug"]
            job = client.post(f"/api/projects/{slug}/jobs").json()
            with client.stream("GET", f"/api/projects/{slug}/jobs/{job['id']}/events") as events:
                lines = events.iter_lines()
                first = next(lines)
                process.send_signal(STOP_SIGNAL)
                rest = list(lines)  # the server ends the stream on shutdown
        process.wait(timeout=15)
    finally:
        if process.poll() is None:  # pragma: no cover - only if a step above failed
            process.kill()
            process.wait()
        assert process.stdout is not None
        output = process.stdout.read()
        process.stdout.close()

    assert response.status_code == 200
    assert response.json()["engine_override"] == "fake"
    assert foreign.status_code == 400
    assert first == "retry: 3000"
    assert any(line == "event: snapshot" for line in rest)
    assert process.returncode == 0, output
    assert "Stopped." in output
    assert "Traceback" not in output
    assert "graceful shutdown exceeded" not in output


STOP_SIGNAL = getattr(signal, "CTRL_BREAK_EVENT", signal.SIGINT)


def _wait_for_url(process: subprocess.Popen[str]) -> str:
    assert process.stdout is not None
    lines: list[str] = []
    for line in process.stdout:  # blocks until the server prints its address (or exits)
        lines.append(line)
        match = re.search(r"running at (http://127\.0\.0\.1:\d+/)", line)
        if match:
            return match.group(1)
    raise AssertionError("obt serve exited early:\n" + "".join(lines))


def test_ctrl_c_stops_cleanly(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupted(_settings: Settings, _config: ServeConfig, **_kwargs: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(serve_module, "serve", interrupted)

    result = runner.invoke(app, ["--data-dir", str(data_dir), "serve", "--no-browser"])

    assert result.exit_code == 0
    assert "Stopped." in result.stdout


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
async def test_the_server_reports_start_and_stop(settings: Settings) -> None:
    calls: list[str] = []
    app_ = create_app(settings, options=ServerOptions(static_dir=None))
    config = uvicorn.Config(app_, log_config=None, lifespan="off")
    server: _Server

    def started() -> None:
        calls.append("started")
        server.should_exit = True

    server = _Server(config, started, lambda: calls.append("stopping"))
    sock = bind_socket("127.0.0.1", 0)
    try:
        await server.serve(sockets=[sock])
    finally:
        sock.close()

    assert calls == ["started", "stopping"]


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_binding_a_busy_port_fails_and_closes_the_socket() -> None:
    busy = bind_socket("127.0.0.1", 0)
    busy.listen()
    try:
        # Linux/macOS: "Address already in use"; Windows: WinError 10048 ("Only one usage of
        # each socket address ...") or 10013 ("... forbidden by its access permissions").
        with pytest.raises(OSError, match=r"in use|Only one usage|access permissions") as info:
            bind_socket("127.0.0.1", busy.getsockname()[1])
    finally:
        busy.close()
    # Windows: both sockets use SO_EXCLUSIVEADDRUSE, so the second bind fails too (WSAEADDRINUSE,
    # or WSAEACCES), where SO_REUSEADDR would have let it share the port.
    assert info.value.errno in {errno.EADDRINUSE, getattr(errno, "WSAEACCES", errno.EADDRINUSE)}


def test_a_busy_port_is_never_shared() -> None:
    assert address_option("linux") == (socket.SOL_SOCKET, socket.SO_REUSEADDR)
    assert address_option("darwin") == (socket.SOL_SOCKET, socket.SO_REUSEADDR)
    level, option = address_option("win32")
    assert level == socket.SOL_SOCKET
    assert option == getattr(socket, "SO_EXCLUSIVEADDRUSE", SO_EXCLUSIVEADDRUSE) == -5


@pytest.fixture
def sigbreak(monkeypatch: pytest.MonkeyPatch) -> int:
    """Stand in SIGUSR1 for Windows' SIGBREAK (POSIX has none)."""
    if sys.platform == "win32":
        return signal.SIGBREAK
    monkeypatch.setattr(signal, "SIGBREAK", signal.SIGUSR1, raising=False)
    return signal.SIGUSR1


def test_ctrl_break_raises_keyboard_interrupt_while_serving(sigbreak: int) -> None:
    before = signal.getsignal(sigbreak)

    with ctrl_break_as_ctrl_c():
        assert signal.getsignal(sigbreak) is signal.default_int_handler
        with pytest.raises(KeyboardInterrupt):
            signal.raise_signal(sigbreak)  # what uvicorn does after its graceful shutdown

    assert signal.getsignal(sigbreak) == before


def test_ctrl_break_handler_is_restored_when_serving_ends_with_an_error(sigbreak: int) -> None:
    before = signal.getsignal(sigbreak)

    def serve() -> None:
        with ctrl_break_as_ctrl_c():
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        serve()

    assert signal.getsignal(sigbreak) == before


def test_ctrl_break_handling_is_a_no_op_without_sigbreak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(signal, "SIGBREAK", raising=False)
    handlers = {sig: signal.getsignal(sig) for sig in signal.valid_signals()}
    with ctrl_break_as_ctrl_c():
        assert {sig: signal.getsignal(sig) for sig in signal.valid_signals()} == handlers


def test_ctrl_break_handling_is_a_no_op_off_the_main_thread(sigbreak: int) -> None:
    before = signal.getsignal(sigbreak)
    seen: list[object] = []

    def serve_in_a_thread() -> None:
        with ctrl_break_as_ctrl_c():  # signal.signal() would raise here
            seen.append(signal.getsignal(sigbreak))

    thread = threading.Thread(target=serve_in_a_thread)
    thread.start()
    thread.join()

    assert seen == [before]
