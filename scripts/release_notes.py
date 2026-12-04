"""Print the CHANGELOG.md section of a version, for the GitHub release notes.

Usage::

    python scripts/release_notes.py 0.1.0 [--changelog CHANGELOG.md]

The changelog follows Keep a Changelog: one ``## [<version>] - <date>`` heading per release.
A pre-release (``0.1.0rc1``, ``0.1.0b2``, ``0.1.0a1``) uses its own section when there is one,
else the section of the final version (``0.1.0``). A version without a section is an error, so
a release is never published without notes.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\](?P<rest>.*)$")
PRE_RELEASE = re.compile(r"^(?P<final>\d+(?:\.\d+)*)(?:a|b|rc)\d+$")


class MissingSectionError(LookupError):
    """The changelog has no section for the version."""


def is_pre_release(version: str) -> bool:
    return PRE_RELEASE.match(version) is not None


def sections(changelog: str) -> dict[str, str]:
    """Version → body of its section (without the heading, stripped)."""
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in changelog.splitlines():
        heading = HEADING.match(line)
        if heading is not None:
            current = found.setdefault(heading.group("version").strip(), [])
            continue
        if line.startswith("## ") or re.match(r"^\[[^\]]+\]: ", line):
            current = None  # another level-2 heading, or the link references at the end
            continue
        if current is not None:
            current.append(line)
    return {version: "\n".join(lines).strip() for version, lines in found.items()}


def release_notes(changelog: str, version: str) -> str:
    """The notes for ``version``, falling back to the final version for a pre-release."""
    known = sections(changelog)
    candidates = [version]
    pre = PRE_RELEASE.match(version)
    if pre is not None:
        candidates.append(pre.group("final"))
    for candidate in candidates:
        body = known.get(candidate)
        if body:
            return body + "\n"
    raise MissingSectionError(
        f"CHANGELOG.md has no non-empty section for {' or '.join(candidates)}; add "
        f"'## [{candidates[-1]}] - YYYY-MM-DD' before tagging"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("version", help="The version, without the leading 'v'.")
    parser.add_argument("--changelog", type=Path, default=Path("CHANGELOG.md"))
    args = parser.parse_args(argv)
    try:
        notes = release_notes(args.changelog.read_text(encoding="utf-8"), args.version)
    except MissingSectionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
