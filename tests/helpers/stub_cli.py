"""Stub executables for the CLI engines: ``tests/fixtures/bin/fake_cli.py`` behind a wrapper
named like the vendor tool, so engines run a real subprocess without any vendor code."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shlex
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FAKE_CLI = FIXTURES / "bin" / "fake_cli.py"
RECORDED = FIXTURES / "engines"

_ROOT = tempfile.TemporaryDirectory(prefix="obt-stub-cli-")
"""Stubs built outside a pytest ``tmp_path`` (the contract harnesses) live here."""


def recorded(name: str) -> str:
    """Path of a recorded JSONL fixture under ``tests/fixtures/engines/``."""
    path = RECORDED / name
    assert path.is_file(), path
    return str(path)


def pid_alive(pid: int) -> bool:
    """True while ``pid`` runs (a zombie, i.e. exited but not yet reaped, counts as gone)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # pragma: no cover - a recycled pid owned by someone else
        return True
    status = Path(f"/proc/{pid}/status")
    if status.exists():
        with contextlib.suppress(OSError):
            for line in status.read_text().splitlines():
                if line.startswith("State:"):
                    return "Z" not in line.split()[1]
    return True  # pragma: no cover - no /proc (macOS): trust kill(0)


class StubCli:
    """One stub executable called ``name`` with a mutable scenario."""

    def __init__(self, name: str, root: Path | None = None) -> None:
        base = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=root or _ROOT.name))
        self.bin_dir = base / "bin"
        self.bin_dir.mkdir()
        self.marker_dir = base / "markers"
        self.marker_dir.mkdir()
        self.scenario_path = base / "scenario.json"
        self.record_path = base / "calls.jsonl"
        self.path = self.bin_dir / name
        self.path.write_text(
            "#!/bin/sh\n"
            f"OBT_STUB_SCENARIO={shlex.quote(str(self.scenario_path))}\n"
            "export OBT_STUB_SCENARIO\n"
            f'exec {shlex.quote(sys.executable)} {shlex.quote(str(FAKE_CLI))} "$@"\n',
            encoding="utf-8",
        )
        self.path.chmod(self.path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.record_env: list[str] = []
        self.set()

    def set(self, responses: dict[str, dict[str, Any]] | None = None, **default: Any) -> StubCli:
        """Script the stub: ``responses`` by first argument, or keyword args for ``"*"``."""
        scripted = dict(responses or {})
        if default or "*" not in scripted:
            scripted["*"] = default
        self.scenario_path.write_text(
            json.dumps(
                {
                    "responses": scripted,
                    "record": str(self.record_path),
                    "marker_dir": str(self.marker_dir),
                    "record_env": self.record_env,
                }
            ),
            encoding="utf-8",
        )
        return self

    def which(self, name: str) -> str | None:
        """A ``shutil.which`` stand-in that finds only this stub."""
        return str(self.path) if name == self.path.name else None

    def calls(self) -> list[dict[str, Any]]:
        if not self.record_path.exists():
            return []
        return [json.loads(line) for line in self.record_path.read_text().splitlines()]

    async def started(self) -> None:
        """Wait until a hanging call has started (and written its pids)."""
        marker = self.marker_dir / "started"
        while not marker.exists():  # noqa: ASYNC110 - another process writes the marker
            await asyncio.sleep(0.01)

    def pids(self) -> list[int]:
        path = self.marker_dir / "pids.json"
        return json.loads(path.read_text()) if path.exists() else []

    def all_dead(self) -> bool:
        return not any(pid_alive(pid) for pid in self.pids())


async def wait_dead(pids: list[int], within: float = 5.0) -> bool:
    """Poll until every pid is gone (an orphaned grandchild is reaped by init, not by us)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + within
    while any(pid_alive(pid) for pid in pids):
        if loop.time() > deadline:
            return False
        await asyncio.sleep(0.02)
    return True
