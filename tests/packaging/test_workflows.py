"""The workflows keep the shape E10 asks for: the release (tag → CI → build → smoke → publish)
and the platforms CI covers (Linux, Windows and macOS)."""

from __future__ import annotations

import json
import re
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


def matrix_include(expression: str, event: str) -> list[dict[str, str]]:
    """Evaluate ``${{ fromJSON(github.event_name == 'X' && 'A' || 'B') }}`` for ``event``."""
    match = re.fullmatch(
        r"\$\{\{ fromJSON\(github\.event_name == '(\w+)' && '([^']*)' \|\| '([^']*)'\) \}\}",
        expression,
    )
    assert match, expression
    when, chosen, otherwise = match.groups()
    return json.loads(chosen if event == when else otherwise)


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
    assert ci[True]["push"] == {"branches": ["main"]}


def test_ci_runs_once_per_commit() -> None:
    # Pull requests and main (and by hand); a push to a pull request's branch would run it twice.
    triggers = load("ci.yml")[True]
    assert set(triggers) == {"push", "pull_request", "workflow_dispatch", "workflow_call"}
    assert triggers["push"] == {"branches": ["main"]}
    assert load("installer-lint.yml")[True]["push"]["branches"] == ["main"]


def test_every_ci_job_has_a_timeout() -> None:
    for name, job in load("ci.yml")["jobs"].items():
        assert isinstance(job.get("timeout-minutes"), int), name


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


# ---------------------------------------------------------------- platforms (E10 follow-up, E14)


def test_ci_runs_lint_types_and_tests_on_linux_windows_and_macos() -> None:
    python = load("ci.yml")["jobs"]["python"]
    assert python["runs-on"] == "${{ matrix.os }}"
    assert python["strategy"]["fail-fast"] is False
    matrix = python["strategy"]["matrix"]
    # every supported Python on Linux, the oldest one on Windows and macOS
    assert matrix["os"] == ["ubuntu-latest"]
    assert matrix["python-version"] == ["3.12", "3.13"]
    windows = {"os": "windows-latest", "python-version": "3.12"}
    macos = {"os": "macos-latest", "python-version": "3.12"}
    # macOS everywhere but in pull requests (main, by hand, releases)
    assert matrix_include(matrix["include"], "pull_request") == [windows]
    for event in ("push", "workflow_dispatch"):
        assert matrix_include(matrix["include"], event) == [windows, macos]
    text = steps_text(python)
    for command in ("ruff check", "ruff format --check", "pyright", "pytest"):
        assert f"uv run {command}" in text


def test_ci_builds_and_smoke_tests_the_package_on_linux_and_windows() -> None:
    package = load("ci.yml")["jobs"]["package"]
    assert package["runs-on"] == "${{ matrix.os }}"
    assert package["strategy"]["fail-fast"] is False
    assert package["strategy"]["matrix"] == {"os": ["ubuntu-latest", "windows-latest"]}
    # one artifact per OS: matrix legs must not upload under the same name
    [upload] = [s for s in package["steps"] if "upload-artifact" in str(s.get("uses", ""))]
    assert upload["with"]["name"] == "dist-${{ matrix.os }}"


@pytest.mark.parametrize("job", ["web", "detect", "e2e", "epubcheck", "pdf"])
def test_the_other_ci_jobs_stay_on_linux(job: str) -> None:
    assert load("ci.yml")["jobs"][job]["runs-on"] == "ubuntu-latest"


def test_release_smoke_tests_the_wheel_on_linux_macos_and_windows(
    release: dict[Any, Any],
) -> None:
    smoke = release["jobs"]["smoke"]
    assert smoke["runs-on"] == "${{ matrix.os }}"
    assert smoke["strategy"]["matrix"] == {
        "os": ["ubuntu-latest", "macos-latest", "windows-latest"],
        "python-version": ["3.12", "3.13"],
    }
    assert '--python "${{ matrix.python-version }}"' in steps_text(smoke)
