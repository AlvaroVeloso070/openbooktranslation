"""Engine unit tests: credential guard on, real vendor backends blocked."""

from __future__ import annotations

from typing import Any

import pytest

from openbooktranslation.engines import anthropic_api, claude_subscription
from tests.credential_guard import install_credential_guard


@pytest.fixture(autouse=True)
def credential_guard(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fail if anything opens a path under ~/.claude, ~/.codex or ~/.gemini."""
    return install_credential_guard(monkeypatch)


@pytest.fixture(autouse=True)
def _no_real_backends(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make sure no test reaches the real `claude` CLI or the real Anthropic client."""

    def no_query(**_: Any) -> Any:
        raise AssertionError("a unit test reached the real claude_agent_sdk.query")

    def no_client() -> Any:
        raise AssertionError("a unit test built a real anthropic client")

    monkeypatch.setattr(claude_subscription, "_default_query", no_query)
    monkeypatch.setattr(anthropic_api, "_default_client", no_client)
