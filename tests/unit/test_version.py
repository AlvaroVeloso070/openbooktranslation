from __future__ import annotations

import runpy
from importlib.metadata import version

import pytest
from typer.testing import CliRunner

import openbooktranslation
from openbooktranslation.cli import app

runner = CliRunner()


def test_version_matches_package_metadata() -> None:
    assert openbooktranslation.__version__ == version("openbooktranslation")


def test_version_command_prints_version() -> None:
    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert result.stdout.strip() == f"obt {openbooktranslation.__version__}"


def test_version_flag_prints_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert openbooktranslation.__version__ in result.stdout


def test_python_dash_m_entry_point(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["obt", "version"])

    with pytest.raises(SystemExit) as exc_info:
        runpy.run_module("openbooktranslation", run_name="__main__")

    assert exc_info.value.code == 0
    assert openbooktranslation.__version__ in capsys.readouterr().out
