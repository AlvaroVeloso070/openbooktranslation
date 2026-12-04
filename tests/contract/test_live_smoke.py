"""Opt-in smoke tests against the real engines (``OBT_LIVE_TESTS=1 uv run pytest -m live``).

One tiny chunk each; they assert structure, not wording, and must not burn meaningful quota.
The E09 engines also need their own flag, so enabling live tests never drives a vendor tool
the developer did not ask for: ``OBT_LIVE_CODEX=1``, ``OBT_LIVE_GEMINI=1``,
``OBT_LIVE_OLLAMA=1`` (model: ``OBT_LIVE_OLLAMA_MODEL``, default ``gemma3``).
"""

from __future__ import annotations

import os

import pytest

from openbooktranslation.engines.anthropic_api import AnthropicApiEngine
from openbooktranslation.engines.base import BlockIn, Engine, TranslationRequest
from openbooktranslation.engines.claude_subscription import ClaudeSubscriptionEngine
from openbooktranslation.engines.codex_cli import CodexCliEngine
from openbooktranslation.engines.gemini_cli import GeminiCliEngine
from openbooktranslation.engines.ollama import OllamaEngine

SYSTEM = (
    "You are a professional translator. Translate the text of each block from English into "
    "Brazilian Portuguese (pt-BR)."
)


def _request() -> TranslationRequest:
    return TranslationRequest(
        system=SYSTEM,
        model="claude-haiku-5-5",
        effort="low",
        blocks=[BlockIn(id="0001-00001", text="Hello, world.")],
    )


async def _smoke(engine: Engine) -> None:
    result = await engine.translate(_request())
    assert set(result.translations) == {"0001-00001"}
    assert result.translations["0001-00001"].strip()
    assert result.usage is not None


@pytest.mark.live
async def test_live_claude_subscription_smoke() -> None:
    await _smoke(ClaudeSubscriptionEngine())


@pytest.mark.live
async def test_live_anthropic_api_smoke() -> None:
    await _smoke(AnthropicApiEngine())


def _require(flag: str) -> None:
    if os.environ.get(flag) != "1":
        pytest.skip(f"set {flag}=1 (with OBT_LIVE_TESTS=1) to run this engine's smoke test")


@pytest.mark.live
async def test_live_codex_cli_smoke() -> None:
    _require("OBT_LIVE_CODEX")
    await _smoke(CodexCliEngine())


@pytest.mark.live
async def test_live_gemini_cli_smoke() -> None:
    _require("OBT_LIVE_GEMINI")
    await _smoke(GeminiCliEngine())


@pytest.mark.live
async def test_live_ollama_smoke() -> None:
    _require("OBT_LIVE_OLLAMA")
    await _smoke(OllamaEngine(default_model=os.environ.get("OBT_LIVE_OLLAMA_MODEL", "gemma3")))
