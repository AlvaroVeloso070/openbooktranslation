"""Opt-in smoke tests against the real engines (``OBT_LIVE_TESTS=1 uv run pytest -m live``).

One tiny chunk each; they assert structure, not wording, and must not burn meaningful quota.
"""

from __future__ import annotations

import pytest

from openbooktranslation.engines.anthropic_api import AnthropicApiEngine
from openbooktranslation.engines.base import BlockIn, Engine, TranslationRequest
from openbooktranslation.engines.claude_subscription import ClaudeSubscriptionEngine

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
