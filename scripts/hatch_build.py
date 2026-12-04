"""Hatchling build hook: make sure the built web UI ships in the sdist and the wheel.

The UI is built by ``pnpm -C web build`` into ``src/openbooktranslation/server/static/``, which
is git-ignored and therefore declared as an *artifact* in ``pyproject.toml``. This hook runs
before the sdist and the wheel are built:

- the UI is already built (``static/index.html`` exists): nothing to do;
- it is not built and ``pnpm`` is on PATH next to the ``web/`` sources: build it
  (``pnpm install --frozen-lockfile`` then ``pnpm build``);
- otherwise: fail with a clear message. A package without its UI is never built.

Editable installs (``uv sync``) skip the check: developers without Node can still work on the
Python side, and ``obt serve`` then answers with a "UI not built" hint.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

STATIC_DIR = Path("src", "openbooktranslation", "server", "static")
WEB_DIR = Path("web")


class UIBuildError(RuntimeError):
    """The built UI is missing and could not be built."""


def ui_index(root: Path) -> Path:
    return root / STATIC_DIR / "index.html"


def missing_ui_message(root: Path, reason: str) -> str:
    return (
        f"The web UI is not built: {ui_index(root).relative_to(root)} is missing ({reason}).\n"
        "Build it first (needs Node.js 22+ and pnpm), then build the package again:\n"
        "    pnpm -C web install --frozen-lockfile\n"
        "    pnpm -C web build"
    )


def ensure_ui(
    root: Path,
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., Any] = subprocess.run,
    log: Callable[[str], None] = print,
) -> None:
    """Make sure the built UI exists under ``root``, building it with pnpm when possible."""
    if ui_index(root).is_file():
        return
    if not (root / WEB_DIR / "package.json").is_file():
        raise UIBuildError(missing_ui_message(root, "and there are no web/ sources to build"))
    pnpm = which("pnpm")
    if pnpm is None:
        raise UIBuildError(missing_ui_message(root, "and pnpm is not on PATH"))
    web = str(root / WEB_DIR)
    for args in (["install", "--frozen-lockfile"], ["build"]):
        log(f"Building the web UI: pnpm -C web {' '.join(args)}")
        try:
            run([pnpm, "-C", web, *args], check=True)
        except subprocess.CalledProcessError as exc:
            raise UIBuildError(
                missing_ui_message(root, f"`pnpm {' '.join(args)}` exited with {exc.returncode}")
            ) from exc
    if not ui_index(root).is_file():
        raise UIBuildError(missing_ui_message(root, "`pnpm build` did not produce it"))


class CustomBuildHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if self.target_name == "wheel" and version == "editable":
            return
        ensure_ui(Path(self.root), log=self.app.display_info)
