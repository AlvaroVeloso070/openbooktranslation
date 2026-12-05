"""QA check: length ratio, with bounds per language pair."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from openbooktranslation.pipeline.config import LengthRatioConfig, RatioBounds
from openbooktranslation.qa import QAContext, QAInput
from openbooktranslation.qa.length import (
    FROM_DENSE,
    MIN_SOURCE_CHARS,
    TO_DENSE,
    check_length_ratio,
    resolve_bounds,
)

SOURCE = "a" * 100  # 100 plain characters


def item(translation: str, source: str = SOURCE) -> QAInput:
    return QAInput(block_id="0000-00001", source=source, translation=translation)


def context(
    target: str = "pt-BR", source: str | None = "en", config: LengthRatioConfig | None = None
) -> QAContext:
    return QAContext(
        target_language=target, source_language=source, length_ratio=config or LengthRatioConfig()
    )


@pytest.mark.parametrize("length", [50, 100, 200])
def test_ratios_inside_the_default_bounds_pass(length: int) -> None:
    assert check_length_ratio(item("b" * length), context()) == []


def test_too_short_translation_is_flagged() -> None:
    [finding] = check_length_ratio(item("b" * 30), context())

    assert finding.check == "length_ratio"
    assert finding.severity == "warning"
    assert finding.message == "The translation is much shorter than the original (30%)."
    assert finding.data == {"ratio": 0.3, "min": 0.5, "max": 2.0}


def test_too_long_translation_is_flagged() -> None:
    [finding] = check_length_ratio(item("b" * 250), context())

    assert finding.message == "The translation is much longer than the original (250%)."
    assert finding.data == {"ratio": 2.5, "min": 0.5, "max": 2.0}


def test_unknown_source_language_uses_the_default_bounds() -> None:
    [finding] = check_length_ratio(item("b" * 250), context(source="auto"))

    assert (finding.data["min"], finding.data["max"]) == (0.5, 2.0)


def test_short_sources_are_skipped() -> None:
    short = "a" * (MIN_SOURCE_CHARS - 1)

    assert check_length_ratio(item("b" * 200, source=short), context()) == []


def test_placeholders_and_whitespace_do_not_count() -> None:
    source = "⟦1⟧" + "a " * 30 + "⟦/1⟧"  # 59 plain characters once whitespace is collapsed
    translation = "⟦1⟧" + "b" * 59 + "   ⟦/1⟧"

    assert check_length_ratio(item(translation, source=source), context()) == []


def test_configured_default_bounds_apply() -> None:
    strict = LengthRatioConfig(min=0.9, max=1.1)

    assert check_length_ratio(item("b" * 80), context(config=strict))
    assert check_length_ratio(item("b" * 100), context(config=strict)) == []


def test_pair_bounds_override_the_default() -> None:
    config = LengthRatioConfig(pairs={"en:de": RatioBounds(min=1.0, max=1.5)})

    assert check_length_ratio(item("b" * 90), context(target="de", config=config))
    assert check_length_ratio(item("b" * 90), context(target="fr", config=config)) == []


def test_resolve_bounds_prefers_exact_tags_then_primary_subtags() -> None:
    exact = RatioBounds(min=0.6, max=1.6)
    primary = RatioBounds(min=0.7, max=1.7)
    config = LengthRatioConfig(pairs={"en:pt-BR": exact, "en:pt": primary})

    assert resolve_bounds(config, "en", "pt-BR") == exact
    assert resolve_bounds(config, "en-US", "pt-BR") == exact
    assert resolve_bounds(config, "en", "pt-PT") == primary
    assert resolve_bounds(config, "EN-GB", "PT") == primary


def test_dense_scripts_get_built_in_bounds() -> None:
    config = LengthRatioConfig()

    assert resolve_bounds(config, "en", "ja") == TO_DENSE
    assert resolve_bounds(config, None, "zh-Hant") == TO_DENSE
    assert resolve_bounds(config, "ko", "en") == FROM_DENSE
    assert resolve_bounds(config, "ja", "zh") == RatioBounds(min=config.min, max=config.max)


def test_english_to_japanese_is_not_flagged_for_being_short() -> None:
    source = "The quick brown fox jumps over the lazy dog near the river bank."
    translation = "素早い茶色の狐が川岸の近くで怠け者の犬を飛び越える。"

    assert check_length_ratio(item(translation, source=source), context(target="ja")) == []


def test_configured_pair_beats_the_built_in_dense_bounds() -> None:
    config = LengthRatioConfig(pairs={"en:ja": RatioBounds(min=0.9, max=1.0)})

    assert resolve_bounds(config, "en", "ja") == RatioBounds(min=0.9, max=1.0)


@pytest.mark.parametrize(
    "data",
    [
        {"min": 2.0, "max": 1.0},
        {"min": 0, "max": 1.0},
        {"pairs": {"english-japanese": {"min": 0.1, "max": 1}}},
        {"pairs": {"en:": {"min": 0.1, "max": 1}}},
    ],
)
def test_invalid_length_ratio_config_is_rejected(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        LengthRatioConfig.model_validate(data)
