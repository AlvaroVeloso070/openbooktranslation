"""Shared test configuration.

- The network is disabled for every test (``--disable-socket`` in ``pyproject.toml``).
- ``live`` tests are skipped unless ``OBT_LIVE_TESTS=1``; when enabled, they may use the network.
- ``epubcheck`` tests are skipped unless epubcheck is available (``EPUBCHECK_JAR`` or on PATH).
- ``pdf`` tests (real docling conversions) are skipped unless ``OBT_PDF_TESTS=1`` and the ``pdf``
  extra is installed; when enabled, they may use the network (docling downloads its models on
  first use) and ignore deprecation warnings raised inside docling's own code.
- Each test gets an isolated data directory, and the user's environment cannot leak in.
- Hypothesis profiles: ``dev`` (default) and ``ci`` (derandomized, for reproducible CI runs),
  selected with ``HYPOTHESIS_PROFILE``.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import settings as hypothesis_settings

from openbooktranslation.logging import shutdown_logging

pytest_plugins = ["pytester"]

LIVE_ENV = "OBT_LIVE_TESTS"
PDF_ENV = "OBT_PDF_TESTS"
OBT_ENV_VARS = ("OBT_DATA_DIR", "OBT_LOG_LEVEL", "OBT_HOST", "OBT_PORT")

hypothesis_settings.register_profile("dev", deadline=None)
hypothesis_settings.register_profile("ci", deadline=None, derandomize=True, print_blob=True)
hypothesis_settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


def live_tests_enabled() -> bool:
    return os.environ.get(LIVE_ENV) == "1"


def pdf_tests_enabled() -> bool:
    return os.environ.get(PDF_ENV) == "1" and importlib.util.find_spec("docling") is not None


def epubcheck_available() -> bool:
    return bool(os.environ.get("EPUBCHECK_JAR")) or shutil.which("epubcheck") is not None


def pytest_configure(config: pytest.Config) -> None:
    # The coverage gate applies to the full default suite. A marker-selected run
    # (e.g. `pytest -m live`) only exercises a slice of the code, so drop the gate there.
    if config.getoption("markexpr", default=""):
        cov_plugin = config.pluginmanager.get_plugin("_cov")
        options = getattr(cov_plugin, "options", None)
        if options is not None:
            options.cov_fail_under = None


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    # An opt-in marker suite with no tests yet (e.g. `pytest -m epubcheck` before E01) is a pass.
    if exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED and session.config.getoption(
        "markexpr", default=""
    ):
        session.exitstatus = pytest.ExitCode.OK


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    skip_live = pytest.mark.skip(reason=f"live test: set {LIVE_ENV}=1 to run")
    skip_epubcheck = pytest.mark.skip(reason="epubcheck not available (EPUBCHECK_JAR or PATH)")
    skip_pdf = pytest.mark.skip(reason=f"pdf test: install the pdf extra and set {PDF_ENV}=1")
    run_live = live_tests_enabled()
    run_epubcheck = epubcheck_available()
    run_pdf = pdf_tests_enabled()
    for item in items:
        if item.get_closest_marker("live") is not None:
            if run_live:
                item.add_marker(pytest.mark.enable_socket)
            else:
                item.add_marker(skip_live)
        if item.get_closest_marker("epubcheck") is not None and not run_epubcheck:
            item.add_marker(skip_epubcheck)
        if item.get_closest_marker("pdf") is not None:
            if run_pdf:
                item.add_marker(pytest.mark.enable_socket)
                item.add_marker(pytest.mark.filterwarnings("ignore::DeprecationWarning"))
            else:
                item.add_marker(skip_pdf)


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep the developer's OBT_* settings out of tests and clean up logging handlers."""
    for name in OBT_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    yield
    shutdown_logging()


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    """A fresh, empty data directory."""
    path = tmp_path / "data"
    path.mkdir()
    return path
