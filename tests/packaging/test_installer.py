"""The installer scripts and their workflows (E14-3): release.yml attaches the scripts and runs
the installer end-to-end workflow before publishing; the scripts keep their options and stay
clean for shellcheck (when it is installed here; CI always runs it)."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
INSTALL_SH = ROOT / "scripts" / "install" / "install.sh"
INSTALL_PS1 = ROOT / "scripts" / "install" / "install.ps1"
LATEST = "https://github.com/AlvaroVeloso070/openbooktranslation/releases/latest/download"


def load(name: str) -> dict[Any, Any]:
    data = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def steps_text(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) + str(step.get("uses", "")) for step in job["steps"])


def test_the_release_attaches_both_installer_scripts() -> None:
    job = load("release.yml")["jobs"]["github-release"]
    text = steps_text(job)

    assert "actions/checkout" in text
    assert "scripts/install/install.sh scripts/install/install.ps1" in text
    assert text.index("gh release create") < text.index("scripts/install/install.sh")


def test_the_release_runs_the_installer_e2e_before_publishing() -> None:
    jobs = load("release.yml")["jobs"]

    assert jobs["installer-e2e"]["uses"] == "./.github/workflows/installer-e2e.yml"
    for job in ("publish-pypi", "publish-testpypi"):
        assert "installer-e2e" in jobs[job]["needs"]


@pytest.mark.parametrize("windows", [False, True])
def test_the_installer_e2e_never_lets_the_installer_open_the_app(
    windows: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check starts the app itself; one opened by the installer races it (the v0.1.0 release
    run failed on Windows: a second app kept obt.exe busy during the update)."""
    spec = importlib.util.spec_from_file_location(
        "installer_e2e", ROOT / "scripts" / "installer_e2e.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "WINDOWS", windows)

    command = module.installer_command({"PATH": ""})

    assert command[-1] == ("-NoLaunch" if windows else "--no-launch")
    assert command[-2].endswith("install.ps1" if windows else "install.sh")


def test_the_installer_e2e_workflow() -> None:
    workflow = load("installer-e2e.yml")
    triggers = workflow[True]  # PyYAML reads `on` as True

    assert set(triggers) == {"workflow_dispatch", "workflow_call"}
    e2e = workflow["jobs"]["e2e"]
    assert e2e["strategy"]["matrix"]["os"] == ["ubuntu-latest", "macos-latest", "windows-latest"]
    assert "scripts/installer_e2e.py" in steps_text(e2e)
    assert set(e2e["needs"]) == {"lint", "wheels"}
    wheels = steps_text(workflow["jobs"]["wheels"])
    assert "SETUPTOOLS_SCM_PRETEND_VERSION=99.0.0" in wheels
    assert "SETUPTOOLS_SCM_PRETEND_VERSION=99.0.1" in wheels
    assert workflow["jobs"]["lint"]["uses"] == "./.github/workflows/installer-lint.yml"


def test_the_installer_lint_workflow() -> None:
    workflow = load("installer-lint.yml")
    jobs = workflow["jobs"]

    assert "shellcheck" in steps_text(jobs["shellcheck"])
    assert "scripts/install/install.sh" in steps_text(jobs["shellcheck"])
    analyzer = steps_text(jobs["psscriptanalyzer"])
    assert "Invoke-ScriptAnalyzer -Path scripts/install/install.ps1" in analyzer
    assert jobs["psscriptanalyzer"]["runs-on"] == "windows-latest"
    assert "workflow_call" in workflow[True]


@pytest.mark.parametrize("script", [INSTALL_SH, INSTALL_PS1])
def test_the_scripts_install_with_uv_and_record_the_install(script: Path) -> None:
    text = script.read_text(encoding="utf-8")

    assert "tool install --python" in text
    assert "--upgrade" in text
    assert "OBT_INSTALL_SPEC" in text
    assert "record-install --uv-path" in text
    assert "shortcuts install" in text
    assert "https://astral.sh/uv/install" in text
    assert "launch" in text
    assert text.isascii() or script.suffix == ".sh"  # Windows PowerShell 5.1 reads ANSI


def test_install_sh_is_posix_sh() -> None:
    assert INSTALL_SH.read_text(encoding="utf-8").startswith("#!/bin/sh\n")
    assert INSTALL_SH.stat().st_mode & 0o111 or sys.platform == "win32"


@pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX shell")
def test_install_sh_options() -> None:
    help_text = subprocess.run(
        ["sh", str(INSTALL_SH), "--help"], capture_output=True, text=True, check=True
    ).stdout
    for option in ("--with", "--no-launch", "--no-desktop"):
        assert option in help_text

    bad = subprocess.run(["sh", str(INSTALL_SH), "--bogus"], capture_output=True, text=True)
    assert bad.returncode == 1
    assert "unknown option: --bogus" in bad.stderr

    bad = subprocess.run(
        ["sh", str(INSTALL_SH), "--with", "pdf;rm"], capture_output=True, text=True
    )
    assert bad.returncode == 1


def test_install_ps1_options() -> None:
    text = INSTALL_PS1.read_text(encoding="utf-8")

    for option in ("[string]$With", "[switch]$NoLaunch", "[switch]$NoDesktop"):
        assert option in text
    for variable in ("OBT_INSTALL_WITH", "OBT_NO_LAUNCH", "OBT_NO_DESKTOP"):
        assert variable in text
    assert "obt-app.exe" in text  # no console window when uv exposes the GUI script


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck is not installed")
def test_shellcheck_is_clean() -> None:
    result = subprocess.run(
        ["shellcheck", "--shell=sh", "--severity=style", str(INSTALL_SH)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("name", ["install.sh", "install.ps1"])
def test_the_docs_lead_with_the_one_liners(name: str) -> None:
    for doc in ("README.md", "docs/user-guide.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        assert f"{LATEST}/{name}" in text, doc
