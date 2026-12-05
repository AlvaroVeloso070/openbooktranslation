"""The clean-venv smoke test (scripts/wheel_smoke.py), driven against a fake `obt`.

CI runs the real thing on the built wheel (`python scripts/wheel_smoke.py dist/`), on Linux and
Windows. Here a small fake `obt` script stands in for the installed package, so the checks run
offline and fast. The fake is a POSIX script (a shebang line), so the tests that start it are
skipped on Windows; the pure helpers run everywhere.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest
import wheel_smoke
from wheel_smoke import (
    HttpResponse,
    SmokeTestError,
    check_health,
    check_pdf,
    check_ui,
    check_version_output,
    find_wheel,
    main,
    parse_serve_url,
    serve_and_check,
    smoke_test,
    translate_to_pdf,
    venv_executable,
)

needs_posix = pytest.mark.skipif(
    os.name == "nt",
    reason="the fake obt is a POSIX script; Windows CI smoke-tests the real wheel instead",
)

FAKE_OBT = """
import http.server, json, os, signal, sys

MODE = os.environ.get("FAKE_MODE", "ok")
VERSION = "1.0.0"
INDEX = (b'<!doctype html><html><head>'
         b'<script type="module" src="/_app/immutable/entry/start.abc.js"></script></head></html>')

if sys.argv[1:] == ["--version"]:
    print(f"obt {VERSION}")
    sys.exit(0)
if sys.argv[1:2] == ["doctor"]:
    print("Engines:")
    print("  fake (Fake (testing)): " + ("error" if MODE == "doctor-error" else "ok"))
    sys.exit(0)
if sys.argv[1:2] == ["translate"]:
    out = sys.argv[sys.argv.index("--out") + 1]
    assert sys.argv[sys.argv.index("--format") + 1] == "pdf"
    if MODE != "no-pdf":
        with open(out, "wb") as handle:
            handle.write(b"PK not a pdf" if MODE == "not-pdf" else b"%PDF-1.7 fake")
    print(f"Wrote {out}")
    sys.exit(0)
if MODE == "exit-early":
    print("Error: address in use", flush=True)
    sys.exit(1)


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/health":
            version = "2.0.0" if MODE == "wrong-version" else VERSION
            self.reply(200, "application/json",
                       json.dumps({"status": "ok", "version": version,
                                   "engine_override": "fake"}).encode())
        elif self.path == "/" and MODE == "ui-not-built":
            self.reply(200, "application/json", b'{"message": "The web UI is not built."}')
        elif self.path == "/":
            self.reply(200, "text/html; charset=utf-8", INDEX)
        elif self.path == "/_app/immutable/entry/start.abc.js" and MODE != "missing-asset":
            self.reply(200, "text/javascript", b"export {}")
        else:
            self.reply(404, "application/json", b"{}")

    def reply(self, status, ctype, body):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
port = server.server_address[1]
print(f"OpenBookTranslation is running at http://127.0.0.1:{port}/ (press Ctrl-C to stop)",
      flush=True)
if MODE == "ignore-sigint":
    signal.signal(signal.SIGINT, signal.SIG_IGN)
try:
    server.serve_forever()
except KeyboardInterrupt:
    print("Stopped.", flush=True)
    sys.exit(3 if MODE == "bad-exit" else 0)
"""


@pytest.fixture
def fake_obt(tmp_path: Path) -> Path:
    path = tmp_path / "obt"
    path.write_text(f"#!{sys.executable}\n{FAKE_OBT}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def env_with(mode: str) -> dict[str, str]:
    return {**os.environ, "FAKE_MODE": mode}


# ---------------------------------------------------------------- pure helpers


def test_find_wheel_accepts_a_file_or_a_folder_with_one_wheel(tmp_path: Path) -> None:
    wheel = tmp_path / "pkg-1.0-py3-none-any.whl"
    wheel.write_bytes(b"")
    (tmp_path / "pkg-1.0.tar.gz").write_bytes(b"")

    assert find_wheel(wheel) == wheel
    assert find_wheel(tmp_path) == wheel


def test_find_wheel_refuses_zero_or_several_wheels(tmp_path: Path) -> None:
    with pytest.raises(SmokeTestError, match="found 0"):
        find_wheel(tmp_path)
    (tmp_path / "a.whl").write_bytes(b"")
    (tmp_path / "b.whl").write_bytes(b"")
    with pytest.raises(SmokeTestError, match="found 2"):
        find_wheel(tmp_path)


def test_venv_executable_is_in_bin_on_posix(tmp_path: Path) -> None:
    assert venv_executable(tmp_path, "obt", windows=False) == tmp_path / "bin" / "obt"


def test_venv_executable_is_an_exe_in_scripts_on_windows(tmp_path: Path) -> None:
    assert venv_executable(tmp_path, "obt", windows=True) == tmp_path / "Scripts" / "obt.exe"


def test_venv_executable_defaults_to_this_platform(tmp_path: Path) -> None:
    expected = venv_executable(tmp_path, "python", windows=os.name == "nt")
    assert venv_executable(tmp_path, "python") == expected


def test_check_version_output() -> None:
    assert check_version_output("obt 0.1.0\n", None) == "0.1.0"
    assert check_version_output("obt 0.1.0\n", "0.1.0") == "0.1.0"
    with pytest.raises(SmokeTestError, match=r"says 0\.1\.0, expected 0\.2\.0"):
        check_version_output("obt 0.1.0", "0.2.0")
    with pytest.raises(SmokeTestError, match="unexpected"):
        check_version_output("Error: no such option", None)


def test_parse_serve_url() -> None:
    line = "OpenBookTranslation is running at http://127.0.0.1:41234/ (press Ctrl-C to stop)\n"
    assert parse_serve_url(line) == "http://127.0.0.1:41234"
    assert parse_serve_url("INFO uvicorn.error: Started server process") is None


def test_check_health() -> None:
    ok = HttpResponse(200, "application/json", b'{"version": "1.0", "engine_override": "fake"}')
    check_health(ok, "1.0")
    with pytest.raises(SmokeTestError, match="returned 500"):
        check_health(HttpResponse(500, "application/json", b"{}"), "1.0")
    with pytest.raises(SmokeTestError, match=r"version '1\.0', not 2\.0"):
        check_health(ok, "2.0")
    no_override = HttpResponse(200, "application/json", b'{"version": "1.0"}')
    with pytest.raises(SmokeTestError, match="engine_override None"):
        check_health(no_override, "1.0")


def test_check_ui() -> None:
    html = b'<html><script src="./_app/immutable/entry/app.1.js"></script></html>'
    assert check_ui(HttpResponse(200, "text/html", html)) == "_app/immutable/entry/app.1.js"
    with pytest.raises(SmokeTestError, match="returned 404"):
        check_ui(HttpResponse(404, "text/html", html))
    with pytest.raises(SmokeTestError, match="is the built UI missing"):
        check_ui(HttpResponse(200, "application/json", b'{"message": "not built"}'))
    with pytest.raises(SmokeTestError, match="did not return the built UI"):
        check_ui(HttpResponse(200, "text/html", b"<html>hello</html>"))


def test_clean_env_drops_obt_settings_and_virtualenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OBT_PORT", "1")
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere")

    env = wheel_smoke.clean_env(tmp_path)

    assert env["OBT_DATA_DIR"] == str(tmp_path)
    assert "OBT_PORT" not in env
    assert "VIRTUAL_ENV" not in env


# ---------------------------------------------------------------- against a fake obt


@needs_posix
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_serve_and_check_passes_on_a_working_server(fake_obt: Path) -> None:
    serve_and_check(fake_obt, "1.0.0", env_with("ok"))


@needs_posix
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
@pytest.mark.parametrize(
    ("mode", "error"),
    [
        ("ui-not-built", "is the built UI missing"),
        ("wrong-version", "reports version '2.0.0', not 1.0.0"),
        ("missing-asset", "_app/immutable/entry/start.abc.js returned 404"),
        ("exit-early", "exited early with 1"),
        ("bad-exit", "exited with 3 after Ctrl-C"),
    ],
)
def test_serve_and_check_fails_on_a_broken_server(fake_obt: Path, mode: str, error: str) -> None:
    with pytest.raises(SmokeTestError, match=error):
        serve_and_check(fake_obt, "1.0.0", env_with(mode))


@needs_posix
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_a_server_that_ignores_ctrl_c_is_killed_and_fails(
    fake_obt: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wheel_smoke, "STOP_TIMEOUT_SECONDS", 0.5)

    with pytest.raises(SmokeTestError, match="did not stop on Ctrl-C"):
        serve_and_check(fake_obt, "1.0.0", env_with("ignore-sigint"))


@needs_posix
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_smoke_test_runs_every_step(
    fake_obt: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installed: list[Path] = []

    def fake_install(wheel: Path, workdir: Path, python: str | None, env: dict[str, str]) -> Path:
        installed.append(wheel)
        assert workdir.is_dir()
        assert env["OBT_DATA_DIR"] == str(workdir / "data")
        return fake_obt

    monkeypatch.setattr(wheel_smoke, "install", fake_install)
    monkeypatch.setenv("FAKE_MODE", "ok")
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    wheel = tmp_path / "pkg.whl"
    wheel.write_bytes(b"")

    assert main([str(wheel), "--expect-version", "1.0.0"]) == 0
    assert installed == [wheel]
    assert not list(tmp_path.glob("obt-wheel-smoke-*"))  # cleaned up


@needs_posix
def test_smoke_test_fails_when_the_fake_engine_is_not_ok(
    fake_obt: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wheel_smoke, "install", lambda *_args: fake_obt)
    monkeypatch.setenv("FAKE_MODE", "doctor-error")

    with pytest.raises(SmokeTestError, match="did not report the fake engine ok"):
        smoke_test(Path("pkg.whl"), expect_version=None, python=None, keep=False)


def test_check_pdf(tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    with pytest.raises(SmokeTestError, match=r"did not write book\.pdf"):
        check_pdf(pdf)
    pdf.write_bytes(b"PK\x03\x04")
    with pytest.raises(SmokeTestError, match=r"book\.pdf is not a PDF"):
        check_pdf(pdf)
    pdf.write_bytes(b"%PDF-1.7\n")
    check_pdf(pdf)


@needs_posix
@pytest.mark.parametrize(
    ("mode", "error"), [("no-pdf", "did not write book.pdf"), ("not-pdf", "is not a PDF")]
)
def test_smoke_test_fails_without_a_pdf(
    fake_obt: Path, monkeypatch: pytest.MonkeyPatch, mode: str, error: str
) -> None:
    monkeypatch.setattr(wheel_smoke, "install", lambda *_args: fake_obt)
    monkeypatch.setenv("FAKE_MODE", mode)

    with pytest.raises(SmokeTestError, match=error):
        smoke_test(Path("pkg.whl"), expect_version=None, python=None, keep=False)


@needs_posix
def test_translate_to_pdf_writes_a_small_book(
    fake_obt: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    translate_to_pdf(fake_obt, tmp_path, env_with("ok"))

    assert (tmp_path / "book.md").read_text(encoding="utf-8").startswith("# One")
    assert "Wrote book.pdf" in capsys.readouterr().out


@needs_posix
def test_main_reports_a_failure(
    tmp_path: Path,
    fake_obt: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(wheel_smoke, "install", lambda *_args: fake_obt)
    wheel = tmp_path / "pkg.whl"
    wheel.write_bytes(b"")

    assert main([str(wheel), "--expect-version", "0.9.0"]) == 1
    assert "FAIL `obt --version` says 1.0.0, expected 0.9.0" in capsys.readouterr().err
