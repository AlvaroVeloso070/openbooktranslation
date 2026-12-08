"""One-click add-ons and restarts (ADR 0019): the UI never asks the user to run a command.

An add-on is one of the package's optional extras (``embed``, ``pdf``). Installing one changes
the app's own uv tool environment, so it goes the way of an update (ADR 0011): the detached
:mod:`~openbooktranslation.update_helper` waits for the app to exit, runs ``uv tool install``
with the extra added to the requirement uv recorded (``uv-receipt.toml``), and starts the app
again, which reports how it went.

- Only an install made by the installer script (``uv-tool``, with its uv still there) can do
  this, and only when its receipt holds plain index requirements: a tool installed from a
  folder, a Git repository or a URL is left alone (:func:`read_receipt` returns ``None``).
- Without ``--upgrade``, uv keeps the installed version and adds only what the extra needs.
  The receipt then lists the extra, so ``uv tool upgrade`` keeps it.
- :func:`start_restart` restarts the app the same way, with no uv at all (a changed port or
  address needs a new server).
"""

from __future__ import annotations

import logging
import os
import sys
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from openbooktranslation import update_helper, updates

logger = logging.getLogger(__name__)

AddonName = Literal["embed", "pdf"]

RESTART_LOG = "restart.log"


def _embed_installed() -> bool:
    from openbooktranslation.embeddings import onnx

    return onnx.embed_extra_available()


def _pdf_installed() -> bool:
    from openbooktranslation.formats import pdf

    return pdf.docling_available()


@dataclass(frozen=True)
class Addon:
    name: AddonName
    size: int
    """About how many bytes the extra adds once installed (shown before installing)."""
    installed: Callable[[], bool]


_MB = 1024 * 1024

ADDONS: dict[str, Addon] = {
    "embed": Addon("embed", 155 * _MB, _embed_installed),
    "pdf": Addon("pdf", 1024 * _MB, _pdf_installed),
}
"""The extras the UI can install, with how to tell whether each is there."""


# ---------------------------------------------------------------- uv's receipt

_PLAIN_KEYS = frozenset({"name", "extras", "specifier", "marker"})
"""A requirement with only these keys comes from the package index; any other key (``git``,
``directory``, ``path``, ``url``, ``editable``, ``index``...) names another source."""


@dataclass(frozen=True)
class Requirement:
    name: str
    extras: tuple[str, ...] = ()
    specifier: str = ""
    marker: str | None = None

    def spec(self, extra_extras: Sequence[str] = ()) -> str:
        """The PEP 508 string, with ``extra_extras`` added to the extras."""
        extras = sorted({*self.extras, *extra_extras})
        text = self.name + (f"[{','.join(extras)}]" if extras else "") + self.specifier
        return f"{text} ; {self.marker}" if self.marker else text


@dataclass(frozen=True)
class Receipt:
    """What ``uv tool install`` recorded for the app: the requirement that installed it, the
    other ones (``--with``) and the Python it asked for."""

    main: Requirement
    others: tuple[Requirement, ...] = ()
    python: str | None = None


def receipt_path(prefix: Path | None = None) -> Path:
    return (Path(sys.prefix) if prefix is None else prefix) / updates.RECEIPT_FILENAME


def _requirement(raw: object) -> Requirement | None:
    if not isinstance(raw, dict):
        return None
    table = cast("dict[str, object]", raw)
    if not set(table) <= _PLAIN_KEYS:
        return None
    name = table.get("name")
    extras: object = table.get("extras", [])
    specifier = table.get("specifier", "")
    marker = table.get("marker")
    if not isinstance(name, str) or not name or not isinstance(specifier, str):
        return None
    if not isinstance(extras, list):
        return None
    extra_names = cast("list[object]", extras)
    if not all(isinstance(extra, str) for extra in extra_names):
        return None
    if marker is not None and not isinstance(marker, str):
        return None
    return Requirement(name, tuple(cast("list[str]", extra_names)), specifier, marker)


def parse_receipt(text: str) -> Receipt | None:
    """The receipt, or ``None`` when it cannot be rebuilt as plain index requirements."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    tool: object = data.get("tool")
    if not isinstance(tool, dict):
        return None
    table = cast("dict[str, object]", tool)
    for key in ("constraints", "overrides", "build-constraint-dependencies"):
        if table.get(key):
            return None
    raw: object = table.get("requirements")
    if not isinstance(raw, list):
        return None
    requirements: list[Requirement] = []
    for entry in cast("list[object]", raw):
        requirement = _requirement(entry)
        if requirement is None:
            return None
        requirements.append(requirement)
    mains = [r for r in requirements if r.name.lower() == updates.PACKAGE]
    if len(mains) != 1:
        return None
    python = table.get("python")
    return Receipt(
        main=mains[0],
        others=tuple(r for r in requirements if r is not mains[0]),
        python=python if isinstance(python, str) and python else None,
    )


def read_receipt(prefix: Path | None = None) -> Receipt | None:
    try:
        text = receipt_path(prefix).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return parse_receipt(text)


@dataclass(frozen=True)
class InstallArgs:
    """What the helper passes to ``uv tool install``."""

    spec: str
    python: str | None
    with_requirements: tuple[str, ...]


def install_args(receipt: Receipt, addon: str) -> InstallArgs:
    """The app's requirement with ``addon`` added to its extras (the others kept), the same
    ``--with`` requirements and the same Python."""
    return InstallArgs(
        spec=receipt.main.spec([addon]),
        python=receipt.python,
        with_requirements=tuple(r.spec() for r in receipt.others),
    )


# ---------------------------------------------------------------- what this install can do


def can_install(
    method: updates.InstallMethod, info: updates.InstallInfo | None, receipt: Receipt | None
) -> bool:
    """Whether add-ons can be installed here: the installer's install, its uv still there and
    a receipt that can be rebuilt."""
    return updates.can_apply(method, info) and receipt is not None


def installed(name: str) -> bool:
    return ADDONS[name].installed()


# ---------------------------------------------------------------- starting the helper


def start_addon_install(
    addon: str,
    *,
    uv_path: str,
    receipt: Receipt,
    data_dir: Path,
    relaunch: Sequence[str],
    current: str,
    wait_pid: int | None = None,
    spawn: updates.Spawner = update_helper.spawn_detached,
    temp_root: Path | None = None,
) -> list[str]:
    """Start the helper that installs ``addon`` once this process has exited, then starts the
    app again with ``--after-update``. Returns the helper's command line."""
    args = install_args(receipt, addon)
    command = updates.helper_command(
        "addon",
        python=updates.base_interpreter(),
        helper=updates.copy_helper(temp_root),
        uv_path=uv_path,
        wait_pids=[os.getpid() if wait_pid is None else wait_pid],
        log=data_dir / "logs" / updates.UPDATE_LOG,
        result=updates.result_path(data_dir / "run"),
        old_version=current,
        relaunch=relaunch,
        addon=addon,
        spec=args.spec,
        python_request=args.python,
        with_requirements=args.with_requirements,
    )
    logger.info("starting the add-on install: %s", " ".join(command))
    spawn(command)
    return command


def start_restart(
    *,
    data_dir: Path,
    relaunch: Sequence[str],
    wait_pid: int | None = None,
    spawn: updates.Spawner = update_helper.spawn_detached,
    temp_root: Path | None = None,
) -> list[str]:
    """Start the helper that starts the app again once this process has exited."""
    command = updates.helper_command(
        "restart",
        python=updates.base_interpreter(),
        helper=updates.copy_helper(temp_root),
        uv_path=None,
        wait_pids=[os.getpid() if wait_pid is None else wait_pid],
        log=data_dir / "logs" / RESTART_LOG,
        relaunch=relaunch,
    )
    logger.info("starting the restart helper: %s", " ".join(command))
    spawn(command)
    return command
