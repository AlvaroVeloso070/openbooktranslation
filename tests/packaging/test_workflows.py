"""The release workflow keeps the shape E10 asks for (tag → CI → build → smoke → publish)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def load(name: str) -> dict[Any, Any]:
    data = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


@pytest.fixture(scope="module")
def release() -> dict[Any, Any]:
    return load("release.yml")


def steps_text(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) + str(step.get("uses", "")) for step in job["steps"])


def test_release_runs_on_version_tags_only(release: dict[Any, Any]) -> None:
    # PyYAML reads the `on` key as True.
    assert release[True] == {"push": {"tags": ["v*"]}}
    assert release["permissions"] == {"contents": "read"}


def test_release_runs_the_full_ci_first(release: dict[Any, Any]) -> None:
    jobs = release["jobs"]
    assert jobs["ci"]["uses"] == "./.github/workflows/ci.yml"
    assert jobs["build"]["needs"] == "ci"
    ci = load("ci.yml")
    assert "workflow_call" in ci[True]
    # CI on tags only runs through the release workflow.
    assert ci[True]["push"] == {"branches": ["**"]}


def test_release_builds_the_ui_before_the_package_and_checks_the_version(
    release: dict[Any, Any],
) -> None:
    text = steps_text(release["jobs"]["build"])
    assert text.index("pnpm -C web build") < text.index("uv build")
    assert "scripts/check_dist.py dist/ --version" in text
    assert "scripts/release_notes.py" in text


def test_release_smoke_tests_the_wheel_against_the_tag(release: dict[Any, Any]) -> None:
    smoke = release["jobs"]["smoke"]
    assert smoke["needs"] == "build"
    assert "scripts/wheel_smoke.py dist/" in steps_text(smoke)
    assert "--expect-version" in steps_text(smoke)


@pytest.mark.parametrize(
    ("job", "environment"), [("publish-pypi", "pypi"), ("publish-testpypi", "testpypi")]
)
def test_publishing_uses_trusted_publishing_after_the_smoke_test(
    release: dict[Any, Any], job: str, environment: str
) -> None:
    publish = release["jobs"][job]
    assert publish["needs"] == ["build", "smoke", "installer-e2e"]
    assert publish["environment"]["name"] == environment
    assert publish["permissions"] == {"id-token": "write"}
    assert "pypa/gh-action-pypi-publish@release/v1" in steps_text(publish)
    # No stored token: trusted publishing only.
    assert "password" not in str(publish)


def test_the_github_release_carries_the_changelog_section(release: dict[Any, Any]) -> None:
    job = release["jobs"]["github-release"]
    assert job["permissions"] == {"contents": "write"}
    assert "--notes-file release-notes.md" in steps_text(job)


def test_ci_builds_checks_and_smoke_tests_the_package() -> None:
    package = load("ci.yml")["jobs"]["package"]
    text = steps_text(package)
    assert text.index("pnpm -C web build") < text.index("uv build")
    assert "scripts/check_dist.py dist/" in text
    assert "scripts/wheel_smoke.py dist/" in text
