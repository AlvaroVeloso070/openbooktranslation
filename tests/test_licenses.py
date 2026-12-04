"""Runtime dependencies must not be GPL or AGPL (ADR 0006).

The check runs `pip-licenses` over the transitive closure of the runtime dependencies of
`openbooktranslation` (dev tools are excluded: they are not shipped).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, distribution

import pytest
from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

PROJECT = "openbooktranslation"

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
    "Python Software Foundation License",
    "MPL-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)",
    "ISC",
    "ISC License",
    "ISC License (ISCL)",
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
        text=True,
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
