"""Install the built wheel into a fresh virtual environment and smoke-test it.

Usage::

    python scripts/wheel_smoke.py dist/ [--expect-version 0.1.0] [--python 3.12]

Steps (each one fails the run with a clear message):

1. ``uv venv`` + ``uv pip install <wheel>`` into a new temporary folder (dependencies come from
   the package index, as for a user);
2. ``obt --version`` prints ``obt <version>`` (and the expected version, when given);
3. ``obt doctor --engine fake`` succeeds (no real engine is probed);
4. ``obt translate book.md --engine fake --format pdf`` translates a tiny Markdown book and
   writes a PDF (the installed ``typst`` wheel renders it);
5. ``obt serve --no-browser --engine-override fake`` starts; ``GET /api/health`` returns 200
   with the version, ``GET /`` returns the UI's HTML and one of its scripts loads;
6. the server stops on SIGINT (Ctrl-C) with exit code 0. On Windows the server runs in its
   own console process group and gets Ctrl-Break (``CTRL_BREAK_EVENT``) instead, the only
   console signal that can be sent to one process group there.

Only the standard library is used; ``uv`` must be on PATH. Runs on Linux, macOS and Windows.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

SERVE_URL = re.compile(r"running at (http://\S+?)/?\s")
UI_SCRIPT = re.compile(r"""["'](?:\./|/)?(_app/immutable/[^"'?#]+\.js)["']""")
START_TIMEOUT_SECONDS = 60.0
STOP_TIMEOUT_SECONDS = 15.0


class SmokeTestError(Exception):
    """A smoke-test step failed."""


@dataclass(frozen=True)
class HttpResponse:
    status: int
    content_type: str
    body: bytes


def find_wheel(path: Path) -> Path:
    """``path`` itself if it is a wheel, else the single wheel in that folder."""
    if path.is_file() and path.suffix == ".whl":
        return path
    wheels = sorted(path.glob("*.whl")) if path.is_dir() else []
    if len(wheels) != 1:
        raise SmokeTestError(f"expected exactly one wheel in {path}, found {len(wheels)}")
    return wheels[0]


def venv_executable(venv: Path, name: str, *, windows: bool = os.name == "nt") -> Path:
    if windows:
        return venv / "Scripts" / f"{name}.exe"
    return venv / "bin" / name


def check_version_output(output: str, expected: str | None) -> str:
    """The version printed by ``obt --version``; checks it against ``expected``."""
    match = re.fullmatch(r"obt (\S+)", output.strip())
    if match is None:
        raise SmokeTestError(f"unexpected `obt --version` output: {output!r}")
    version = match.group(1)
    if expected is not None and version != expected:
        raise SmokeTestError(f"`obt --version` says {version}, expected {expected}")
    return version


def parse_serve_url(line: str) -> str | None:
    """The base URL announced by ``obt serve`` (no trailing slash), if ``line`` has it."""
    match = SERVE_URL.search(line + " ")
    return match.group(1).rstrip("/") if match else None


def check_health(response: HttpResponse, version: str) -> None:
    if response.status != 200:
        raise SmokeTestError(f"GET /api/health returned {response.status}")
    body = json.loads(response.body)
    if body.get("version") != version:
        raise SmokeTestError(f"/api/health reports version {body.get('version')!r}, not {version}")
    if body.get("engine_override") != "fake":
        raise SmokeTestError(f"/api/health reports engine_override {body.get('engine_override')!r}")


def check_ui(response: HttpResponse) -> str:
    """Checks that ``GET /`` served the built UI; returns the path of one of its scripts."""
    if response.status != 200:
        raise SmokeTestError(f"GET / returned {response.status}")
    if not response.content_type.startswith("text/html"):
        raise SmokeTestError(
            f"GET / returned {response.content_type!r}, not the UI's HTML "
            "(is the built UI missing from the wheel?)"
        )
    html = response.body.decode("utf-8")
    script = UI_SCRIPT.search(html)
    if "<html" not in html.lower() or script is None:
        raise SmokeTestError("GET / did not return the built UI's index.html")
    return script.group(1)


def http_get(url: str, timeout: float = 10.0) -> HttpResponse:
    request = urllib.request.Request(url, headers={"Accept": "*/*"})  # noqa: S310 - loopback URL
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return HttpResponse(
                response.status, response.headers.get("Content-Type", ""), response.read()
            )
    except urllib.error.HTTPError as exc:
        with exc:
            return HttpResponse(exc.code, exc.headers.get("Content-Type", ""), exc.read())


def run(args: Sequence[str | Path], env: dict[str, str]) -> str:
    print("$", " ".join(str(a) for a in args), flush=True)
    result = subprocess.run(  # noqa: S603 - fixed commands on paths we created
        [str(a) for a in args],
        env=env,
        capture_output=True,
        # Whatever the console code page: the checks only look at ASCII text.
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    output = result.stdout + result.stderr
    print(output.rstrip(), flush=True)
    if result.returncode != 0:
        raise SmokeTestError(f"`{' '.join(str(a) for a in args)}` exited with {result.returncode}")
    return result.stdout


def clean_env(data_dir: Path) -> dict[str, str]:
    """The caller's environment without OBT_* settings and without a virtualenv."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("OBT_") and k not in ("VIRTUAL_ENV", "PYTHONPATH")
    }
    env["OBT_DATA_DIR"] = str(data_dir)
    env["PYTHONUNBUFFERED"] = "1"
    return env


def install(wheel: Path, workdir: Path, python: str | None, env: dict[str, str]) -> Path:
    uv = shutil.which("uv")
    if uv is None:
        raise SmokeTestError("uv is not on PATH")
    venv = workdir / "venv"
    run([uv, "venv", venv, "--python", python or sys.executable, "--no-project"], env)
    run([uv, "pip", "install", "--python", venv_executable(venv, "python"), wheel], env)
    return venv_executable(venv, "obt")


SMOKE_BOOK = "# One\n\nThe first paragraph.\n\n# Two\n\nThe second paragraph.\n"


def check_pdf(path: Path) -> None:
    """Checks that ``path`` is a PDF file."""
    if not path.is_file():
        raise SmokeTestError(f"`obt translate --format pdf` did not write {path.name}")
    with path.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            raise SmokeTestError(f"{path.name} is not a PDF")


def translate_to_pdf(obt: Path, workdir: Path, env: dict[str, str]) -> None:
    """Translate a tiny Markdown book with the fake engine and export it as a PDF."""
    book = workdir / "book.md"
    book.write_text(SMOKE_BOOK, encoding="utf-8")
    out = workdir / "book.pdf"
    args = [obt, "translate", book, "--to", "pt-BR", "--engine", "fake", "--format", "pdf"]
    run([*args, "--out", out], env)
    check_pdf(out)
    print(f"Wrote {out.name} ({out.stat().st_size} bytes)", flush=True)


def serve_and_check(obt: Path, version: str, env: dict[str, str]) -> None:
    args = [str(obt), "serve", "--no-browser", "--engine-override", "fake", "--port", "0"]
    print("$", " ".join(args), flush=True)
    # Windows delivers Ctrl-C (CTRL_BREAK_EVENT) to a process group of its own.
    creationflags: int = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    process = subprocess.Popen(  # noqa: S603 - our own console script
        args,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    lines: queue.Queue[str] = queue.Queue()
    output: list[str] = []

    def pump() -> None:
        assert process.stdout is not None  # noqa: S101
        for line in process.stdout:
            output.append(line)
            lines.put(line)

    pump_thread = threading.Thread(target=pump, daemon=True)
    pump_thread.start()
    try:
        base = _wait_for_url(lines, process)
        health = http_get(f"{base}/api/health")
        check_health(health, version)
        print(f"GET {base}/api/health -> {health.status} {health.body.decode()}", flush=True)
        ui = http_get(f"{base}/")
        script = check_ui(ui)
        print(f"GET {base}/ -> {ui.status} {ui.content_type} ({len(ui.body)} bytes)", flush=True)
        asset = http_get(f"{base}/{script}")
        if asset.status != 200:
            raise SmokeTestError(f"GET /{script} returned {asset.status}")
        print(f"GET {base}/{script} -> {asset.status} ({len(asset.body)} bytes)", flush=True)
    finally:
        try:
            code = _stop(process)
        finally:
            pump_thread.join(timeout=5)  # copies the last lines
            if process.stdout is not None:
                process.stdout.close()
            print("".join(output).rstrip(), flush=True)
    if code != 0:
        raise SmokeTestError(f"`obt serve` exited with {code} after Ctrl-C")


def _wait_for_url(lines: queue.Queue[str], process: subprocess.Popen[str]) -> str:
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            line = lines.get(timeout=0.5)
        except queue.Empty:
            if process.poll() is not None:
                raise SmokeTestError(
                    f"`obt serve` exited early with {process.returncode}"
                ) from None
            continue
        url = parse_serve_url(line)
        if url is not None:
            return url
    raise SmokeTestError("`obt serve` did not announce its URL in time")


def _stop(process: subprocess.Popen[str]) -> int:
    if process.poll() is None:
        if os.name == "nt":  # pragma: no cover - Windows only
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=STOP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise SmokeTestError("`obt serve` did not stop on Ctrl-C") from None
    return process.returncode


def smoke_test(wheel: Path, *, expect_version: str | None, python: str | None, keep: bool) -> str:
    workdir = Path(tempfile.mkdtemp(prefix="obt-wheel-smoke-"))
    try:
        env = clean_env(workdir / "data")
        obt = install(wheel, workdir, python, env)
        version = check_version_output(run([obt, "--version"], env), expect_version)
        doctor = run([obt, "doctor", "--engine", "fake"], env)
        if not re.search(r"^\s+fake \(.*\): ok$", doctor, re.MULTILINE):
            raise SmokeTestError("`obt doctor --engine fake` did not report the fake engine ok")
        translate_to_pdf(obt, workdir, env)
        serve_and_check(obt, version, env)
        return version
    finally:
        if keep:
            print(f"Kept {workdir}")
        else:
            shutil.rmtree(workdir, ignore_errors=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("wheel", type=Path, help="The wheel, or the folder that holds it.")
    parser.add_argument("--expect-version", help="Fail unless `obt --version` reports it.")
    parser.add_argument("--python", help="Python for the new venv (default: this one).")
    parser.add_argument("--keep", action="store_true", help="Keep the temporary folder.")
    args = parser.parse_args(argv)
    try:
        wheel = find_wheel(args.wheel)
        print(f"Smoke-testing {wheel.name} ({wheel.stat().st_size / 1024:.0f} KiB)", flush=True)
        version = smoke_test(
            wheel, expect_version=args.expect_version, python=args.python, keep=args.keep
        )
    except SmokeTestError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    print(f"OK: {wheel.name} installs and runs (obt {version})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
