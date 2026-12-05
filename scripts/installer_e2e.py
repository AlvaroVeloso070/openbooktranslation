"""End-to-end check of the installer scripts (E14-3), the launcher and the self-update.

Usage::

    python scripts/installer_e2e.py --v1 dist-v1/x-99.0.0.whl --v2 dist-v2/x-99.0.1.whl

Run by ``.github/workflows/installer-e2e.yml`` on Linux, macOS and Windows; locally, run it with
``HOME``, ``XDG_DATA_HOME``, ``UV_TOOL_DIR``, ``UV_TOOL_BIN_DIR`` and ``OBT_DATA_DIR`` pointed at
temporary folders, so nothing touches your own setup. It needs the network (uv installs the
dependencies from PyPI). Only the standard library is used.

1. Run the installer (``install.sh``, or ``install.ps1`` on Windows) with
   ``OBT_INSTALL_SPEC=<v1 wheel>``; check ``install.json`` and the shortcut files.
2. ``obt launch --no-browser``: ``/api/health`` answers with v1; a second launch reuses it;
   ``POST /api/system/quit`` stops it and the instance file goes away.
3. Run the installer again (``openbooktranslation`` from a ``--find-links`` folder that holds
   v1): it upgrades in place. Add v2 to the folder, start the app, ``POST
   /api/system/update/apply``; the app comes back as v2 (``after_update`` says so) and
   ``obt --version`` agrees.
4. ``obt uninstall --yes``: the shortcuts and the program go, the data folder stays.

The wheels must be versions newer than anything on PyPI (the workflow builds 99.0.0 and 99.0.1
with ``SETUPTOOLS_SCM_PRETEND_VERSION``), so uv picks them from the ``--find-links`` folder.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"


def step(message: str) -> None:
    print(f"\n==> {message}", flush=True)


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"FAIL: {message}")
    print(f"ok: {message}", flush=True)


def run(command: list[str], env: dict[str, str], timeout: float = 1800) -> str:
    print("$ " + " ".join(command), flush=True)
    completed = subprocess.run(  # noqa: S603 - the installer and obt, our own commands
        command, env=env, timeout=timeout, check=False, capture_output=True, text=True
    )
    print(completed.stdout + completed.stderr, flush=True)
    if completed.returncode != 0:
        raise SystemExit(f"FAIL: exit code {completed.returncode}")
    return completed.stdout


def installer_command(env: dict[str, str]) -> list[str]:
    """The installer, told not to open the app: the check starts it itself. An app opened by the
    installer would race the check's own launcher, which then starts a second app (holding
    ``obt.exe`` on Windows) as soon as the first one stops for the update."""
    if WINDOWS:
        script = ROOT / "scripts" / "install" / "install.ps1"
        shell = shutil.which("pwsh", path=env.get("PATH")) or "powershell.exe"
        return [
            *(shell, "-NoProfile", "-ExecutionPolicy", "Bypass"),
            *("-File", str(script), "-NoLaunch"),
        ]
    return ["sh", str(ROOT / "scripts" / "install" / "install.sh"), "--no-launch"]


def uv_bin_dir(env: dict[str, str]) -> Path:
    return Path(run(["uv", "tool", "dir", "--bin"], env).strip())


def obt_path(env: dict[str, str]) -> Path:
    return uv_bin_dir(env) / ("obt.exe" if WINDOWS else "obt")


def shortcut_files(env: dict[str, str]) -> list[Path]:
    home = Path(env.get("HOME") or env.get("USERPROFILE") or Path.home())
    if WINDOWS:
        programs = Path(env["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        return [programs / "OpenBookTranslation.lnk"]
    if MACOS:
        bundle = home / "Applications" / "OpenBookTranslation.app" / "Contents"
        return [bundle / "Info.plist", bundle / "MacOS" / "launcher"]
    data = Path(env.get("XDG_DATA_HOME") or home / ".local" / "share")
    return [
        data / "applications" / "openbooktranslation.desktop",
        data / "icons" / "hicolor" / "256x256" / "apps" / "openbooktranslation.png",
    ]


def read_instance(data_dir: Path) -> dict[str, Any] | None:
    try:
        return json.loads((data_dir / "run" / "instance.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def request(url: str, method: str = "GET") -> tuple[int, Any]:
    req = urllib.request.Request(url, method=method)  # noqa: S310 - a loopback URL
    try:
        with urllib.request.urlopen(req, timeout=10) as response:  # noqa: S310
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"null")


def wait_for_app(data_dir: Path, version: str, not_pid: int | None = None) -> dict[str, Any]:
    """Wait until the instance file names an app that answers with ``version``."""
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        info = read_instance(data_dir)
        if info is not None and info.get("pid") != not_pid:
            try:
                status, body = request(f"http://127.0.0.1:{info['port']}/api/health")
            except (OSError, ValueError):
                status, body = 0, None
            if status == 200 and body is not None and body["version"] == version:
                return info
        time.sleep(1)
    raise SystemExit(f"FAIL: no app answering with version {version}")


def wait_for_exit(data_dir: Path, timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if read_instance(data_dir) is None:
            return
        time.sleep(0.5)
    raise SystemExit("FAIL: the app did not stop")


def quit_app(data_dir: Path, info: dict[str, Any]) -> None:
    status, body = request(f"http://127.0.0.1:{info['port']}/api/system/quit", "POST")
    check(status == 202 and body == {"status": "stopping"}, "POST /api/system/quit -> 202")
    wait_for_exit(data_dir)
    check(read_instance(data_dir) is None, "the instance file is gone after Quit")


def start_app(obt: Path, env: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # noqa: S603 - our own console script
        [str(obt), "launch", "--no-browser"],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def version_of(wheel: Path) -> str:
    return wheel.name.split("-")[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--v1", type=Path, required=True, help="The wheel installed first.")
    parser.add_argument("--v2", type=Path, required=True, help="The wheel the update brings.")
    args = parser.parse_args()
    v1, v2 = version_of(args.v1), version_of(args.v2)

    env = dict(os.environ)
    data_dir = Path(env.setdefault("OBT_DATA_DIR", tempfile.mkdtemp(prefix="obt-e2e-data-")))
    env["BROWSER"] = "true" if not WINDOWS else env.get("BROWSER", "")  # never open one here
    links = Path(tempfile.mkdtemp(prefix="obt-e2e-links-"))

    step(f"1. install {v1} from the wheel")
    install_env = {**env, "OBT_INSTALL_SPEC": str(args.v1.resolve())}
    run(installer_command(install_env), install_env)
    obt = obt_path(env)
    check(obt.is_file(), f"{obt} exists")
    check((data_dir / "install.json").is_file(), "install.json was written")
    install = json.loads((data_dir / "install.json").read_text(encoding="utf-8"))
    check(install["method"] == "uv-tool", "install.json says uv-tool")
    for path in shortcut_files(env):
        check(path.exists(), f"shortcut file {path}")
    check(run([str(obt), "--version"], env).strip() == f"obt {v1}", f"obt --version is {v1}")

    step("2. launch, reuse, quit")
    first = start_app(obt, env)
    info = wait_for_app(data_dir, v1)
    check(info["pid"] == first.pid or WINDOWS, "the instance file names the launched app")
    out = run([str(obt), "launch", "--no-browser"], env, timeout=60)
    check("already running" in out, "a second launch reuses the running app")
    status, update = request(f"http://127.0.0.1:{info['port']}/api/system/update")
    check(status == 200 and update["method"] == "uv-tool", "the app knows it can update itself")
    quit_app(data_dir, info)
    first.wait(timeout=60)

    step("3. run the installer again, then update through the app")
    shutil.copy(args.v1, links)
    env["UV_FIND_LINKS"] = str(links)
    install_env = {**env, "OBT_INSTALL_SPEC": "openbooktranslation"}
    run(installer_command(install_env), install_env)
    check(run([str(obt), "--version"], env).strip() == f"obt {v1}", "reinstalled in place")
    shutil.copy(args.v2, links)
    app = start_app(obt, env)
    info = wait_for_app(data_dir, v1)
    status, body = request(f"http://127.0.0.1:{info['port']}/api/system/update/apply", "POST")
    check(status == 202 and body == {"status": "restarting"}, "update/apply -> 202")
    app.wait(timeout=120)
    updated = wait_for_app(data_dir, v2, not_pid=info["pid"])
    status, update = request(f"http://127.0.0.1:{updated['port']}/api/system/update")
    after = update["after_update"]
    check(after is not None and after["ok"] and after["new_version"] == v2, f"updated to {v2}")
    check(run([str(obt), "--version"], env).strip() == f"obt {v2}", f"obt --version is {v2}")
    quit_app(data_dir, updated)

    step("4. uninstall, keeping the data folder")
    run([str(obt), "uninstall", "--yes"], env, timeout=120)
    deadline = time.monotonic() + 300
    while obt.exists() and time.monotonic() < deadline:
        time.sleep(1)
    check(not obt.exists(), "the program is gone")
    for path in shortcut_files(env):
        check(not path.exists(), f"shortcut file {path} is gone")
    check(data_dir.is_dir(), "the data folder stays")
    check(not (data_dir / "install.json").exists(), "install.json is gone")
    print("\nInstaller end-to-end check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
