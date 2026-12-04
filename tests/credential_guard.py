"""A guard that fails a test if anything opens an LLM credential location.

ADR 0002: OpenBookTranslation never reads credential files. The guard patches ``open``
(``builtins.open`` / ``io.open``), ``os.open`` and ``pathlib.Path.open`` and raises
:class:`CredentialAccessError` *before* any path under ``~/.claude``, ``~/.codex`` or
``~/.gemini`` is opened, so a violating test fails without anything being read.
"""

from __future__ import annotations

import builtins
import io
import os
import pathlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

GUARDED_DIR_NAMES = (".claude", ".codex", ".gemini")


class CredentialAccessError(AssertionError):
    """Raised when code under test opens a guarded credential location."""


def guarded_roots() -> list[Path]:
    home = Path(os.path.expanduser("~"))
    return [home / name for name in GUARDED_DIR_NAMES]


def _is_guarded(target: Any, roots: list[Path]) -> bool:
    if isinstance(target, int):  # a file descriptor
        return False
    try:
        path = Path(os.fsdecode(target)).expanduser()
    except TypeError:
        return False
    path = Path(os.path.abspath(path))
    return any(path == root or root in path.parents for root in roots)


def install_credential_guard(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Patch the open functions; returns the list of blocked paths (for assertions)."""
    roots = guarded_roots()
    blocked: list[str] = []

    def check(target: Any) -> None:
        if _is_guarded(target, roots):
            blocked.append(os.fsdecode(target))
            raise CredentialAccessError(f"credential location opened: {os.fsdecode(target)}")

    real_open: Callable[..., Any] = builtins.open
    real_os_open: Callable[..., int] = os.open
    real_path_open: Callable[..., Any] = pathlib.Path.open

    def guarded_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        check(file)
        return real_open(file, *args, **kwargs)

    def guarded_os_open(path: Any, *args: Any, **kwargs: Any) -> int:
        check(path)
        return real_os_open(path, *args, **kwargs)

    def guarded_path_open(self: pathlib.Path, *args: Any, **kwargs: Any) -> Any:
        check(self)
        return real_path_open(self, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(io, "open", guarded_open)
    monkeypatch.setattr(os, "open", guarded_os_open)
    monkeypatch.setattr(pathlib.Path, "open", guarded_path_open)
    return blocked
