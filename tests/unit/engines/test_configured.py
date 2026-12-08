"""``configured()``: whether an engine looks set up, without a health check (``SetupAware``).

Nothing is sent anywhere: the CLI engines only look for their command, the API engine for a key
variable or a key in the (in-memory) keychain, Ollama for its command. The credential guard of
this folder fails any read under ``~/.claude``, ``~/.codex`` or ``~/.gemini``.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from openbooktranslation.engines import credentials
from openbooktranslation.engines.anthropic_api import AnthropicApiEngine
from openbooktranslation.engines.base import SetupAware, engine_configured
from openbooktranslation.engines.claude_subscription import ClaudeSubscriptionEngine
from openbooktranslation.engines.codex_cli import CodexCliEngine
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.gemini_cli import GeminiCliEngine
from openbooktranslation.engines.ollama import OllamaEngine
from tests.engine_mocks import which_missing
from tests.helpers.keychain import MemoryKeyring

FAKE_KEY = "sk-ant-api03-test-not-a-real-key-0000"

CliEngine = Callable[..., Any]
CLI_ENGINES: list[tuple[CliEngine, str]] = [
    (ClaudeSubscriptionEngine, "claude"),
    (CodexCliEngine, "codex"),
    (GeminiCliEngine, "gemini"),
]


def make_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.mark.parametrize(("factory", "command"), CLI_ENGINES)
def test_a_cli_engine_is_configured_when_its_command_is_found(
    factory: CliEngine, command: str
) -> None:
    found = factory(which=lambda name: f"/opt/tools/{name}" if name == command else None)
    missing = factory(which=which_missing)

    assert isinstance(found, SetupAware)
    assert found.configured() is True
    assert missing.configured() is False


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX execute bit")
@pytest.mark.parametrize(("factory", "command"), CLI_ENGINES)
def test_a_cli_engine_follows_its_cli_path_setting(
    factory: CliEngine, command: str, tmp_path: Path
) -> None:
    tool = make_executable(tmp_path / "custom" / command)

    assert factory(cli_path=str(tool), which=which_missing).configured() is True
    assert factory(cli_path=str(tool.parent), which=which_missing).configured() is True
    assert factory(cli_path=str(tmp_path / "nowhere"), which=which_missing).configured() is False


def test_the_api_engine_is_configured_by_the_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    engine = AnthropicApiEngine()
    assert engine.configured() is False

    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)

    assert engine.configured() is True


def test_the_api_engine_is_configured_by_a_key_in_the_keychain(
    monkeypatch: pytest.MonkeyPatch, memory_keyring: MemoryKeyring
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    credentials.save_api_key("anthropic-api", FAKE_KEY)

    assert AnthropicApiEngine().configured() is True

    credentials.delete_api_key("anthropic-api")
    assert AnthropicApiEngine().configured() is False


def test_a_locked_keychain_means_not_configured_and_says_nothing_of_the_key(
    monkeypatch: pytest.MonkeyPatch,
    memory_keyring: MemoryKeyring,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    credentials.save_api_key("anthropic-api", FAKE_KEY)
    memory_keyring.fail_with = RuntimeError(f"locked {FAKE_KEY}")

    assert AnthropicApiEngine().configured() is False
    assert FAKE_KEY not in caplog.text


def test_has_api_key_only_checks_the_variable_is_present() -> None:
    assert credentials.has_api_key("anthropic-api", env={"ANTHROPIC_API_KEY": ""}) is True
    assert credentials.has_api_key("anthropic-api", env={}) is False


def test_ollama_is_configured_when_its_command_is_found() -> None:
    installed = OllamaEngine(env={}, locate=lambda: "/usr/local/bin/ollama")
    missing = OllamaEngine(env={}, locate=lambda: None)

    assert installed.configured() is True
    assert missing.configured() is False


def test_ollama_on_another_computer_is_unknown_without_its_command() -> None:
    remote = OllamaEngine(env={"OLLAMA_HOST": "gpu-box.lan:11434"}, locate=lambda: None)
    local = OllamaEngine(env={"OLLAMA_HOST": "localhost:11500"}, locate=lambda: None)

    assert remote.configured() is None
    assert local.configured() is False


def test_the_fake_engine_is_not_offered_as_configured_unless_asked() -> None:
    assert FakeEngine().configured() is False
    assert FakeEngine(configured=True).configured() is True


def test_engine_configured_is_none_for_engines_that_cannot_tell() -> None:
    class Bare:
        id = "bare"

    assert engine_configured(Bare()) is None  # pyright: ignore[reportArgumentType]
    assert engine_configured(FakeEngine(configured=None)) is None
    assert engine_configured(CodexCliEngine(which=which_missing)) is False
