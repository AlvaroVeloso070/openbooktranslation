"""Shared test configuration.

- The network is disabled for every test (``--disable-socket`` in ``pyproject.toml``). On
  Windows, ``socket.socketpair()`` is let through (asyncio's event loops need it there; see
  ``tests/helpers/socketpair.py``).
- ``live`` tests are skipped unless ``OBT_LIVE_TESTS=1``; when enabled, they may use the network.
- ``epubcheck`` tests are skipped unless epubcheck is available (``EPUBCHECK_JAR`` or on PATH).
- ``pdf`` tests (real docling conversions) are skipped unless ``OBT_PDF_TESTS=1`` and the ``pdf``
  extra is installed; when enabled, they may use the network (docling downloads its models on
  first use) and ignore deprecation warnings raised inside docling's own code.
- ``embed`` tests (real in-process embedding models, E17) are skipped unless
  ``OBT_EMBED_TESTS=1`` and the ``embed`` extra is installed; when enabled, they may use the
  network (the model is downloaded once into the user's models folder).
- Each test gets an isolated data directory, and the user's environment cannot leak in.
- Hypothesis profiles: ``dev`` (default) and ``ci`` (derandomized, for reproducible CI runs),
  selected with ``HYPOTHESIS_PROFILE``.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import shutil
import socket
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

# CLI output must be plain text whatever the runner's terminal is. GitHub Actions sets
# GITHUB_ACTIONS, which makes Typer force a rich terminal and split words like "--data-dir"
# with ANSI codes. Typer reads these at import time, so scrub them before anything imports it.
for _name in ("FORCE_COLOR", "PY_COLORS", "TTY_COMPATIBLE", "TTY_INTERACTIVE"):
    os.environ.pop(_name, None)
os.environ["NO_COLOR"] = "1"
os.environ["_TYPER_FORCE_DISABLE_TERMINAL"] = "1"
# Subprocesses started by tests (`obt serve`, packaging smoke tests) must not reach the real OS
# keychain either: keyring's null backend is refused as "no keychain" (ADR 0010).
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"

import keyring  # noqa: E402
import keyring.backend  # noqa: E402
import keyring.core  # noqa: E402
import pytest  # noqa: E402
from hypothesis import settings as hypothesis_settings  # noqa: E402

from openbooktranslation import cli  # noqa: E402
from openbooktranslation.engines import credentials, locate, ollama  # noqa: E402
from openbooktranslation.engines.install import runner as install_runner  # noqa: E402
from openbooktranslation.engines.install import start as install_start  # noqa: E402
from openbooktranslation.engines.install import terminal as install_terminal  # noqa: E402
from openbooktranslation.logging import shutdown_logging  # noqa: E402
from tests.helpers.keychain import MEMORY_BACKEND_NAME, MemoryKeyring  # noqa: E402
from tests.helpers.socketpair import allow_socketpair  # noqa: E402

if sys.platform == "win32":
    socket.socketpair = allow_socketpair(socket.socketpair)

pytest_plugins = ["pytester"]

LIVE_ENV = "OBT_LIVE_TESTS"
PDF_ENV = "OBT_PDF_TESTS"
EMBED_ENV = "OBT_EMBED_TESTS"
OBT_ENV_VARS = (
    "OBT_DATA_DIR",
    "OBT_LOG_LEVEL",
    "OBT_HOST",
    "OBT_PORT",
    "OBT_PDF_READER",
    "OBT_MODELS_DIR",
)

hypothesis_settings.register_profile("dev", deadline=None)
hypothesis_settings.register_profile("ci", deadline=None, derandomize=True, print_blob=True)
hypothesis_settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


def live_tests_enabled() -> bool:
    return os.environ.get(LIVE_ENV) == "1"


def pdf_tests_enabled() -> bool:
    return os.environ.get(PDF_ENV) == "1" and importlib.util.find_spec("docling") is not None


def embed_tests_enabled() -> bool:
    return os.environ.get(EMBED_ENV) == "1" and importlib.util.find_spec("onnxruntime") is not None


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
    skip_embed = pytest.mark.skip(
        reason=f"embed test: install the embed extra and set {EMBED_ENV}=1"
    )
    run_pdf = pdf_tests_enabled()
    run_embed = embed_tests_enabled()
    for item in items:
        if item.get_closest_marker("embed") is not None:
            item.add_marker(pytest.mark.enable_socket if run_embed else skip_embed)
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


@pytest.fixture(autouse=True)
def _no_loaded_ollama_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts with no Ollama model recorded as loaded (``release_loaded_models``,
    run by every app shutdown, would otherwise unload models of earlier tests)."""
    monkeypatch.setattr(ollama, "_loaded", {})


@pytest.fixture(autouse=True)
def _no_installed_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    """The developer's own ``ollama`` command is never found: an Ollama that does not answer
    is "not installed" unless a test says otherwise (``locate=`` or its own patch)."""
    monkeypatch.setattr(ollama, "find_ollama", lambda env=None: None)


@pytest.fixture(autouse=True)
def _no_standard_tool_locations(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tool lookup (``engines/locate.py``) must not find the developer's own ``claude``,
    ``codex`` or ``gemini`` outside ``PATH``: the standard locations point into an empty tree.
    Tests of those locations inject their own ``home``/``root``/``env``."""
    empty = tmp_path_factory.getbasetemp() / "no-standard-tools"
    monkeypatch.setattr(locate, "default_home", lambda: empty / "home")
    monkeypatch.setattr(locate, "default_root", lambda: empty / "root")
    for name in locate.LOOKUP_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _no_real_installers_or_terminals(monkeypatch: pytest.MonkeyPatch) -> None:
    """E15: no test may run a real installer, open a real terminal window or start Ollama. The
    install runner only starts this Python (the fake installers are ``python -c``); opening a
    terminal, starting Ollama and ``obt engines install``'s foreground run fail unless a test
    replaces them."""
    real_spawn = install_runner.spawn_process

    async def python_only(*args: str, **kwargs: Any) -> asyncio.subprocess.Process:
        if not args or args[0] != sys.executable:
            raise AssertionError(f"a test tried to run a real installer: {args[:1]}")
        return await real_spawn(*args, **kwargs)

    def no_terminal(args: list[str], **_kwargs: object) -> object:
        raise AssertionError(f"a test tried to open a real terminal: {args[:1]}")

    def no_start(args: list[str], **_kwargs: object) -> object:
        raise AssertionError(f"a test tried to start a real program: {args[:1]}")

    def no_installer(argv: list[str], _env: dict[str, str], _stdin: str | None = None) -> int:
        raise AssertionError(f"a test tried to run a real installer: {argv[:1]}")

    monkeypatch.setattr(install_runner, "spawn_process", python_only)
    monkeypatch.setattr(install_terminal, "_popen", no_terminal)
    monkeypatch.setattr(install_start, "_popen", no_start)
    monkeypatch.setattr(cli, "run_installer", no_installer)


def _no_real_keychain(*_args: object, **_kwargs: object) -> object:
    raise AssertionError("a test tried to load a real keyring backend (use memory_keyring)")


@pytest.fixture(autouse=True, scope="session")
def _session_keyring() -> Iterator[None]:
    """For the whole run: an in-memory keyring, and loading a real backend fails."""
    keyring.set_keyring(MemoryKeyring())
    patcher = pytest.MonkeyPatch()
    patcher.setattr(keyring.core, "init_backend", _no_real_keychain)
    patcher.setattr(keyring.backend, "get_all_keyring", _no_real_keychain)
    yield
    patcher.undo()


@pytest.fixture(autouse=True)
def memory_keyring(_session_keyring: None, monkeypatch: pytest.MonkeyPatch) -> MemoryKeyring:
    """A fresh, empty in-memory keychain for every test, accepted as a secure backend."""
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    monkeypatch.setitem(credentials.SECURE_BACKENDS, MemoryKeyring.__module__, MEMORY_BACKEND_NAME)
    return backend


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    """A fresh, empty data directory."""
    path = tmp_path / "data"
    path.mkdir()
    return path
