"""Contract suite fixtures: the credential guard is on for every contract test."""

from __future__ import annotations

import pytest

from tests.contract.harnesses import FACTORIES, EngineFactory
from tests.credential_guard import install_credential_guard


@pytest.fixture(autouse=True)
def credential_guard(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fail if anything opens a path under ~/.claude, ~/.codex or ~/.gemini."""
    return install_credential_guard(monkeypatch)


@pytest.fixture(params=FACTORIES, ids=lambda factory: factory.id)
def factory(request: pytest.FixtureRequest) -> EngineFactory:
    return request.param
