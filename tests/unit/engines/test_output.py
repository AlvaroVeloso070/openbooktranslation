from __future__ import annotations

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel

from openbooktranslation.engines.base import BlockIn, TranslationRequest
from openbooktranslation.engines.errors import InvalidOutput, InvalidOutputReason
from openbooktranslation.engines.output import (
    check_placeholders,
    check_spans,
    decode_json_output,
    drop_unknown_placeholders,
    parse_json_output,
    parse_translation_output,
    spans_from_text,
    strip_json_debris,
    validate_translation_payload,
)
from openbooktranslation.placeholders import PlaceholderError

REQUEST = TranslationRequest(
    system="sys",
    model="m",
    blocks=[
        BlockIn(id="0001-00001", text="He said ⟦1⟧never⟦/1⟧ to ⟦2⟧⟦3⟧1⟦/3⟧⟦/2⟧."),
        BlockIn(id="0001-00002", text="Line⟦4/⟧break"),
    ],
)
GOOD = {
    "0001-00001": "Ele disse ⟦1⟧nunca⟦/1⟧ para ⟦2⟧⟦3⟧1⟦/3⟧⟦/2⟧.",
    "0001-00002": "Quebra⟦4/⟧de linha",
}


def dump(items: list[dict[str, str]]) -> str:
    return json.dumps({"translations": items}, ensure_ascii=False)


def good_items() -> list[dict[str, str]]:
    return [{"id": k, "text": v} for k, v in GOOD.items()]


def reason_of(raw: str) -> InvalidOutputReason:
    with pytest.raises(InvalidOutput) as info:
        parse_translation_output(raw, REQUEST)
    return info.value.reason


class TestParseTranslationOutput:
    def test_valid_json(self) -> None:
        assert parse_translation_output(dump(good_items()), REQUEST) == GOOD

    def test_result_follows_request_order(self) -> None:
        raw = dump(list(reversed(good_items())))
        assert list(parse_translation_output(raw, REQUEST)) == REQUEST.block_ids

    @pytest.mark.parametrize(
        "template",
        [
            "```json\n{}\n```",
            "```\n{}\n```",
            "Here you go:\n```json\n{}\n```\nDone.",
            "  ```JSON\n{}```",
        ],
    )
    def test_fenced_json(self, template: str) -> None:
        raw = template.replace("{}", dump(good_items()))
        assert parse_translation_output(raw, REQUEST) == GOOD

    def test_extra_id(self) -> None:
        raw = dump([*good_items(), {"id": "9999-00001", "text": "x"}])
        with pytest.raises(InvalidOutput) as info:
            parse_translation_output(raw, REQUEST)
        assert info.value.reason is InvalidOutputReason.EXTRA_IDS
        assert "9999-00001" in info.value.details

    def test_missing_id(self) -> None:
        with pytest.raises(InvalidOutput) as info:
            parse_translation_output(dump(good_items()[:1]), REQUEST)
        assert info.value.reason is InvalidOutputReason.MISSING_IDS
        assert "0001-00002" in info.value.details

    def test_duplicate_id(self) -> None:
        items = [*good_items(), good_items()[0]]
        with pytest.raises(InvalidOutput) as info:
            parse_translation_output(dump(items), REQUEST)
        assert info.value.reason is InvalidOutputReason.DUPLICATE_IDS
        assert "0001-00001" in info.value.details

    def test_broken_placeholder(self) -> None:
        items = good_items()
        items[0]["text"] = "Ele disse nunca para ⟦2⟧⟦3⟧1⟦/3⟧⟦/2⟧."
        with pytest.raises(InvalidOutput) as info:
            parse_translation_output(dump(items), REQUEST)
        assert info.value.reason is InvalidOutputReason.PLACEHOLDERS
        assert "0001-00001" in info.value.details
        assert "⟦1⟧" in info.value.details

    def test_broken_placeholders_keep_the_valid_blocks(self) -> None:
        items = good_items()
        items[0]["text"] = "Ele disse nunca para ⟦2⟧⟦3⟧1⟦/3⟧⟦/2⟧."
        with pytest.raises(InvalidOutput) as info:
            parse_translation_output(dump(items), REQUEST)
        assert info.value.valid == {"0001-00002": GOOD["0001-00002"]}

    def test_every_broken_block_is_reported_up_to_three(self) -> None:
        blocks = [BlockIn(id=f"b{i}", text=f"⟦1⟧{i}⟦/1⟧") for i in range(5)]
        request = TranslationRequest(system="s", model="m", blocks=blocks)
        items = [{"id": f"b{i}", "text": str(i)} for i in range(5)]
        items[4]["text"] = "⟦1⟧4⟦/1⟧"
        with pytest.raises(InvalidOutput) as info:
            parse_translation_output(dump(items), request)
        details = info.value.details
        assert details.count("missing placeholder ⟦1⟧") == 3
        assert details.startswith("block b0: ")
        assert details.endswith(" | … (4 blocks)")
        assert info.value.valid == {"b4": "⟦1⟧4⟦/1⟧"}

    def test_placeholders_the_source_lacks_are_dropped(self) -> None:
        items = good_items()
        items[1]["text"] = "⟦7⟧Quebra⟦/7⟧⟦4/⟧de ⟦1⟧linha⟦/1⟧"
        result = parse_translation_output(dump(items), REQUEST)
        assert result["0001-00002"] == "Quebra⟦4/⟧de linha"

    def test_complete_answers_have_no_valid_list(self) -> None:
        with pytest.raises(InvalidOutput) as info:
            parse_translation_output(dump(good_items()[:1]), REQUEST)
        assert info.value.valid == {}

    @pytest.mark.parametrize("raw", ["Sure! Here is the translation.", "", "   ", "{not json"])
    def test_non_json(self, raw: str) -> None:
        assert reason_of(raw) is InvalidOutputReason.NOT_JSON

    def test_fenced_but_invalid_json(self) -> None:
        assert reason_of("```json\n{broken\n```") is InvalidOutputReason.NOT_JSON

    @pytest.mark.parametrize(
        "payload",
        [
            [],
            {"result": []},
            {"translations": {"0001-00001": "x"}},
            {"translations": ["x"]},
            {"translations": [{"id": "0001-00001"}]},
            {"translations": [{"id": 1, "text": "x"}]},
        ],
    )
    def test_bad_shape(self, payload: object) -> None:
        assert reason_of(json.dumps(payload)) is InvalidOutputReason.BAD_SHAPE

    def test_many_ids_are_truncated_in_message(self) -> None:
        items = [*good_items(), *({"id": f"x{i:02d}", "text": "t"} for i in range(15))]
        with pytest.raises(InvalidOutput) as info:
            parse_translation_output(dump(items), REQUEST)
        assert "(15 total)" in info.value.details

    def test_message_mentions_reason(self) -> None:
        with pytest.raises(InvalidOutput, match="missing_ids"):
            parse_translation_output(dump([]), REQUEST)

    def test_validate_payload_accepts_decoded_data(self) -> None:
        assert validate_translation_payload({"translations": good_items()}, REQUEST) == GOOD


class TestCheckPlaceholders:
    @pytest.mark.parametrize(
        ("source", "translation"),
        [
            ("plain", "simples"),
            ("a ⟦1⟧b⟦/1⟧ c ⟦2/⟧", "⟦2/⟧ x ⟦1⟧y⟦/1⟧"),  # moved
            ("⟦1⟧⟦2⟧a⟦/2⟧⟦/1⟧", "⟦1⟧⟦2⟧b⟦/2⟧⟦/1⟧"),
        ],
    )
    def test_valid(self, source: str, translation: str) -> None:
        assert check_placeholders(source, translation) is None

    @pytest.mark.parametrize(
        ("source", "translation", "expected"),
        [
            ("⟦1⟧a⟦/1⟧", "a", "missing placeholder ⟦/1⟧; missing placeholder ⟦1⟧"),
            ("a", "⟦7/⟧a", "unknown placeholder ⟦7/⟧"),
            ("⟦1⟧a⟦/1⟧", "⟦1⟧a⟦/1⟧⟦1⟧b⟦/1⟧", "appears 2 times"),
            ("⟦1⟧⟦2⟧a⟦/2⟧⟦/1⟧", "⟦1⟧⟦2⟧a⟦/1⟧⟦/2⟧", "⟦/1⟧ does not close the innermost"),
            ("⟦1⟧a⟦/1⟧", "⟦/1⟧a⟦1⟧", "⟦/1⟧ does not close the innermost"),
            ("⟦1⟧a⟦/1⟧", "⟦1⟧a⟦/1/⟧", "stray"),
            ("⟦1⟧a⟦/1⟧", "⟦1⟧a⟦/1⟧⟦", "stray '⟦'"),
            ("⟦1⟧a", "⟦1⟧b", "missing placeholder ⟦/1⟧"),  # unbalanced source
        ],
    )
    def test_invalid(self, source: str, translation: str, expected: str) -> None:
        problem = check_placeholders(source, translation)
        assert problem is not None
        assert expected in problem

    def test_malformed_source_requires_no_placeholders(self) -> None:
        assert check_placeholders("⟦broken", "texto") is None

    def test_escaped_brackets_are_not_placeholders(self) -> None:
        # E01 escapes literal brackets by doubling them; they must survive as text.
        assert check_placeholders("a ⟦⟦1⟧⟧ b", "x ⟦⟦1⟧⟧ y") is None
        assert check_placeholders("a ⟦⟦1⟧⟧ b", "x ⟦1⟧ y") is not None

    @pytest.mark.parametrize(
        ("source", "translation", "expected"),
        [
            ("Chapter XII", "⟦1⟧Capítulo⟦/1⟧ ⟦2/⟧XII", "Capítulo XII"),
            ("a ⟦1⟧b⟦/1⟧", "⟦1/⟧x ⟦1⟧y⟦/1⟧", "x ⟦1⟧y⟦/1⟧"),  # void where the source has a pair
            ("a ⟦1⟧b⟦/1⟧ ⟦⟦", "x ⟦1⟧y⟦/1⟧ ⟦⟦", "x ⟦1⟧y⟦/1⟧ ⟦⟦"),  # nothing to drop
            ("a ⟦1⟧b⟦/1⟧", "x ⟦1⟧y⟦/1⟧⟦/1⟧", "x ⟦1⟧y⟦/1⟧⟦/1⟧"),  # a repeat is not unknown
            ("a ⟦1⟧b⟦/1⟧", "⟦9⟧x ⟦1⟧y ⟦", "⟦9⟧x ⟦1⟧y ⟦"),  # stray bracket: unchanged
        ],
    )
    def test_drop_unknown_placeholders(self, source: str, translation: str, expected: str) -> None:
        assert drop_unknown_placeholders(source, translation) == expected

    @pytest.mark.parametrize(
        ("source", "translation", "expected"),
        [
            # The JSON string's own closing quote goes with the debris.
            ("Er ging.", 'He went."}, {', "He went."),
            ("Er ging.", 'He went." } , {  ', "He went."),
            ("Er ging.", 'He went."}]}', "He went."),
            # The quote closes a quotation of the text: it stays.
            ("»Komm!« rief er.", '"Come!" he cried, "now."}, {', '"Come!" he cried, "now."'),
            ("Er ging.", 'He said: "go."}, {', 'He said: "go."'),
            ("Er ging.", "He went.}, {", "He went."),
            # Nothing to strip, or the source ends that way too.
            ("Er ging.", "He went.", "He went."),
            ("Er ging.", 'He said "}" twice.', 'He said "}" twice.'),
            ('Code: "}, {', 'Código: "}, {', 'Código: "}, {'),
        ],
    )
    def test_strip_json_debris(self, source: str, translation: str, expected: str) -> None:
        assert strip_json_debris(source, translation) == expected

    def test_json_debris_is_stripped_from_translations(self) -> None:
        items = good_items()
        items[1]["text"] = items[1]["text"] + '"}, {'

        assert parse_translation_output(dump(items), REQUEST) == GOOD

    def test_check_spans_maps_placeholder_error_to_invalid_output(self) -> None:
        spans = spans_from_text("⟦1⟧a⟦/1⟧ ⟦2/⟧")
        check_spans("b1", "⟦2/⟧ ⟦1⟧x⟦/1⟧", spans)
        with pytest.raises(InvalidOutput) as info:
            check_spans("b1", "⟦1⟧x⟦/1⟧", spans)
        assert info.value.reason is InvalidOutputReason.PLACEHOLDERS
        assert "block b1" in info.value.details
        assert "missing placeholder ⟦2/⟧" in info.value.details
        assert isinstance(info.value.__cause__, PlaceholderError)

    @given(
        st.lists(st.integers(min_value=1, max_value=20), unique=True, max_size=5),
        st.text(alphabet="abc ", max_size=5),
    )
    def test_identity_always_valid(self, numbers: list[int], filler: str) -> None:
        source = "".join(f"{filler}⟦{n}⟧{filler}⟦/{n}⟧" for n in numbers) + "".join(
            f"⟦{n + 100}/⟧" for n in numbers
        )
        assert check_placeholders(source, source) is None


class Analysis(BaseModel):
    summary: str
    terms: list[str] = []


class TestParseJsonOutput:
    def test_valid(self) -> None:
        parsed = parse_json_output('```json\n{"summary": "ok", "terms": ["a"]}\n```', Analysis)
        assert parsed == Analysis(summary="ok", terms=["a"])

    def test_schema_mismatch(self) -> None:
        with pytest.raises(InvalidOutput) as info:
            parse_json_output('{"terms": []}', Analysis)
        assert info.value.reason is InvalidOutputReason.SCHEMA
        assert "summary" in info.value.details

    def test_root_level_schema_error(self) -> None:
        with pytest.raises(InvalidOutput, match="<root>"):
            parse_json_output("[]", Analysis)

    def test_decode_plain(self) -> None:
        assert decode_json_output(' {"a": 1} ') == {"a": 1}
