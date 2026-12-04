from __future__ import annotations

import pytest

from openbooktranslation.engines import (
    UnknownEngineError,
    create_engine,
    get_engine_info,
    list_engines,
)
from openbooktranslation.engines.anthropic_api import AnthropicApiEngine
from openbooktranslation.engines.claude_subscription import ClaudeSubscriptionEngine
from openbooktranslation.engines.codex_cli import CodexCliEngine
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.gemini_cli import GeminiCliEngine
from openbooktranslation.engines.ollama import OllamaEngine

ENGINE_IDS = ["claude-subscription", "anthropic-api", "codex-cli", "gemini-cli", "ollama", "fake"]


def test_lists_every_engine_with_metadata() -> None:
    engines = {info.id: info for info in list_engines()}
    assert list(engines) == ENGINE_IDS
    assert engines["claude-subscription"].subscription_based is True
    assert engines["anthropic-api"].subscription_based is False
    assert engines["codex-cli"].subscription_based is True
    assert engines["gemini-cli"].subscription_based is False
    assert engines["ollama"].subscription_based is False
    assert engines["fake"].subscription_based is False
    assert "/login" in engines["claude-subscription"].setup_hint
    assert "ant auth login" in engines["anthropic-api"].setup_hint
    assert "codex login" in engines["codex-cli"].setup_hint
    assert "GEMINI_API_KEY" in engines["gemini-cli"].setup_hint
    assert "ollama pull" in engines["ollama"].setup_hint
    for info in engines.values():
        assert info.display_name
        assert info.setup_hint
        assert "Claude Code" not in info.display_name  # branding rule (ADR 0002)


@pytest.mark.parametrize(
    ("engine_id", "cls"),
    [
        ("fake", FakeEngine),
        ("claude-subscription", ClaudeSubscriptionEngine),
        ("anthropic-api", AnthropicApiEngine),
        ("codex-cli", CodexCliEngine),
        ("gemini-cli", GeminiCliEngine),
        ("ollama", OllamaEngine),
    ],
)
def test_create_engine_and_metadata_matches_class(engine_id: str, cls: type) -> None:
    engine = create_engine(engine_id)
    assert isinstance(engine, cls)
    info = get_engine_info(engine_id)
    assert engine.id == info.id == engine_id
    assert info.capabilities == cls.capabilities
    assert info.subscription_based == cls.capabilities.subscription_based


def test_create_engine_passes_options() -> None:
    engine = create_engine("fake", mode="prefix", prefix="[de] ")
    assert isinstance(engine, FakeEngine)
    assert engine.prefix == "[de] "


def test_unknown_id_raises() -> None:
    with pytest.raises(UnknownEngineError, match="mistral-cli") as info:
        get_engine_info("mistral-cli")
    assert info.value.engine_id == "mistral-cli"
    assert "fake" in str(info.value)
    with pytest.raises(LookupError):
        create_engine("nope")


def test_an_engine_registry_holds_the_builtin_engines_by_default() -> None:
    from openbooktranslation.engines.registry import EngineRegistry

    registry = EngineRegistry()

    assert [info.id for info in registry.list()] == [info.id for info in list_engines()]
    assert isinstance(registry.create("fake", mode="prefix"), FakeEngine)
    with pytest.raises(UnknownEngineError):
        registry.get("mistral-cli")


def test_an_engine_registry_can_hold_other_engines() -> None:
    from openbooktranslation.engines.registry import EngineRegistry

    registry = EngineRegistry([get_engine_info("fake")])

    assert [info.id for info in registry.list()] == ["fake"]
    with pytest.raises(UnknownEngineError, match="known engines: fake"):
        registry.get("claude-subscription")
