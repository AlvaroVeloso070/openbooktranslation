"""A scriptable stand-in for vendor command-line tools (``codex``, ``gemini``) in tests.

Never a real vendor tool: it only prints what its scenario file says. Tests do not run it
directly but through a small generated wrapper named like the real tool (see
``tests/helpers/stub_cli.py``), which sets ``OBT_STUB_SCENARIO`` to a JSON file::

    {
        "responses": {
            "<first argument>" or "*": {
                "stdout": ["line", ...],  # printed one per line
                "stdout_file": "path.jsonl",  # or: lines from a recorded fixture
                "stderr": "text",
                "exit": 0,
                "delay": 0.0,  # seconds between stdout lines
                "read_stdin": true,  # false: never read stdin
                "hang": false,  # true: signal "started", then sleep forever
                "spawn_child": false,  # true (with hang): also start a sleeping child
            }
        },
        "record": "calls.jsonl",  # every call is appended here
        "marker_dir": "dir",  # hang: "started" + "pids.json" are written here
        "record_env": ["NAME", ...],  # environment variables copied into the record
    }

Only the standard library is used, so any Python can run it.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _files(root: Path) -> dict[str, str]:
    """Small text files in the working directory (written there by the engine)."""
    found: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.stat().st_size < 1_000_000:
            found[path.relative_to(root).as_posix()] = path.read_text("utf-8", errors="replace")
    return found


def _utf8_streams() -> None:
    """Talk UTF-8 with plain ``\\n`` line endings, like the vendor tools (Node.js) do, whatever
    the locale: on Windows, Python's pipes would use the ANSI code page and ``\\r\\n``."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", newline="\n")
    if isinstance(sys.stdin, io.TextIOWrapper):
        sys.stdin.reconfigure(encoding="utf-8")


def main() -> int:
    _utf8_streams()
    scenario = json.loads(Path(os.environ["OBT_STUB_SCENARIO"]).read_text("utf-8"))
    args = sys.argv[1:]
    responses = scenario["responses"]
    response = responses.get(args[0] if args else "*", responses.get("*", {}))

    stdin = sys.stdin.read() if response.get("read_stdin", True) else ""
    cwd = Path.cwd()
    record = {
        "argv": args,
        "stdin": stdin,
        "cwd": str(cwd),
        "env": {name: os.environ.get(name) for name in scenario.get("record_env", [])},
        "files": _files(cwd),
    }
    with open(scenario["record"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")

    lines = list(response.get("stdout", []))
    if "stdout_file" in response:
        lines += Path(response["stdout_file"]).read_text("utf-8").splitlines()
    for line in lines:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
        if response.get("delay"):
            time.sleep(response["delay"])
    if response.get("stderr"):
        sys.stderr.write(response["stderr"])
        sys.stderr.flush()

    if response.get("hang"):
        pids = [os.getpid()]
        if response.get("spawn_child"):
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
            pids.append(child.pid)
        marker_dir = Path(scenario["marker_dir"])
        (marker_dir / "pids.json").write_text(json.dumps(pids), "utf-8")
        (marker_dir / "started").write_text("1", "utf-8")
        time.sleep(600)
    return int(response.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
