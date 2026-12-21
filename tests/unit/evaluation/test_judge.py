"""The LLM judge: chunking, prompts, concurrency, invalid answers."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from pydantic import BaseModel

from openbooktranslation.engines.base import Effort
from openbooktranslation.engines.errors import InvalidOutput, InvalidOutputReason
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.evaluation.judge import (
    JudgeAnswer,
    JudgeBlock,
    chunk_blocks,
    judge_blocks,
    render_system,
    render_user,
)
from openbooktranslation.evaluation.mqm import Category, JudgedError, Severity
from tests.helpers.engines import JsonEngine


def blocks(count: int, size: int = 10) -> list[JudgeBlock]:
    return [
        JudgeBlock(id=f"0000-{i:05d}", source="s" * (size // 2), translation="t" * (size // 2))
        for i in range(count)
    ]


def error(block_id: str, severity: Severity = Severity.MINOR) -> dict[str, Any]:
    return {
        "block_id": block_id,
        "category": Category.FLUENCY.value,
        "severity": severity.value,
        "quote": "q",
        "explanation": "e",
    }


def invalid() -> InvalidOutput:
    return InvalidOutput(InvalidOutputReason.NOT_JSON, "garbage")


def test_chunking_respects_the_budget_and_order() -> None:
    chunks = chunk_blocks(blocks(5, 10), 25)
    assert [[b.id[-1] for b in chunk] for chunk in chunks] == [["0", "1"], ["2", "3"], ["4"]]
    big = [*blocks(1, 100), *blocks(1, 5)]
    assert [len(c) for c in chunk_blocks(big, 20)] == [1, 1]
    assert chunk_blocks([], 10) == []
    with pytest.raises(ValueError, match="max_chars"):
        chunk_blocks(blocks(1), 0)


def test_prompts_name_the_languages_categories_and_strip_placeholders() -> None:
    system = render_system("fr", "pt-BR")
    assert "from fr into pt-BR" in system
    for category in Category:
        assert category.value in system
    assert "minor = 1" in system
    assert "major = 5" in system
    assert "critical = 10" in system
    assert "stylistic preferences" in system
    user = json.loads(
        render_user([JudgeBlock(id="b", source="⟦1⟧Olá⟦/1⟧ é", translation="Hi ⟦2/⟧there")])
    )
    assert user == {"blocks": [{"id": "b", "source": "Olá é", "translation": "Hi there"}]}


async def test_errors_are_collected_in_reading_order() -> None:
    def respond(system: str, user: str, schema: type[BaseModel]) -> Any:
        ids = [b["id"] for b in json.loads(user)["blocks"]]
        return {"errors": [error(i) for i in ids if i.endswith(("1", "3"))]}

    engine = JsonEngine(respond)
    progress: list[tuple[int, int]] = []
    result = await judge_blocks(
        engine,
        blocks(4, 10),
        source_language="en",
        target_language="pt-BR",
        model="m",
        max_chars=20,
        progress=lambda done, total: progress.append((done, total)),
    )
    assert [e.block_id for e in result.errors] == ["0000-00001", "0000-00003"]
    assert result.chunks == 2
    assert result.unjudged == ()
    assert result.unjudged_blocks == 0
    assert sorted(progress) == [(1, 2), (2, 2)]
    assert len(engine.json_log) == 2
    assert engine.json_log[0][2] is JudgeAnswer


async def test_model_and_effort_are_passed_through() -> None:
    seen: list[tuple[str | None, Effort | None]] = []

    class Spy(FakeEngine):
        async def complete_json[M: BaseModel](
            self,
            system: str,
            user: str,
            schema: type[M],
            *,
            model: str | None = None,
            effort: Effort | None = None,
        ) -> M:
            seen.append((model, effort))
            return schema.model_validate({"errors": []})

    await judge_blocks(
        Spy(),
        blocks(1),
        source_language="en",
        target_language="es",
        model="claude-opus-5-5",
        effort="high",
    )
    assert seen == [("claude-opus-5-5", "high")]


async def test_an_invalid_answer_is_retried_once() -> None:
    script = [invalid(), JudgeAnswer(errors=[JudgedError.model_validate(error("0000-00000"))])]
    engine = FakeEngine("scripted", script=script)
    result = await judge_blocks(engine, blocks(1), source_language="en", target_language="es")
    assert len(engine.json_calls) == 2
    assert [e.block_id for e in result.errors] == ["0000-00000"]
    assert result.unjudged == ()


async def test_a_chunk_that_stays_invalid_is_recorded_as_unjudged() -> None:
    def respond(system: str, user: str, schema: type[BaseModel]) -> Any:
        ids = [b["id"] for b in json.loads(user)["blocks"]]
        if "0000-00000" in ids:
            return invalid()
        return {"errors": [error(ids[0], Severity.MAJOR)]}

    engine = JsonEngine(respond)
    result = await judge_blocks(
        engine, blocks(4, 10), source_language="en", target_language="es", max_chars=20
    )
    assert len(engine.json_log) == 3  # first chunk twice, second once
    assert result.chunks == 2
    assert [e.block_id for e in result.errors] == ["0000-00002"]
    assert len(result.unjudged) == 1
    assert result.unjudged[0].block_ids == ("0000-00000", "0000-00001")
    assert "garbage" in result.unjudged[0].reason
    assert result.unjudged_blocks == 2


async def test_a_schema_violation_counts_as_invalid_and_unknown_ids_are_discarded() -> None:
    answers = iter(
        [
            {"errors": [{"block_id": "0000-00000", "category": "bogus"}]},
            {"errors": [error("0000-00000"), error("ghost")]},
        ]
    )
    engine = JsonEngine(lambda *_: next(answers))
    result = await judge_blocks(engine, blocks(1), source_language="en", target_language="es")
    # The first answer fails validation (InvalidOutput from the engine's parser), the retry works.
    assert [e.block_id for e in result.errors] == ["0000-00000"]
    assert result.discarded == 1


async def test_other_engine_errors_are_not_swallowed() -> None:
    engine = FakeEngine("fail", error=RuntimeError("boom"))
    with pytest.raises(RuntimeError, match="boom"):
        await judge_blocks(engine, blocks(1), source_language="en", target_language="es")


async def test_concurrency_is_bounded() -> None:
    class Gauge(FakeEngine):
        def __init__(self) -> None:
            super().__init__("identity")
            self.running = 0
            self.peak = 0

        async def complete_json[M: BaseModel](
            self,
            system: str,
            user: str,
            schema: type[M],
            *,
            model: str | None = None,
            effort: Effort | None = None,
        ) -> M:
            self.running += 1
            self.peak = max(self.peak, self.running)
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            self.running -= 1
            return schema.model_validate({"errors": []})

    gauge = Gauge()
    result = await judge_blocks(
        gauge,
        blocks(6, 10),
        source_language="en",
        target_language="es",
        concurrency=2,
        max_chars=10,
    )
    assert result.chunks == 6
    assert gauge.peak == 2
    with pytest.raises(ValueError, match="concurrency"):
        await judge_blocks(
            gauge, blocks(1), source_language="en", target_language="es", concurrency=0
        )
