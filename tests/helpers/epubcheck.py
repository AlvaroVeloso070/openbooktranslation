"""Run epubcheck on a produced EPUB (tests marked ``epubcheck``)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def run_epubcheck(path: Path) -> subprocess.CompletedProcess[str]:
    jar = os.environ.get("EPUBCHECK_JAR")
    if jar:
        java = shutil.which("java") or "java"
        command = [java, "-jar", jar, "--locale", "en", str(path)]
    else:
        command = [shutil.which("epubcheck") or "epubcheck", "--locale", "en", str(path)]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=300)


def assert_valid_epub(path: Path, *, allowed: tuple[str, ...] = ()) -> None:
    """epubcheck reports no fatal error, error or warning (except the ``allowed`` message
    codes, e.g. ``"PKG-010"`` for a fixture whose file names contain spaces)."""
    result = run_epubcheck(path)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    lines = [
        line for line in output.splitlines() if not any(f"({code})" in line for code in allowed)
    ]
    for level in ("FATAL", "ERROR", "WARNING"):
        assert not any(line.startswith(f"{level}(") for line in lines), output
