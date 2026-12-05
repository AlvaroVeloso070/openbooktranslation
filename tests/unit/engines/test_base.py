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
    vendor_model,
)
from openbooktranslation.engines.claude_subscription import ClaudeSubscriptionEngine
from openbooktranslation.engines.codex_cli import CodexCliEngine
from openbooktranslation.engines.errors import (
    AuthRequired,
    ContentRefused,
    EngineError,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.gemini_cli import GeminiCliEngine
from openbooktranslation.engines.ollama import OllamaEngine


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


def test_a_reviewer_note_follows_the_blocks_for_that_block_only() -> None:
    req = TranslationRequest(
        system="s",
        model="m",
        context=[("Hi", "Oi")],
        blocks=[
            BlockIn(id="a", text="x", note="  Keep the pun on 'bark'.  "),
            BlockIn(id="b", text="y"),
            BlockIn(id="c", text="z", note="   "),
        ],
    )

    message = render_user_message(req)

    instructions, payload, guidance = message.split("\n\n")
    assert instructions == OUTPUT_INSTRUCTIONS
    assert json.loads(payload)["blocks"] == [
        {"id": "a", "text": "x"},
        {"id": "b", "text": "y"},
        {"id": "c", "text": "z"},
    ]
    assert guidance.startswith("Reviewer guidance for block a ")
    assert guidance.endswith("\nKeep the pun on 'bark'.")
    assert "block b" not in message
    assert "block c" not in message


def test_a_reviewer_note_is_limited_to_2000_characters() -> None:
    BlockIn(id="a", text="x", note="n" * 2000)
    with pytest.raises(ValidationError):
        BlockIn(id="a", text="x", note="n" * 2001)


@pytest.mark.parametrize(
    "engine",
    [
        FakeEngine(),
        ClaudeSubscriptionEngine(),
        AnthropicApiEngine(),
        CodexCliEngine(),
        GeminiCliEngine(),
        OllamaEngine(env={}),
    ],
)
def test_engines_satisfy_protocol(engine: object) -> None:
    assert isinstance(engine, Engine)


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        (None, None),
        ("", None),
        ("  ", None),
        ("default", None),
        ("AUTO", None),
        ("claude-opus-5-5", None),
        ("Claude-Sonnet-5-5", None),
        ("gpt-5.5", "gpt-5.5"),
        (" gemma3:27b ", "gemma3:27b"),
        ("flash", "flash"),
    ],
)
def test_vendor_model(requested: str | None, expected: str | None) -> None:
    assert vendor_model(requested) == expected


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
