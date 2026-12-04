from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from openbooktranslation.engines import Engine
from openbooktranslation.engines.anthropic_api import AnthropicApiEngine
from openbooktranslation.engines.base import (
    OUTPUT_INSTRUCTIONS,
    BlockIn,
    EngineHealth,
    HealthStatus,
    TranslationRequest,
    render_user_message,
)
from openbooktranslation.engines.claude_subscription import ClaudeSubscriptionEngine
from openbooktranslation.engines.errors import (
    AuthRequired,
    ContentRefused,
    EngineError,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.fake import FakeEngine


def test_request_rejects_duplicate_ids() -> None:
    with pytest.raises(ValidationError, match="unique"):
        TranslationRequest(
            system="s", model="m", blocks=[BlockIn(id="a", text="x"), BlockIn(id="a", text="y")]
        )


def test_request_needs_blocks() -> None:
    with pytest.raises(ValidationError):
        TranslationRequest(system="s", model="m", blocks=[])


def test_render_user_message_without_context() -> None:
    req = TranslationRequest(system="s", model="m", blocks=[BlockIn(id="a", text="Olá ⟦1/⟧")])
    message = render_user_message(req)
    instructions, payload = message.split("\n\n", 1)
    assert instructions == OUTPUT_INSTRUCTIONS
    assert json.loads(payload) == {"blocks": [{"id": "a", "text": "Olá ⟦1/⟧"}]}
    assert "Olá" in payload  # not ASCII-escaped


def test_render_user_message_with_context() -> None:
    req = TranslationRequest(
        system="s", model="m", context=[("Hi", "Oi")], blocks=[BlockIn(id="a", text="x")]
    )
    payload = json.loads(render_user_message(req).split("\n\n", 1)[1])
    assert payload["context"] == [{"source": "Hi", "translation": "Oi"}]


@pytest.mark.parametrize("engine", [FakeEngine(), ClaudeSubscriptionEngine(), AnthropicApiEngine()])
def test_engines_satisfy_protocol(engine: object) -> None:
    assert isinstance(engine, Engine)


def test_engine_health_ok() -> None:
    assert EngineHealth.ok("fine") == EngineHealth(status=HealthStatus.OK, message="fine")


def test_errors() -> None:
    assert RateLimited(retry_after=3).retry_after == 3
    assert AuthRequired(hint="login").hint == "login"
    refused = ContentRefused(category="cyber")
    assert refused.category == "cyber"
    assert "cyber" in str(refused)
    assert ContentRefused("no", category=None).message == "no"
    invalid = InvalidOutput(InvalidOutputReason.NOT_JSON, "bad")
    assert isinstance(invalid, EngineError)
    assert invalid.details == "bad"
