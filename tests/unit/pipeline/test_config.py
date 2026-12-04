"""The minimal pipeline configuration and glossary files (E02); E04 extends the model."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from openbooktranslation.pipeline.config import (
    ConfigError,
    PipelineConfig,
    UnknownPresetError,
    available_presets,
    is_language_tag,
    load_config,
    load_preset,
    save_config,
)
from openbooktranslation.pipeline.glossary import GlossaryEntry, load_glossary, save_glossary


def test_presets_are_available() -> None:
    assert available_presets() == ["fast", "quality"]


@pytest.mark.parametrize(("name", "effort"), [("fast", "low"), ("quality", "high")])
def test_presets_load(name: str, effort: str) -> None:
    config = load_preset(name, target_language="pt-BR")
    assert config.version == 1
    assert (config.source_language, config.target_language) == ("auto", "pt-BR")
    extra = config.model_extra
    assert extra is not None
    assert extra["engine"]["effort"] == effort
    assert set(extra) >= {"engine", "stages", "output", "segmentation"}


def test_presets_differ_in_quality_stages() -> None:
    fast = load_preset("fast", target_language="de").model_extra
    quality = load_preset("quality", target_language="de", source_language="en").model_extra
    assert fast is not None
    assert quality is not None
    assert fast["stages"]["analyze"]["enabled"] is False
    assert fast["stages"]["review"] == {"enabled": False, "llm_pass": False}
    assert quality["stages"]["analyze"]["enabled"] is True
    assert quality["stages"]["review"] == {"enabled": True, "llm_pass": True}


def test_unknown_preset() -> None:
    with pytest.raises(UnknownPresetError, match="turbo"):
        load_preset("turbo", target_language="de")
    with pytest.raises(UnknownPresetError):
        load_preset("../fast", target_language="de")


@pytest.mark.parametrize("tag", ["en", "pt-BR", "zh-Hant-TW", "sr-Latn", "gsw", "es-419"])
def test_language_tags_accepted(tag: str) -> None:
    assert is_language_tag(tag)
    assert PipelineConfig(target_language=tag).target_language == tag


@pytest.mark.parametrize("tag", ["", "e", "english language", "pt_BR", "../x", "pt-", "auto"])
def test_bad_target_languages_rejected(tag: str) -> None:
    with pytest.raises(ValidationError):
        PipelineConfig(target_language=tag)


def test_source_language_may_be_auto() -> None:
    assert PipelineConfig(target_language="de").source_language == "auto"
    with pytest.raises(ValidationError):
        PipelineConfig(target_language="de", source_language="??")


def test_round_trip_keeps_unknown_sections(tmp_path: Path) -> None:
    path = tmp_path / "pipeline.yaml"
    config = load_preset("quality", target_language="ja")
    save_config(path, config)
    assert load_config(path) == config
    text = path.read_text(encoding="utf-8")
    assert text.index("version") < text.index("target_language") < text.index("engine")


def test_load_config_errors(tmp_path: Path) -> None:
    path = tmp_path / "pipeline.yaml"
    with pytest.raises(ConfigError, match="not found"):
        load_config(path)
    path.write_text("version: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="YAML"):
        load_config(path)
    path.write_text("- a list\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="mapping"):
        load_config(path)
    path.write_text("version: 2\ntarget_language: de\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="version"):
        load_config(path)


def test_glossary_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "glossary.yaml"
    save_glossary(path, [])
    assert load_glossary(path) == []
    entries = [
        GlossaryEntry(term="Hogwarts", translation="Hogwarts", note="never translate"),
        GlossaryEntry(term="wand", translation="varinha"),
    ]
    save_glossary(path, entries)
    assert load_glossary(path) == entries


def test_glossary_missing_or_empty_file_is_empty(tmp_path: Path) -> None:
    path = tmp_path / "glossary.yaml"
    assert load_glossary(path) == []
    path.write_text("", encoding="utf-8")
    assert load_glossary(path) == []


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("[unclosed", "YAML"),
        ("term: x\n", "list"),
        ("- {term: '', translation: x}\n", "term"),
        ("- {term: x, translation: y, colour: red}\n", "colour"),
    ],
)
def test_glossary_errors(tmp_path: Path, text: str, match: str) -> None:
    path = tmp_path / "glossary.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=match):
        load_glossary(path)
