"""Runtime dependencies must not be GPL or AGPL (ADR 0006).

The check runs `pip-licenses` over the transitive closure of the runtime dependencies of
`openbooktranslation` (dev tools are excluded: they are not shipped).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, distribution

import pytest
from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

PROJECT = "openbooktranslation"
# pip-licenses prints package metadata: UTF-8 whatever the console code page (Windows).
UTF8_ENV = {**os.environ, "PYTHONUTF8": "1"}

# Permissive licenses accepted in the core (ADR 0006). Matched against each part of the
# license string reported by pip-licenses (SPDX expression, metadata or classifier).
ALLOWED = (
    "MIT",
    "MIT License",
    "BSD",
    "BSD License",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "Apache-2.0",
    "Apache Software License",
    "Apache License 2.0",
    "PSF-2.0",
    "PSF",  # pywin32 (claude-agent-sdk -> mcp, Windows only) spells the PSF license this way
    "Python Software Foundation License",
    "MPL-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)",
    "ISC",
    "ISC License",
    "ISC License (ISCL)",
    # Pillow (cover images, E11): the permissive HPND/MIT-CMU license (ADR 0008).
    "MIT-CMU",
    # cffi (keyring -> SecretStorage -> cryptography, E12 / ADR 0010): MIT No Attribution,
    # the MIT license without the notice requirement.
    "MIT-0",
)

COPYLEFT = re.compile(r"\b(A|L)?GPL|General Public License", re.IGNORECASE)


def runtime_closure(root: str = PROJECT) -> set[str]:
    """Canonical names of all runtime dependencies of `root`, transitively (no extras)."""
    env = {key: str(value) for key, value in default_environment().items()}
    env["extra"] = ""
    seen: set[str] = set()
    queue = [root]
    while queue:
        name = canonicalize_name(queue.pop())
        if name in seen:
            continue
        seen.add(name)
        try:
            requires = distribution(name).requires or []
        except PackageNotFoundError:  # optional platform-specific dep that is not installed
            continue
        for spec in requires:
            requirement = Requirement(spec)
            if requirement.marker is None or requirement.marker.evaluate(env):
                queue.append(requirement.name)
    seen.discard(canonicalize_name(root))
    return seen


def license_parts(license_string: str) -> list[str]:
    """Split "A; B" lists and SPDX "A OR B" / "A AND B" expressions into license names."""
    parts: list[str] = []
    for raw in re.split(r";| OR | AND ", license_string):
        part = raw.strip().lstrip("(")
        # drop the closing paren of an SPDX group, keep "ISC License (ISCL)" intact
        while part.endswith(")") and part.count(")") > part.count("("):
            part = part[:-1].rstrip()
        if part:
            parts.append(part)
    return parts


def is_copyleft(license_string: str) -> bool:
    return COPYLEFT.search(license_string) is not None


def is_allowed(license_string: str) -> bool:
    parts = license_parts(license_string)
    return bool(parts) and all(part in ALLOWED for part in parts)


@pytest.fixture(scope="module")
def runtime_licenses() -> dict[str, str]:
    packages = sorted(runtime_closure())
    output = subprocess.run(
        [
            sys.executable,
            "-m",
            "piplicenses",
            "--format=json",
            "--from=mixed",
            "--packages",
            *packages,
        ],
        check=True,
        capture_output=True,
        env=UTF8_ENV,
        encoding="utf-8",
    ).stdout
    return {canonicalize_name(row["Name"]): row["License"] for row in json.loads(output)}


def test_runtime_closure_contains_direct_dependencies() -> None:
    closure = runtime_closure()

    assert {"typer", "pydantic", "platformdirs", "pyyaml"} <= closure
    # dev-only tools are not runtime dependencies
    assert "pytest" not in closure
    assert "pip-licenses" not in closure


def test_every_runtime_dependency_was_checked(runtime_licenses: dict[str, str]) -> None:
    assert set(runtime_licenses) == runtime_closure()


def test_no_gpl_or_agpl_in_runtime_dependencies(runtime_licenses: dict[str, str]) -> None:
    offenders = {name: lic for name, lic in runtime_licenses.items() if is_copyleft(lic)}

    assert offenders == {}


def test_runtime_dependencies_use_allowed_licenses(runtime_licenses: dict[str, str]) -> None:
    offenders = {name: lic for name, lic in runtime_licenses.items() if not is_allowed(lic)}

    assert offenders == {}, "add an ADR before accepting these licenses (ADR 0006)"


# typst (PDF export, E16) is a core dependency. Its wheel declares
# ``License-Expression: Apache-2.0`` and ships the Apache-2.0 LICENSE of messense/typst-py; it
# has no Python dependencies. pip-licenses cannot see what its compiled extension bundles,
# reviewed by hand: Typst itself (Apache-2.0) and Rust crates (MIT, Apache-2.0, BSD, ISC,
# Zlib, Unicode-3.0, MPL-2.0; see the CycloneDX SBOM in the wheel), and the fonts Libertinus
# Serif (SIL OFL 1.1), New Computer Modern (GUST Font License, or GPL-3.0 with the font
# exception) and DejaVu Sans Mono (Bitstream Vera license). If the declared license changes,
# this test fails and the review must be done again.
TYPST_LICENSE = "Apache-2.0"


def test_typst_is_a_reviewed_core_dependency(runtime_licenses: dict[str, str]) -> None:
    assert "typst" in runtime_closure()
    assert runtime_licenses["typst"] == TYPST_LICENSE
    assert distribution("typst").requires in (None, [])


@pytest.mark.parametrize(
    ("license_string", "copyleft"),
    [
        ("GPL-3.0-or-later", True),
        ("GNU General Public License v3 (GPLv3)", True),
        ("AGPL-3.0", True),
        ("GNU Affero General Public License v3", True),
        ("LGPL-2.1-only", True),
        ("MIT", False),
        ("Apache-2.0", False),
        ("BSD License", False),
    ],
)
def test_copyleft_detection(license_string: str, copyleft: bool) -> None:
    assert is_copyleft(license_string) is copyleft


@pytest.mark.parametrize(
    ("license_string", "allowed"),
    [
        ("MIT", True),
        ("MIT License", True),
        ("Apache-2.0 OR BSD-3-Clause", True),
        ("(MIT OR Apache-2.0)", True),
        ("ISC License; ISC License (ISCL)", True),
        ("BSD License; MIT License", True),
        ("UNKNOWN", False),
        ("", False),
        ("GPL-3.0", False),
    ],
)
def test_allowlist(license_string: str, allowed: bool) -> None:
    assert is_allowed(license_string) is allowed


# ---------------------------------------------------------------- the pdf extra (ADR 0007)

# More spellings of permissive licenses, found in the closure of the pdf extra (ADR 0007).
PDF_EXTRA_ALLOWED = (
    "Apache",
    "Apache 2.0",
    "Apache 2.0 License",
    "Apache-2.0 WITH LLVM-exception",
    "3-Clause BSD License",
    "0BSD",
    "BSL-1.0",
    "CC0-1.0",
    "CNRI-Python",
    "MIT-0",
    "MIT-CMU",
    "PSFL",
    "Zlib",
)
# Free-text license fields reviewed by hand (ADR 0007). The quoted text must still be in the
# field, so a change of license shows up here.
PDF_EXTRA_REVIEWED = {
    # BSD-3-Clause; the wheels bundle libgfortran under the GCC Runtime Library Exception.
    "scipy": "GPL-3.0-or-later WITH GCC-exception-3.1",
    # PDFium's bundled libraries are permissive (BSD, MIT, zlib, FreeType License).
    "pypdfium2": "BSD-3-Clause, Apache-2.0, dependency licenses",
}

requires_pdf_extra = pytest.mark.skipif(
    importlib.util.find_spec("docling") is None, reason="the pdf extra is not installed"
)


def extra_closure(root: str, extra: str) -> set[str]:
    """Canonical names of what ``root[extra]`` adds to the runtime closure, following the
    extras its requirements ask for (``docling-slim[format-pdf,...]``)."""
    base = {key: str(value) for key, value in default_environment().items()}
    seen: set[str] = set()
    done: set[tuple[str, frozenset[str]]] = set()
    queue: list[tuple[str, frozenset[str]]] = [(root, frozenset({extra}))]
    while queue:
        name, extras = queue.pop()
        name = canonicalize_name(name)
        if (name, extras) in done:
            continue
        done.add((name, extras))
        seen.add(name)
        try:
            requires = distribution(name).requires or []
        except PackageNotFoundError:
            continue
        for spec in requires:
            requirement = Requirement(spec)
            marker = requirement.marker
            if marker is None or any(
                marker.evaluate({**base, "extra": wanted}) for wanted in ("", *sorted(extras))
            ):
                queue.append((requirement.name, frozenset(requirement.extras)))
    seen.discard(canonicalize_name(root))
    return seen - runtime_closure(root)


def licenses_of(packages: set[str]) -> dict[str, str]:
    command = [sys.executable, "-m", "piplicenses", "--format=json", "--from=mixed", "--packages"]
    output = subprocess.run(
        [*command, *sorted(packages)],
        check=True,
        capture_output=True,
        env=UTF8_ENV,
        encoding="utf-8",
    ).stdout
    return {canonicalize_name(row["Name"]): row["License"] for row in json.loads(output)}


def test_the_core_does_not_need_the_pdf_extra() -> None:
    closure = runtime_closure()

    assert not {"docling-slim", "docling", "torch", "torchvision", "onnxruntime"} & closure


@requires_pdf_extra
def test_pdf_extra_dependencies_are_permissive() -> None:
    added = extra_closure(PROJECT, "pdf")
    assert {"docling-slim", "torch", "pypdfium2", "rapidocr", "onnxruntime"} <= added
    licenses = licenses_of(added)
    assert set(licenses) == added

    offenders: dict[str, str] = {}
    for name, license_string in licenses.items():
        if name in PDF_EXTRA_REVIEWED:
            if PDF_EXTRA_REVIEWED[name] not in license_string:
                offenders[name] = license_string[:200]
            continue
        parts = [p.strip() for part in license_parts(license_string) for p in part.split(" AND ")]
        if is_copyleft(license_string) or not all(
            part in ALLOWED or part in PDF_EXTRA_ALLOWED for part in parts if part
        ):
            offenders[name] = license_string

    assert offenders == {}, "review these licenses in an ADR before accepting them"
