"""The engine contract: every engine must pass these, whatever the vendor (testing.md)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from openbooktranslation.engines.base import Engine, HealthStatus, TranslationResult, Usage
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.output import check_placeholders
from openbooktranslation.engines.registry import get_engine_info
from tests.contract.harnesses import REQUEST, RETRY_AFTER, EngineFactory
from tests.credential_guard import CredentialAccessError, guarded_roots


def test_engine_is_registered_with_matching_capabilities(factory: EngineFactory) -> None:
    engine = factory.make("success").engine
    assert isinstance(engine, Engine)
    info = get_engine_info(factory.id)
    assert engine.id == factory.id
    assert engine.capabilities == info.capabilities


async def test_translate_returns_exactly_the_requested_ids(factory: EngineFactory) -> None:
    result = await factory.make("success").engine.translate(REQUEST)
    assert isinstance(result, TranslationResult)
    assert set(result.translations) == set(REQUEST.block_ids)
    for block in REQUEST.blocks:
        assert check_placeholders(block.text, result.translations[block.id]) is None


async def test_usage_is_reported_per_capabilities(factory: EngineFactory) -> None:
    harness = factory.make("success")
    result = await harness.engine.translate(REQUEST)
    if harness.engine.capabilities.reports_usage:
        assert isinstance(result.usage, Usage)
        assert result.usage.output_tokens > 0
    else:  # pragma: no cover - every MVP engine reports usage
        assert result.usage is None


async def test_rate_limited_with_retry_after(factory: EngineFactory) -> None:
    with pytest.raises(RateLimited) as info:
        await factory.make("rate_limited").engine.translate(REQUEST)
    assert info.value.retry_after == pytest.approx(RETRY_AFTER)


async def test_auth_required(factory: EngineFactory) -> None:
    with pytest.raises(AuthRequired) as info:
        await factory.make("auth_required").engine.translate(REQUEST)
    assert info.value.hint


async def test_unavailable(factory: EngineFactory) -> None:
    with pytest.raises(EngineUnavailable):
        await factory.make("unavailable").engine.translate(REQUEST)


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("invalid_json", InvalidOutputReason.NOT_JSON),
        ("missing_id", InvalidOutputReason.MISSING_IDS),
        ("broken_placeholder", InvalidOutputReason.PLACEHOLDERS),
    ],
)
async def test_bad_output_raises_invalid_output_never_partial(
    factory: EngineFactory, scenario: str, reason: InvalidOutputReason
) -> None:
    with pytest.raises(InvalidOutput) as info:
        await factory.make(scenario).engine.translate(REQUEST)  # type: ignore[arg-type]
    assert info.value.reason is reason


async def test_health_ok(factory: EngineFactory) -> None:
    health = await factory.make("health_ok").engine.health()
    assert health.status is HealthStatus.OK


async def test_health_auth_required(factory: EngineFactory) -> None:
    health = await factory.make("health_auth_required").engine.health()
    assert health.status is HealthStatus.AUTH_REQUIRED
    assert health.hint


async def test_health_not_installed(factory: EngineFactory) -> None:
    if not factory.supports_not_installed:
        pytest.skip(f"{factory.id} has nothing to install separately")
    health = await factory.make("health_not_installed").engine.health()
    assert health.status is HealthStatus.NOT_INSTALLED
    assert health.hint


async def test_cancellation_propagates_and_leaves_nothing_running(factory: EngineFactory) -> None:
    harness = factory.make("hang")
    task = asyncio.create_task(harness.engine.translate(REQUEST))
    await asyncio.wait_for(harness.in_flight(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert harness.cleaned_up()


async def test_no_credential_files_are_opened(
    factory: EngineFactory, credential_guard: list[str]
) -> None:
    await factory.make("success").engine.translate(REQUEST)
    with pytest.raises(AuthRequired):
        await factory.make("auth_required").engine.translate(REQUEST)
    await factory.make("health_ok").engine.health()
    await factory.make("health_auth_required").engine.health()
    assert credential_guard == []


def test_credential_guard_blocks_credential_paths(credential_guard: list[str]) -> None:
    for root in guarded_roots():
        target = root / "obt-guard-probe-does-not-exist.json"
        with pytest.raises(CredentialAccessError):
            open(target)  # noqa: SIM115 - exercising the patched builtin
        with pytest.raises(CredentialAccessError):
            target.open()
        with pytest.raises(CredentialAccessError):
            target.read_text()
    assert len(credential_guard) == 3 * len(guarded_roots())


def test_credential_guard_allows_other_paths(tmp_path: Path) -> None:
    path = tmp_path / "ok.txt"
    path.write_text("fine", encoding="utf-8")
    assert path.read_text(encoding="utf-8") == "fine"
