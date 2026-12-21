"""The opt-in update check and self-update (ADR 0011, E14-4).

- :func:`check_latest` reads PyPI's public JSON for the project (``GET
  https://pypi.org/pypi/openbooktranslation/json``) with a generic ``User-Agent``, no cookies and
  no query string, and compares it with the installed version locally. Nothing about the user,
  the machine, the books or the engines is sent.
- Nothing here runs by itself: the launcher checks only with ``updates.auto: true`` (at most once
  every 24 hours, :func:`check_due`), and the API only on a user's click or under the same rule.
- :func:`detect_install_method` tells an install made by the installer script (``uv-tool``, the
  only kind that updates itself) from ``uvx``, an editable checkout or anything else, which only
  get the command to run.
- :func:`apply_update` starts :mod:`openbooktranslation.update_helper` outside the tool's
  environment; it upgrades once the app has exited and starts it again.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from importlib import metadata
from pathlib import Path
from typing import Any, Literal, cast

import httpx2
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, ValidationError

from openbooktranslation import update_helper

logger = logging.getLogger(__name__)

PACKAGE = "openbooktranslation"
PYPI_URL = f"https://pypi.org/pypi/{PACKAGE}/json"
USER_AGENT = "openbooktranslation-update-check"
CHECK_TIMEOUT_SECONDS = 3.0
LAUNCH_TIMEOUT_SECONDS = 2.0
"""The launcher's automatic check must not hold up the app's start."""
CHECK_INTERVAL = timedelta(hours=24)
INSTALL_FILENAME = "install.json"
UPDATE_LOG = "update.log"
RESULT_FILENAME = "update-result.json"
RECEIPT_FILENAME = "uv-receipt.toml"
"""uv writes this file into every environment it installs with ``uv tool install``."""

InstallMethod = Literal["uv-tool", "uvx", "editable", "other"]

_UV_CACHE_PART = re.compile(r"^(archive|environments|builds)-v\d+$")


class UpdateCheckError(Exception):
    """PyPI could not be asked, or its answer made no sense."""


# ---------------------------------------------------------------- the check


def make_client(
    timeout: float = CHECK_TIMEOUT_SECONDS, *, transport: httpx2.AsyncBaseTransport | None = None
) -> httpx2.AsyncClient:
    """The client for the check: a generic ``User-Agent`` and nothing else that identifies the
    app, the user or the machine (tests pass a mock ``transport``)."""
    return httpx2.AsyncClient(
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        follow_redirects=False,
        transport=transport,
    )


def _release_versions(data: dict[str, Any]) -> list[Version]:
    """Versions with at least one file that is not yanked (plus ``info.version``)."""
    found: list[str] = []
    releases: object = data.get("releases")
    if isinstance(releases, dict):
        for name, files in cast("dict[str, object]", releases).items():
            if isinstance(files, list) and not any(
                _is_live_file(entry) for entry in cast("list[object]", files)
            ):
                continue
            found.append(name)
    info: object = data.get("info")
    if isinstance(info, dict):
        version: object = cast("dict[str, object]", info).get("version")
        if isinstance(version, str):
            found.append(version)
    return [parsed for name in found if (parsed := _parse_version(name)) is not None]


def _is_live_file(entry: object) -> bool:
    return isinstance(entry, dict) and not cast("dict[str, object]", entry).get("yanked")


def _parse_version(name: str) -> Version | None:
    try:
        return Version(name)
    except InvalidVersion:
        return None


def newest_applicable(data: dict[str, Any], current: str) -> str | None:
    """The newest version in PyPI's JSON that is newer than ``current``, else ``None``.
    Pre-releases count only when ``current`` is a pre-release itself."""
    installed = Version(current)
    candidates = [
        version
        for version in _release_versions(data)
        if installed.is_prerelease or not version.is_prerelease
    ]
    if not candidates:
        return None
    newest = max(candidates)
    return str(newest) if newest > installed else None


async def fetch_latest(client: httpx2.AsyncClient, current: str) -> str | None:
    """Ask PyPI; the newest applicable version, ``None`` when ``current`` is the newest.
    Raises :class:`UpdateCheckError` on any failure."""
    try:
        response = await client.get(PYPI_URL)
    except httpx2.HTTPError as exc:
        raise UpdateCheckError(f"could not reach PyPI ({type(exc).__name__})") from exc
    if response.status_code != 200:
        raise UpdateCheckError(f"PyPI answered with HTTP {response.status_code}")
    try:
        data: object = response.json()
    except ValueError as exc:
        raise UpdateCheckError("PyPI's answer is not valid JSON") from exc
    if not isinstance(data, dict):
        raise UpdateCheckError("PyPI's answer has an unexpected shape")
    try:
        return newest_applicable(cast("dict[str, Any]", data), current)
    except InvalidVersion as exc:
        raise UpdateCheckError(f"the installed version {current!r} cannot be compared") from exc


async def check_latest(client: httpx2.AsyncClient, current: str) -> str | None:
    """:func:`fetch_latest`, with every failure (offline, proxy, PyPI down, a timeout) turned
    into ``None`` and logged at DEBUG."""
    try:
        return await fetch_latest(client, current)
    except UpdateCheckError as exc:
        logger.debug("update check failed: %s", exc)
        return None


def check_due(last_check: datetime | None, now: datetime) -> bool:
    """Whether an automatic check may run: none yet, or the last one was 24 hours ago (or is
    in the future, after a clock change)."""
    if last_check is None:
        return True
    if last_check.tzinfo is None:
        last_check = last_check.replace(tzinfo=UTC)
    return last_check > now or now - last_check >= CHECK_INTERVAL


# ---------------------------------------------------------------- how the app was installed


class InstallInfo(BaseModel):
    """``<data>/install.json``, written by the installer script (through ``obt
    record-install``)."""

    model_config = ConfigDict(extra="ignore")

    method: Literal["uv-tool"]
    uv_path: str
    installed_at: datetime
    tool_dir: str | None = None


def install_info_path(data_dir: Path) -> Path:
    return data_dir / INSTALL_FILENAME


def read_install_info(data_dir: Path) -> InstallInfo | None:
    try:
        return InstallInfo.model_validate_json(install_info_path(data_dir).read_bytes())
    except (OSError, ValidationError, ValueError):
        return None


def write_install_info(data_dir: Path, info: InstallInfo) -> Path:
    path = install_info_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(info.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")
    return path


def _direct_url() -> dict[str, Any] | None:
    """The package's PEP 610 ``direct_url.json``, if it was installed from a path or URL."""
    try:
        text = metadata.distribution(PACKAGE).read_text("direct_url.json")
    except metadata.PackageNotFoundError:  # pragma: no cover - the package is installed
        return None
    if not text:
        return None
    try:
        data: object = json.loads(text)
    except ValueError:
        return None
    return cast("dict[str, Any]", data) if isinstance(data, dict) else None


def _is_editable(direct_url: dict[str, Any] | None) -> bool:
    if direct_url is None:
        return False
    dir_info: object = direct_url.get("dir_info")
    if not isinstance(dir_info, dict):
        return False
    return cast("dict[str, object]", dir_info).get("editable") is True


def _is_uv_tool_env(prefix: Path, info: InstallInfo) -> bool:
    if not (prefix / RECEIPT_FILENAME).is_file():
        return False
    if info.tool_dir is None:
        return True
    return prefix.resolve().is_relative_to(Path(info.tool_dir).resolve())


def _is_uvx_env(prefix: Path) -> bool:
    return any(_UV_CACHE_PART.match(part) for part in prefix.parts)


def detect_install_method(
    data_dir: Path,
    *,
    prefix: Path | None = None,
    direct_url: Callable[[], dict[str, Any] | None] = _direct_url,
) -> InstallMethod:
    """``editable`` (a development checkout), ``uv-tool`` (the installer script: ``install.json``
    says so and ``sys.prefix`` is a uv tool environment), ``uvx`` (an environment in uv's cache)
    or ``other``."""
    env = Path(sys.prefix) if prefix is None else prefix
    if _is_editable(direct_url()):
        return "editable"
    info = read_install_info(data_dir)
    if info is not None and _is_uv_tool_env(env, info):
        return "uv-tool"
    if _is_uvx_env(env):
        return "uvx"
    return "other"


def update_command(method: InstallMethod, *, prefix: Path | None = None) -> str:
    """What the user runs to update an install of this kind."""
    env = Path(sys.prefix) if prefix is None else prefix
    if method == "uv-tool" or (env / RECEIPT_FILENAME).is_file():
        return f"uv tool upgrade {PACKAGE}"
    if method == "uvx":
        return f"uvx {PACKAGE}@latest serve"
    if method == "editable":
        return "git pull && uv sync"
    return f"pip install --upgrade {PACKAGE}"


def can_apply(method: InstallMethod, info: InstallInfo | None) -> bool:
    """Whether this install can update itself: the installer's, with its uv still there."""
    return method == "uv-tool" and info is not None and Path(info.uv_path).is_file()


# ---------------------------------------------------------------- applying an update


OutcomeAction = Literal["update", "addon"]


@dataclass(frozen=True)
class UpdateOutcome:
    """What the helper reported after an update or an add-on install
    (``<data>/run/update-result.json``)."""

    ok: bool
    old_version: str | None
    new_version: str | None
    error: str | None
    at: datetime | None
    action: OutcomeAction = "update"
    addon: str | None = None
    """The add-on installed (``action`` ``addon``), e.g. ``embed``."""


def result_path(run_dir: Path) -> Path:
    return run_dir / RESULT_FILENAME


def read_outcome(run_dir: Path) -> UpdateOutcome | None:
    """Read and remove the helper's report (``obt launch --after-update``)."""
    path = result_path(run_dir)
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        path.unlink(missing_ok=True)
    if not isinstance(data, dict):
        return None
    raw = cast("dict[str, object]", data)

    def text(name: str) -> str | None:
        value = raw.get(name)
        return value if isinstance(value, str) else None

    at = text("at")
    try:
        when = datetime.fromisoformat(at) if at else None
    except ValueError:
        when = None
    return UpdateOutcome(
        ok=raw.get("ok") is True,
        old_version=text("from"),
        new_version=text("to"),
        error=text("error"),
        at=when,
        action="addon" if raw.get("action") == "addon" else "update",
        addon=text("addon"),
    )


def base_interpreter(*, platform: str | None = None, base: str | None = None) -> str:
    """The Python the tool's environment was made from (outside it), or this one.

    On Windows the windowless ``pythonw.exe`` next to it is preferred, so the update helper
    opens no console window. ``platform`` and ``base`` (that Python) are for tests.
    """
    platform = sys.platform if platform is None else platform
    python: str = base or getattr(sys, "_base_executable", None) or sys.executable
    if platform == "win32":
        windowless = Path(python).with_name("pythonw.exe")
        if windowless.is_file():
            return str(windowless)
    return python


def copy_helper(temp_root: Path | None = None) -> Path:
    """Copy the helper script to a new temporary folder (outside the tool's environment)."""
    folder = Path(tempfile.mkdtemp(prefix="obt-update-", dir=temp_root))
    target = folder / "obt_update_helper.py"
    shutil.copyfile(update_helper.__file__, target)
    return target


HelperAction = Literal["upgrade", "addon", "restart", "uninstall"]


def helper_command(
    action: HelperAction,
    *,
    python: str,
    helper: Path,
    uv_path: str | None,
    wait_pids: Sequence[int],
    log: Path | None,
    result: Path | None = None,
    old_version: str | None = None,
    relaunch: Sequence[str] = (),
    addon: str | None = None,
    spec: str | None = None,
    python_request: str | None = None,
    with_requirements: Sequence[str] = (),
) -> list[str]:
    """The helper's command line (``-I``: isolated, so nothing from the app's environment or
    the current folder is imported)."""
    command = [python, "-I", str(helper), action]
    if uv_path is not None:
        command += ["--uv", uv_path]
    if addon is not None:
        command += ["--addon", addon]
    if spec is not None:
        command += ["--spec", spec]
    if python_request is not None:
        command += ["--python", python_request]
    for requirement in with_requirements:
        command += ["--with", requirement]
    for pid in wait_pids:
        command += ["--wait-pid", str(pid)]
    if log is not None:
        command += ["--log", str(log)]
    if result is not None:
        command += ["--result", str(result)]
    if old_version is not None:
        command += ["--old-version", old_version]
    if relaunch:
        command += ["--", *relaunch]
    return command


Spawner = Callable[[Sequence[str]], None]


def apply_update(
    *,
    uv_path: str,
    data_dir: Path,
    relaunch: Sequence[str],
    current: str,
    wait_pid: int | None = None,
    spawn: Spawner = update_helper.spawn_detached,
    temp_root: Path | None = None,
) -> list[str]:
    """Start the helper that upgrades the app once this process has exited, then starts it
    again with ``--after-update``. Returns the helper's command line."""
    helper = copy_helper(temp_root)
    command = helper_command(
        "upgrade",
        python=base_interpreter(),
        helper=helper,
        uv_path=uv_path,
        wait_pids=[os.getpid() if wait_pid is None else wait_pid],
        log=data_dir / "logs" / UPDATE_LOG,
        result=result_path(data_dir / "run"),
        old_version=current,
        relaunch=relaunch,
    )
    logger.info("starting the update helper: %s", " ".join(command))
    spawn(command)
    return command


def start_uninstall(
    *,
    uv_path: str,
    wait_pids: Sequence[int],
    log: Path | None,
    spawn: Spawner = update_helper.spawn_detached,
    temp_root: Path | None = None,
) -> list[str]:
    """Start the helper that runs ``uv tool uninstall`` once ``wait_pids`` have exited."""
    helper = copy_helper(temp_root)
    command = helper_command(
        "uninstall",
        python=base_interpreter(),
        helper=helper,
        uv_path=uv_path,
        wait_pids=wait_pids,
        log=log,
    )
    spawn(command)
    return command


# ---------------------------------------------------------------- the launcher's check


@dataclass(frozen=True)
class LaunchCheck:
    """What the launcher's automatic check found."""

    checked: bool = False
    latest: str | None = None


async def _timed_check(
    client_factory: Callable[[float], httpx2.AsyncClient], current: str, seconds: float
) -> str | None:
    async with client_factory(seconds) as client:
        try:
            return await asyncio.wait_for(check_latest(client, current), seconds)
        except TimeoutError:
            logger.debug("update check timed out after %.1f s", seconds)
            return None


def check_on_launch(
    *,
    auto: bool | None,
    last_check: datetime | None,
    current: str,
    now: datetime,
    record: Callable[[datetime], object],
    client_factory: Callable[[float], httpx2.AsyncClient] = make_client,
    timeout: float = LAUNCH_TIMEOUT_SECONDS,
) -> LaunchCheck:
    """The launcher's check: only with ``auto`` true and at most once every 24 hours, with a
    short timeout. Any failure is silent (the app starts normally)."""
    if auto is not True or not check_due(last_check, now):
        return LaunchCheck()
    try:
        record(now)
    except Exception as exc:  # never keep the app from starting
        logger.debug("could not record the update check time: %s", exc)
    try:
        latest = asyncio.run(_timed_check(client_factory, current, timeout))
    except Exception as exc:
        logger.debug("update check failed: %s", exc)
        latest = None
    return LaunchCheck(checked=True, latest=latest)
