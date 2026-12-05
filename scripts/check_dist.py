"""Check the contents of the built sdist and wheel before they are published.

Usage::

    python scripts/check_dist.py dist/ [--version 0.1.0]

The wheel must carry the built web UI (``index.html``, the scripts, styles and bundled fonts
it references) and nothing from ``web/``, ``node_modules`` or the test suite. The sdist must
carry the ``web/`` sources and the built UI, and no local or generated folders. Only the
standard library is used, so the release workflow can run it with any Python.
"""

from __future__ import annotations

import argparse
import re
import sys
import tarfile
import zipfile
from collections.abc import Iterable, Sequence
from pathlib import Path, PurePosixPath

PACKAGE = "openbooktranslation"
STATIC = f"{PACKAGE}/server/static"
ICONS = f"{PACKAGE}/assets/icons"

WHEEL_REQUIRED = (
    f"{PACKAGE}/__init__.py",
    f"{PACKAGE}/cli.py",
    f"{PACKAGE}/py.typed",
    f"{PACKAGE}/storage/migrations/0001_init.sql",
    f"{PACKAGE}/pipeline/presets/fast.yaml",
    f"{PACKAGE}/pipeline/presets/quality.yaml",
    f"{PACKAGE}/pipeline/prompts/translate.j2",
    f"{PACKAGE}/update_helper.py",
    f"{STATIC}/index.html",
    # Desktop shortcut icons (E14-2): hicolor PNGs, macOS .icns, Windows .ico.
    *(f"{ICONS}/{PACKAGE}-{size}.png" for size in (16, 32, 48, 64, 128, 256, 512)),
    f"{ICONS}/{PACKAGE}.icns",
    f"{ICONS}/{PACKAGE}.ico",
)
# Each pattern must match at least one file of the built UI.
WHEEL_REQUIRED_PATTERNS = {
    "UI scripts": re.compile(rf"^{STATIC}/_app/immutable/.+\.js$"),
    "UI styles": re.compile(rf"^{STATIC}/_app/immutable/.+\.css$"),
    "bundled fonts": re.compile(rf"^{STATIC}/_app/immutable/.+\.woff2$"),
}
WHEEL_FORBIDDEN = re.compile(
    r"(^|/)(node_modules|\.svelte-kit|__pycache__|tests?|fixtures|e2e)/"
    r"|^web/"
    r"|\.pyc$"
    r"|(^|/)\.env(\.|$)"
    r"|\.sqlite$"
)
ENTRY_POINTS = ("obt", "openbooktranslation")
GUI_ENTRY_POINTS = ("obt-app",)
"""``obt launch`` without a console window, for the Windows shortcuts (E14-1)."""

SDIST_REQUIRED = (
    "PKG-INFO",
    "pyproject.toml",
    "LICENSE",
    "README.md",
    "CHANGELOG.md",
    "scripts/hatch_build.py",
    "web/package.json",
    "web/pnpm-lock.yaml",
    "web/vite.config.ts",
    f"src/{STATIC}/index.html",
)
SDIST_REQUIRED_PATTERNS = {
    "web sources": re.compile(r"^web/src/.+\.tsx$"),
    "built UI scripts": re.compile(rf"^src/{STATIC}/_app/immutable/.+\.js$"),
}
SDIST_FORBIDDEN = re.compile(
    r"(^|/)(node_modules|\.svelte-kit|__pycache__|\.venv|\.git|\.claude|\.hypothesis"
    r"|\.pytest_cache|\.ruff_cache|test-results|playwright-report)/"
    r"|^dist/"
    r"|\.pyc$"
    r"|(^|/)\.env(\.|$)"
    r"|\.sqlite$"
    r"|(^|/)\.coverage$"
)
# References from index.html to the files it loads (scripts, styles, preloads).
ASSET_REF = re.compile(r"""["'](?:\./|/)?(_app/immutable/[^"'?#]+)["']""")


def _problems_for_names(
    names: Iterable[str],
    required: Iterable[str],
    patterns: dict[str, re.Pattern[str]],
    forbidden: re.Pattern[str],
) -> list[str]:
    present = set(names)
    problems = [f"missing {name}" for name in required if name not in present]
    for label, pattern in patterns.items():
        if not any(pattern.search(name) for name in present):
            problems.append(f"missing {label} ({pattern.pattern})")
    problems.extend(f"unexpected file {name}" for name in sorted(present) if forbidden.search(name))
    return problems


def missing_ui_assets(index_html: str, names: Iterable[str], static_prefix: str) -> list[str]:
    """Files referenced by ``index.html`` that are not in the archive."""
    present = set(names)
    refs = sorted(set(ASSET_REF.findall(index_html)))
    return [
        f"index.html references missing {ref}"
        for ref in refs
        if f"{static_prefix}/{ref}" not in present
    ]


def _version_problem(found: str, expected: str | None, what: str) -> list[str]:
    if expected is not None and found != expected:
        return [f"{what} version is {found}, expected {expected}"]
    return []


def check_wheel(path: Path, expected_version: str | None = None) -> list[str]:
    """Problems found in the wheel at ``path`` (an empty list when it is fine)."""
    with zipfile.ZipFile(path) as wheel:
        names = [name for name in wheel.namelist() if not name.endswith("/")]
        problems = _problems_for_names(
            (n for n in names if ".dist-info/" not in n),
            WHEEL_REQUIRED,
            WHEEL_REQUIRED_PATTERNS,
            WHEEL_FORBIDDEN,
        )
        if f"{STATIC}/index.html" in names:
            index = wheel.read(f"{STATIC}/index.html").decode("utf-8")
            problems.extend(missing_ui_assets(index, names, STATIC))
        dist_info = [n for n in names if re.fullmatch(r"[^/]+\.dist-info/METADATA", n)]
        if len(dist_info) != 1:
            return [*problems, "the wheel must have exactly one .dist-info/METADATA"]
        metadata = wheel.read(dist_info[0]).decode("utf-8")
        version = _header(metadata, "Version")
        problems.extend(_version_problem(version or "?", expected_version, "wheel"))
        entry_points_name = dist_info[0].replace("METADATA", "entry_points.txt")
        entry_points = (
            wheel.read(entry_points_name).decode("utf-8") if entry_points_name in names else ""
        )
        sections = _sections(entry_points)
        for script in ENTRY_POINTS:
            if not re.search(rf"^{script}\s*=", sections.get("console_scripts", ""), re.MULTILINE):
                problems.append(f"missing console script {script!r}")
        for script in GUI_ENTRY_POINTS:
            if not re.search(rf"^{script}\s*=", sections.get("gui_scripts", ""), re.MULTILINE):
                problems.append(f"missing GUI script {script!r}")
    return problems


def _sections(ini: str) -> dict[str, str]:
    """The text of each ``[section]`` of an ``entry_points.txt``."""
    sections: dict[str, str] = {}
    name = ""
    for line in ini.splitlines():
        header = re.fullmatch(r"\s*\[([^\]]+)\]\s*", line)
        if header:
            name = header.group(1).strip()
            sections.setdefault(name, "")
        else:
            sections[name] = sections.get(name, "") + line + "\n"
    return sections


def check_sdist(path: Path, expected_version: str | None = None) -> list[str]:
    """Problems found in the sdist at ``path`` (an empty list when it is fine)."""
    with tarfile.open(path, "r:gz") as sdist:
        members = [m for m in sdist.getmembers() if m.isfile()]
        roots = {PurePosixPath(m.name).parts[0] for m in members}
        if len(roots) != 1:
            return [f"the sdist must have a single top folder, found {sorted(roots)}"]
        root = roots.pop()
        names = [PurePosixPath(m.name).relative_to(root).as_posix() for m in members]
        problems = _problems_for_names(
            names, SDIST_REQUIRED, SDIST_REQUIRED_PATTERNS, SDIST_FORBIDDEN
        )
        pkg_info = sdist.extractfile(f"{root}/PKG-INFO") if "PKG-INFO" in names else None
        if pkg_info is not None:
            version = _header(pkg_info.read().decode("utf-8"), "Version")
            problems.extend(_version_problem(version or "?", expected_version, "sdist"))
    return problems


def _header(metadata: str, name: str) -> str | None:
    match = re.search(rf"^{name}: (.+)$", metadata, re.MULTILINE)
    return match.group(1).strip() if match else None


def check_dist_dir(dist: Path, expected_version: str | None = None) -> list[str]:
    """Check the single wheel and the single sdist found in ``dist``."""
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    problems: list[str] = []
    if len(wheels) != 1:
        problems.append(f"expected one wheel in {dist}, found {len(wheels)}")
    if len(sdists) != 1:
        problems.append(f"expected one sdist in {dist}, found {len(sdists)}")
    if problems:
        return problems
    problems.extend(f"{wheels[0].name}: {p}" for p in check_wheel(wheels[0], expected_version))
    problems.extend(f"{sdists[0].name}: {p}" for p in check_sdist(sdists[0], expected_version))
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("dist", type=Path, help="Folder with the built wheel and sdist.")
    parser.add_argument("--version", help="Expected version (e.g. the tag without its 'v').")
    args = parser.parse_args(argv)
    problems = check_dist_dir(args.dist, args.version)
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if not problems:
        print(f"OK: the wheel and sdist in {args.dist} look right")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
