"""The review's answer contract (E18-3): span edits, read leniently."""

from __future__ import annotations

from typing import Any

import pytest

from openbooktranslation.engines.errors import InvalidOutput
from openbooktranslation.engines.output import parse_json_output, validate_json_payload
from openbooktranslation.pipeline.edits import EDIT_CATEGORIES
from openbooktranslation.pipeline.stages.review import FalseAlarm, ReviewResult

EDIT = {"quote": "a", "fix": "b", "category": "grammar", "severity": "minor", "reason": "r"}


def parse(payload: Any) -> ReviewResult:
    return validate_json_payload(payload, ReviewResult)


def test_an_answer_with_edits_and_false_alarms() -> None:
    result = parse(
        {
            "blocks": [
                {
                    "id": "b1",
                    "edits": [EDIT],
                    "false_alarms": [{"check": "glossary", "reason": " fine "}],
                },
                {"id": "b2"},  # edits and false alarms may be left out
            ]
        }
    )

    first, second = result.blocks
    assert [(e.quote, e.fix, e.category) for e in first.edits] == [("a", "b", "grammar")]
    assert first.false_alarms == [FalseAlarm(check="glossary", reason="fine")]
    assert (second.edits, second.false_alarms) == ([], [])


def test_an_invalid_edit_is_dropped_on_its_own() -> None:
    result = parse(
        {
            "blocks": [
                {
                    "id": "b1",
                    "edits": [EDIT, {**EDIT, "category": "style"}, {"quote": "x"}],
                    "false_alarms": [{"reason": "no check"}, {"check": "length_ratio"}],
                }
            ]
        }
    )

    [block] = result.blocks
    assert [e.category for e in block.edits] == ["grammar"]
    assert [a.check for a in block.false_alarms] == ["length_ratio"]


def test_only_invalid_edits_or_alarms_leave_the_block_with_none() -> None:
    result = parse(
        {"blocks": [{"id": "b1", "edits": [{"category": "x"}], "false_alarms": [{"r": 1}]}]}
    )

    [block] = result.blocks
    assert (block.edits, block.false_alarms) == ([], [])
    assert parse({"blocks": [{"id": "b1", "false_alarms": None}]}).blocks[0].false_alarms == []


def test_blocks_without_an_id_are_dropped_unless_none_is_usable() -> None:
    result = parse({"blocks": [{"edits": [EDIT]}, {"id": "b2", "edits": [EDIT]}]})
    assert [b.id for b in result.blocks] == ["b2"]

    with pytest.raises(InvalidOutput):
        parse({"blocks": [{"edits": [EDIT]}]})
    with pytest.raises(InvalidOutput):
        parse({"blocks": "none"})
    with pytest.raises(InvalidOutput):
        parse({})  # the list itself is required
    assert parse({"blocks": []}).blocks == []


def test_the_old_key_is_accepted_but_a_rewritten_text_is_not_an_edit() -> None:
    result = parse_json_output(
        '{"translations": [{"id": "b1", "text": "A whole new paragraph.",'
        ' "false_alarms": [{"check": "glossary", "reason": "ok"}]}]}',
        ReviewResult,
    )

    [block] = result.blocks
    assert block.edits == []  # nothing to apply
    assert [a.check for a in block.false_alarms] == ["glossary"]
    assert ReviewResult(blocks=[]).blocks == []  # built by name in code


def test_the_schema_sent_to_engines_is_the_strict_contract() -> None:
    schema = ReviewResult.model_json_schema()

    assert schema["required"] == ["blocks"]
    assert list(schema["properties"]) == ["blocks"]
    defs = schema["$defs"]
    assert defs["ReviewedBlock"]["required"] == ["id", "edits", "false_alarms"]
    assert set(defs["SpanEdit"]["required"]) == {"quote", "fix", "category", "severity", "reason"}
    assert defs["SpanEdit"]["properties"]["category"]["enum"] == list(EDIT_CATEGORIES)
    assert defs["SpanEdit"]["properties"]["severity"]["enum"] == ["minor", "major", "critical"]
    assert defs["FalseAlarm"]["required"] == ["check", "reason"]
