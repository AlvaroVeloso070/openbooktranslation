from __future__ import annotations

import asyncio

import pytest
from pydantic import BaseModel

from openbooktranslation.engines.base import (
    BlockIn,
    EngineHealth,
    HealthStatus,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.fake import FakeEngine
from tests.engine_mocks import translations_json

REQ = TranslationRequest(
    system="You translate.",
    model="fake-model",
    blocks=[BlockIn(id="a", text="Hello ⟦1⟧world⟦/1⟧"), BlockIn(id="b", text="Bye")],
)


class FakeClock:
    """A fake clock whose sleep advances time instantly."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class Summary(BaseModel):
    summary: str = "default"


async def test_identity() -> None:
    result = await FakeEngine().translate(REQ)
    assert result.translations == {"a": "Hello ⟦1⟧world⟦/1⟧", "b": "Bye"}
    assert result.model == "fake-model"


async def test_prefix_default_and_custom() -> None:
    assert (await FakeEngine("prefix").translate(REQ)).translations["b"] == "[xx] Bye"
    custom = FakeEngine("prefix", prefix="[pt] ")
    assert (await custom.translate(REQ)).translations["a"] == "[pt] Hello ⟦1⟧world⟦/1⟧"


async def test_synthetic_usage() -> None:
    usage = (await FakeEngine().translate(REQ)).usage
    assert isinstance(usage, Usage)
    assert usage.input_tokens > 0
    assert usage.output_tokens > 0


async def test_scripted_queue_of_results_and_errors() -> None:
    explicit = TranslationResult(translations={"a": "x ⟦1⟧y⟦/1⟧", "b": "z"})
    engine = FakeEngine(
        "scripted",
        script=[
            {"a": "Olá ⟦1⟧mundo⟦/1⟧", "b": "Tchau"},
            RateLimited(retry_after=5),
            translations_json({"a": "Oi ⟦1⟧mundo⟦/1⟧", "b": "Até"}),
            explicit,
            "not json",
        ],
    )
    first = await engine.translate(REQ)
    assert first.translations == {"a": "Olá ⟦1⟧mundo⟦/1⟧", "b": "Tchau"}
    with pytest.raises(RateLimited) as info:
        await engine.translate(REQ)
    assert info.value.retry_after == 5
    assert (await engine.translate(REQ)).translations["b"] == "Até"
    assert await engine.translate(REQ) is explicit
    with pytest.raises(InvalidOutput) as invalid:
        await engine.translate(REQ)
    assert invalid.value.reason is InvalidOutputReason.NOT_JSON
    with pytest.raises(EngineError, match="exhausted"):
        await engine.translate(REQ)
    assert len(engine.requests) == 6


async def test_scripted_dict_is_validated() -> None:
    engine = FakeEngine("scripted", script=[{"a": "sem placeholder", "b": "x"}])
    with pytest.raises(InvalidOutput) as info:
        await engine.translate(REQ)
    assert info.value.reason is InvalidOutputReason.PLACEHOLDERS


async def test_scripted_rejects_wrong_item_type() -> None:
    engine = FakeEngine("scripted", script=[Summary()])
    with pytest.raises(EngineError, match="not a translation"):
        await engine.translate(REQ)


@pytest.mark.parametrize("error", [AuthRequired(hint="log in"), EngineUnavailable("down")])
async def test_fail_mode_raises_given_error(error: EngineError) -> None:
    engine = FakeEngine("fail", error=error)
    with pytest.raises(type(error)) as info:
        await engine.translate(REQ)
    assert info.value is error
    with pytest.raises(type(error)):
        await engine.complete_json("s", "u", Summary)


async def test_fail_mode_default_error() -> None:
    with pytest.raises(EngineUnavailable):
        await FakeEngine("fail").translate(REQ)


async def test_latency_uses_injected_sleep() -> None:
    clock = FakeClock()
    engine = FakeEngine(latency=2.5, sleep=clock.sleep)
    await engine.translate(REQ)
    await engine.complete_json("s", "u", Summary)
    assert clock.sleeps == [2.5, 2.5]
    assert clock.now == 5.0


async def test_no_latency_does_not_sleep() -> None:
    clock = FakeClock()
    await FakeEngine(sleep=clock.sleep).translate(REQ)
    assert clock.sleeps == []


def test_negative_latency_rejected() -> None:
    with pytest.raises(ValueError, match="latency"):
        FakeEngine(latency=-1)


async def test_latency_is_cancellable() -> None:
    started = asyncio.Event()

    async def forever(_: float) -> None:
        started.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(FakeEngine(latency=1, sleep=forever).translate(REQ))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_concurrency_bounds_parallel_calls() -> None:
    gate = asyncio.Event()
    active = 0
    peak = 0

    async def slow(_: float) -> None:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await gate.wait()
        active -= 1

    engine = FakeEngine(latency=1, sleep=slow, concurrency=2)
    tasks = [asyncio.create_task(engine.translate(REQ)) for _ in range(5)]
    for _ in range(10):
        await asyncio.sleep(0)
    assert peak == 2
    gate.set()
    results = await asyncio.gather(*tasks)
    assert len(results) == 5
    assert peak == 2


def test_concurrency_must_be_positive() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        FakeEngine(concurrency=0)


async def test_health_configurable() -> None:
    assert (await FakeEngine().health()).status is HealthStatus.OK
    down = EngineHealth(status=HealthStatus.AUTH_REQUIRED, hint="login")
    assert await FakeEngine(health=down).health() == down


async def test_complete_json_modes() -> None:
    assert await FakeEngine().complete_json("s", "u", Summary) == Summary()
    engine = FakeEngine(
        "scripted",
        script=[Summary(summary="obj"), '{"summary": "raw"}', {"summary": "dict"}, 42],  # type: ignore[list-item]
    )
    assert (await engine.complete_json("s", "u", Summary)).summary == "obj"
    assert (await engine.complete_json("s", "u", Summary)).summary == "raw"
    assert (await engine.complete_json("s", "u", Summary)).summary == "dict"
    with pytest.raises(EngineError, match="not a Summary"):
        await engine.complete_json("s", "u", Summary)
    assert engine.json_calls[0] == ("s", "u")
