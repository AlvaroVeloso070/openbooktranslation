"""Release notes from CHANGELOG.md (scripts/release_notes.py)."""

from __future__ import annotations

from pathlib import Path

import pytest
from release_notes import MissingSectionError, is_pre_release, main, release_notes, sections

REPO_ROOT = Path(__file__).resolve().parents[2]

CHANGELOG = """# Changelog

Intro text.

## [Unreleased]

### Added
- Something new.

## [0.2.0rc1] - 2027-01-10

### Fixed
- A release-candidate fix.

## [0.1.0] - 2026-12-20

### Added
- First release.

## [0.0.9] - 2026-11-01

[Unreleased]: https://example.org/compare/v0.1.0...HEAD
[0.1.0]: https://example.org/releases/v0.1.0
"""


def test_sections_are_split_by_version() -> None:
    found = sections(CHANGELOG)

    assert list(found) == ["Unreleased", "0.2.0rc1", "0.1.0", "0.0.9"]
    assert found["0.1.0"] == "### Added\n- First release."
    assert found["0.0.9"] == ""  # the link references are not part of the last section


def test_a_final_version_uses_its_section() -> None:
    assert release_notes(CHANGELOG, "0.1.0") == "### Added\n- First release.\n"


def test_a_pre_release_uses_its_own_section_first() -> None:
    assert release_notes(CHANGELOG, "0.2.0rc1") == "### Fixed\n- A release-candidate fix.\n"


@pytest.mark.parametrize("version", ["0.1.0rc2", "0.1.0b1", "0.1.0a3"])
def test_a_pre_release_falls_back_to_the_final_version(version: str) -> None:
    assert release_notes(CHANGELOG, version) == "### Added\n- First release.\n"


@pytest.mark.parametrize("version", ["0.3.0", "0.3.0rc1", "0.0.9", "Unreleased-typo"])
def test_a_missing_or_empty_section_is_an_error(version: str) -> None:
    with pytest.raises(MissingSectionError, match="no non-empty section"):
        release_notes(CHANGELOG, version)


@pytest.mark.parametrize(
    ("version", "pre"),
    [("0.1.0", False), ("0.1.0rc1", True), ("1.0.0b2", True), ("2.0a1", True), ("0.1.dev3", False)],
)
def test_pre_release_detection(version: str, pre: bool) -> None:
    assert is_pre_release(version) is pre


def test_main_prints_the_notes_or_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG, encoding="utf-8")

    assert main(["0.1.0", "--changelog", str(changelog)]) == 0
    assert capsys.readouterr().out == "### Added\n- First release.\n"

    assert main(["9.9.9", "--changelog", str(changelog)]) == 1
    assert "add '## [9.9.9] - YYYY-MM-DD'" in capsys.readouterr().err


def test_the_project_changelog_follows_the_format() -> None:
    found = sections((REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))

    assert "Unreleased" in found
    assert all(version == "Unreleased" or version[0].isdigit() for version in found)
