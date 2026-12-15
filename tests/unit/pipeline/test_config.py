"""The pipeline configuration (E02 minimal model, typed in E04) and the glossary files."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from openbooktranslation.engines.base import DEFAULT_CLAUDE_MODEL
from openbooktranslation.formats.base import FormatOptions
from openbooktranslation.formats.epub.ereader import EreaderOptions
from openbooktranslation.formats.pdf_export import PdfOptions
from openbooktranslation.pipeline.config import (
    ConfigError,
    EreaderConfig,
    PipelineConfig,
    PipelineDefaultsError,
    SegmentationConfig,
    StageEngine,
    UnknownPresetError,
    apply_pipeline_defaults,
    available_presets,
    format_options_for,
    format_validation_error,
    is_language_tag,
    load_config,
    load_preset,
    merge_config_data,
    pipeline_json_schema,
    save_config,
    stage_engine_config,
    valid_output_formats,
    validate_pipeline_defaults,
)
from openbooktranslation.pipeline.glossary import GlossaryEntry, load_glossary, save_glossary


def test_presets_are_available() -> None:
    assert available_presets() == ["fast", "quality"]


@pytest.mark.parametrize(("name", "effort"), [("fast", "low"), ("quality", "high")])
def test_presets_load(name: str, effort: str) -> None:
    config = load_preset(name, target_language="pt-BR")
    assert config.version == 1
    assert (config.source_language, config.target_language) == ("auto", "pt-BR")
    assert config.engine.effort == effort
    assert config.engine.id == "claude-subscription"
    assert config.engine.concurrency == 1
    assert config.stages.translate.chunk_tokens == 2000
    assert config.stages.translate.max_retries == 2
    assert config.stages.translate.context.previous_blocks == 3
    assert config.output.format == "epub"
    assert config.segmentation.skip_selectors == []


def test_presets_differ_in_quality_stages() -> None:
    fast = load_preset("fast", target_language="de")
    quality = load_preset("quality", target_language="de", source_language="en")
    assert fast.stages.analyze.enabled is False
    assert (fast.stages.review.enabled, fast.stages.review.llm_pass) == (False, False)
    assert quality.stages.analyze.enabled is True
    assert fast.stages.analyze.coverage == "sample"
    assert quality.stages.analyze.coverage == "full"
    assert (quality.stages.review.enabled, quality.stages.review.llm_pass) == (True, True)
    # The review reads every paragraph with the quality preset (E18-3); the default lets the
    # engine choose.
    assert quality.stages.review.llm_scope == "all"
    assert fast.stages.review.llm_scope == "auto"
    assert PipelineConfig(target_language="de").stages.review.llm_scope == "auto"


def test_presets_match_the_model_defaults_except_effort_and_stages() -> None:
    fast = load_preset("fast", target_language="de")
    default = PipelineConfig(target_language="de")
    assert fast.engine.model_copy(update={"effort": "medium"}) == default.engine
    assert fast.stages.translate == default.stages.translate
    assert fast.output == default.output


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


def test_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "pipeline.yaml"
    config = load_preset("quality", target_language="ja")
    config = config.model_copy(
        update={
            "stages": config.stages.model_copy(
                update={
                    "translate": config.stages.translate.model_copy(
                        update={"style_prompt": "Keep the archaic tone.", "chunk_tokens": 900}
                    )
                }
            ),
            "segmentation": SegmentationConfig(skip_selectors=["span.latin"]),
        }
    )
    save_config(path, config)
    assert load_config(path) == config
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# ")
    assert text.index("version") < text.index("target_language") < text.index("engine")


def test_save_keeps_the_leading_comment_block(tmp_path: Path) -> None:
    path = tmp_path / "pipeline.yaml"
    path.write_text("# my notes\n# second line\nversion: 1\ntarget_language: de\n", "utf-8")
    config = load_config(path)
    save_config(path, config.model_copy(update={"target_language": "fr"}))
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# my notes\n# second line\n")
    assert load_config(path).target_language == "fr"


def test_minimal_file_gets_defaults(tmp_path: Path) -> None:
    path = tmp_path / "pipeline.yaml"
    path.write_text("version: 1\ntarget_language: de\n", encoding="utf-8")
    assert load_config(path) == PipelineConfig(target_language="de")


@pytest.mark.parametrize(
    ("yaml_text", "expected"),
    [
        ("colour: red\n", ["colour", "allowed keys here: version, source_language"]),
        (
            "stages:\n  translate:\n    chunk_token: 10\n",
            ["stages.translate.chunk_token", "did you mean 'chunk_tokens'?"],
        ),
        ("engine:\n  modle: x\n", ["engine.modle", "did you mean 'model'?"]),
        ("output:\n  format: mobi\n", ["output.format"]),  # pdf became valid in E16
        ("output:\n  pdf:\n    page_size: b5\n", ["output.pdf.page_size"]),
        ("engine:\n  id: gpt-cli\n", ["engine.id", "Unknown engine 'gpt-cli'"]),
        ("engine:\n  concurrency: 0\n", ["engine.concurrency"]),
        ("segmentation:\n  skip_selectors: ['  ']\n", ["skip_selectors", "empty"]),
        ("stages:\n  translate:\n    context: {previous_blocks: -1}\n", ["previous_blocks"]),
    ],
)
def test_invalid_config_messages(tmp_path: Path, yaml_text: str, expected: list[str]) -> None:
    path = tmp_path / "pipeline.yaml"
    path.write_text("version: 1\ntarget_language: de\n" + yaml_text, encoding="utf-8")
    with pytest.raises(ConfigError) as info:
        load_config(path)
    for fragment in expected:
        assert fragment in str(info.value)


def test_unknown_key_below_a_scalar_is_reported_plainly() -> None:
    with pytest.raises(ValidationError) as info:
        PipelineConfig.model_validate({"target_language": "de", "version": {"x": 1}})
    assert "version" in format_validation_error(info.value, PipelineConfig)


def test_json_schema_is_exported() -> None:
    schema = pipeline_json_schema()
    assert schema["title"] == "PipelineConfig"
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]) == {
        "version",
        "source_language",
        "target_language",
        "engine",
        "stages",
        "output",
        "segmentation",
        "embeddings",
    }
    assert schema["required"] == ["target_language"]
    defs = schema["$defs"]
    assert defs["TranslateStage"]["properties"]["chunk_tokens"]["minimum"] == 1
    assert defs["OutputConfig"]["properties"]["format"]["enum"] == [
        "epub",
        "bilingual-epub",
        "md",
        "txt",
        "docx",
        "pdf",
    ]
    page_sizes = defs["PdfConfig"]["properties"]["page_size"]["enum"]
    assert page_sizes == ["a5", "a4", "us-letter", "6x9in"]
    json.dumps(schema)  # serializable as-is


def test_source_dialogue_is_an_optional_dialogue_style(tmp_path: Path) -> None:
    assert PipelineConfig(target_language="de").stages.analyze.source_dialogue is None
    path = tmp_path / "pipeline.yaml"
    path.write_text(
        "version: 1\ntarget_language: de\nstages:\n  analyze:\n    source_dialogue: dashes\n",
        encoding="utf-8",
    )
    assert load_config(path).stages.analyze.source_dialogue == "dashes"
    props = pipeline_json_schema()["$defs"]["AnalyzeStage"]["properties"]
    assert "source_dialogue" in props
    path.write_text(
        "version: 1\ntarget_language: de\nstages:\n  analyze:\n    source_dialogue: x\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_config(path)


def test_format_options_for_applies_skip_selectors() -> None:
    config = PipelineConfig(
        target_language="de", segmentation=SegmentationConfig(skip_selectors=["div.poem"])
    )
    base = FormatOptions(chapter_patterns=("^part",))
    options = format_options_for(config, base)
    assert options.segmentation.skip_selectors == ("div.poem",)
    assert options.chapter_patterns == ("^part",)
    assert format_options_for(PipelineConfig(target_language="de")) == FormatOptions()


def test_valid_output_formats() -> None:
    assert valid_output_formats("epub") == ("epub", "bilingual-epub", "pdf")
    assert valid_output_formats("md") == ("md", "pdf")
    assert valid_output_formats("txt") == ("txt", "pdf")
    assert valid_output_formats("docx") == ("docx", "epub", "pdf")
    assert valid_output_formats("pdf") == ()


@pytest.mark.parametrize("source", ["epub", "md", "txt", "docx"])
def test_pdf_is_valid_for_every_source_but_never_the_default(source: str) -> None:
    valid = valid_output_formats(source)
    assert valid[-1] == "pdf"
    assert valid[0] == source


def test_pdf_section_defaults_options_and_limits() -> None:
    config = PipelineConfig(target_language="de")
    assert config.output.pdf.page_size == "a5"
    assert config.output.pdf.toc is True
    assert config.output.pdf.options() == PdfOptions()
    assert config.output.pdf.options().system_fonts is True

    data = config.model_dump()
    data["output"].update(format="pdf", pdf={"page_size": "6x9in", "toc": False})
    custom = PipelineConfig.model_validate(data)
    assert custom.output.format == "pdf"
    assert custom.output.pdf.options() == PdfOptions(page_size="6x9in", toc=False)

    data["output"]["pdf"] = {"page_size": "b5"}
    with pytest.raises(ValidationError, match="page_size"):
        PipelineConfig.model_validate(data)
    data["output"]["pdf"] = {"margins": 2}
    with pytest.raises(ValidationError, match="margins"):
        PipelineConfig.model_validate(data)


def test_the_pdf_section_round_trips_through_pipeline_yaml(tmp_path: Path) -> None:
    path = tmp_path / "pipeline.yaml"
    data = PipelineConfig(target_language="de").model_dump()
    data["output"]["pdf"] = {"page_size": "us-letter", "toc": False}
    save_config(path, PipelineConfig.model_validate(data))

    assert "  pdf:\n    page_size: us-letter\n    toc: false\n" in path.read_text(encoding="utf-8")
    assert load_config(path).output.pdf.page_size == "us-letter"
    # an older pipeline.yaml without the section gets the defaults
    path.write_text("version: 1\ntarget_language: de\noutput:\n  format: epub\n", encoding="utf-8")
    assert load_config(path).output.pdf.page_size == "a5"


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


def test_ereader_section_defaults_and_limits() -> None:
    config = PipelineConfig(target_language="de")
    ereader = config.output.ereader
    assert ereader.enabled
    assert ereader.page_numbers == "synthetic"
    assert ereader.chars_per_page == 1850
    assert ereader.options() == EreaderOptions()
    custom = EreaderConfig(
        page_numbers="off", chars_per_page=900, normalize_cover=False, upgrade_epub2=False
    )
    assert custom.options() == EreaderOptions(
        page_numbers="off", chars_per_page=900, normalize_cover=False, upgrade_epub2=False
    )
    for value in (499, 10_001):
        with pytest.raises(ValidationError):
            EreaderConfig(chars_per_page=value)
    with pytest.raises(ValidationError):
        EreaderConfig.model_validate({"page_numbers": "print"})


# ---------------------------------------------------------------- app-wide defaults (E12)


def test_merge_config_data_merges_mappings_and_replaces_the_rest() -> None:
    base = {"a": {"b": 1, "c": [1, 2]}, "d": 4}
    overrides = {"a": {"c": [3], "e": 5}, "f": {"g": 6}}

    assert merge_config_data(base, overrides) == {
        "a": {"b": 1, "c": [3], "e": 5},
        "d": 4,
        "f": {"g": 6},
    }
    assert base == {"a": {"b": 1, "c": [1, 2]}, "d": 4}  # not modified


def test_valid_pipeline_defaults_are_returned_as_given() -> None:
    defaults = {"engine": {"effort": "high"}, "stages": {"review": {"enabled": True}}}

    assert validate_pipeline_defaults(defaults) == defaults


def test_invalid_pipeline_defaults_list_every_problem_with_its_path() -> None:
    with pytest.raises(PipelineDefaultsError) as info:
        validate_pipeline_defaults(
            {"target_language": "de", "engine": {"id": "fake", "model": "m"}}
        )
    assert [path for path, _, _ in info.value.errors] == [
        "target_language",
        "engine.id",
        "engine.model",
    ]

    with pytest.raises(PipelineDefaultsError) as info:
        validate_pipeline_defaults(
            {"stages": {"translate": {"chunk_tokenz": 5, "max_retries": -1}}}
        )
    errors = {path: (message, kind) for path, message, kind in info.value.errors}
    assert errors["stages.translate.chunk_tokenz"][1] == "extra_forbidden"
    assert "did you mean 'chunk_tokens'" in errors["stages.translate.chunk_tokenz"][0]
    assert errors["stages.translate.max_retries"][1] == "greater_than_equal"
    assert "invalid pipeline_defaults" in str(info.value)


def test_apply_pipeline_defaults_over_a_preset() -> None:
    preset = load_preset("fast", target_language="pt-BR")

    config = apply_pipeline_defaults(
        preset, {"engine": {"id": "fake"}, "output": {"ereader": {"page_numbers": "off"}}}
    )

    assert config.engine.id == "fake"
    assert config.engine.effort == preset.engine.effort
    assert config.output.ereader.page_numbers == "off"
    assert config.target_language == "pt-BR"
    assert apply_pipeline_defaults(preset, {}) is preset


def test_apply_pipeline_defaults_that_do_not_fit_is_a_config_error() -> None:
    preset = load_preset("fast", target_language="pt-BR")

    with pytest.raises(ConfigError, match="pipeline_defaults"):
        apply_pipeline_defaults(preset, {"engine": {"id": "nope"}})


# ---------------------------------------------------------------- an engine per stage (E18-4)


def test_stages_use_the_translation_engine_by_default() -> None:
    config = load_preset("quality", target_language="pt-BR")

    assert config.stages.analyze.engine is None
    assert config.stages.review.engine is None
    assert stage_engine_config(config, "analyze") is config
    assert stage_engine_config(config, "review") is config


def test_a_stage_engine_is_validated() -> None:
    with pytest.raises(ValidationError, match="Unknown engine 'nope'"):
        StageEngine(id="nope")
    with pytest.raises(ValidationError, match="model"):
        StageEngine(id="fake", model="")
    with pytest.raises(ValidationError, match="effort"):
        StageEngine.model_validate({"id": "fake", "effort": "extreme"})
    with pytest.raises(ValidationError, match="Extra inputs"):
        StageEngine.model_validate({"id": "fake", "concurrency": 2})
    with pytest.raises(ValidationError, match="Field required"):
        StageEngine.model_validate({"model": "x"})


def _with_stage_engines(**engines: dict[str, object] | None) -> PipelineConfig:
    config = load_preset("quality", target_language="pt-BR")
    data = config.model_dump()
    data["engine"].update(id="claude-subscription", model="claude-haiku-4-5", concurrency=3)
    for stage, engine in engines.items():
        data["stages"][stage]["engine"] = engine
    return PipelineConfig.model_validate(data)


def test_stage_engine_config_replaces_only_the_engine_section() -> None:
    config = _with_stage_engines(
        analyze={"id": "ollama", "model": "gemma4:e4b", "effort": "high"},
        review={"id": "anthropic-api", "model": "claude-opus-5-5"},
    )

    analysis = stage_engine_config(config, "analyze")
    assert analysis.engine.model_dump() == {
        "id": "ollama",
        "model": "gemma4:e4b",
        "effort": "high",
        "concurrency": 3,  # the translation engine's
    }
    assert analysis.stages == config.stages
    assert analysis.target_language == config.target_language
    review = stage_engine_config(config, "review")
    assert (review.engine.id, review.engine.model) == ("anthropic-api", "claude-opus-5-5")
    assert review.engine.effort == config.engine.effort  # not set: the translation engine's
    assert config.engine.id == "claude-subscription"  # the original is untouched


@pytest.mark.parametrize(
    ("translation", "stage", "model"),
    [
        # Same engine: its model is the translation model.
        (("ollama", "gemma4:e4b"), "ollama", "gemma4:e4b"),
        # A Claude engine: the translation model when it is a Claude model, else the default.
        (("claude-subscription", "claude-haiku-4-5"), "anthropic-api", "claude-haiku-4-5"),
        (("ollama", "gemma4:e4b"), "anthropic-api", DEFAULT_CLAUDE_MODEL),
        # Any other engine: "default", which means the tool's own default model.
        (("claude-subscription", "claude-haiku-4-5"), "codex-cli", "default"),
        (("ollama", "gemma4:e4b"), "gemini-cli", "default"),
    ],
)
def test_a_stage_engine_without_a_model_gets_a_sensible_one(
    translation: tuple[str, str], stage: str, model: str
) -> None:
    config = load_preset("fast", target_language="pt-BR")
    data = config.model_dump()
    data["engine"].update(id=translation[0], model=translation[1])
    data["stages"]["review"]["engine"] = {"id": stage}

    resolved = stage_engine_config(PipelineConfig.model_validate(data), "review")

    assert (resolved.engine.id, resolved.engine.model) == (stage, model)


def test_stage_engines_round_trip_through_pipeline_yaml(tmp_path: Path) -> None:
    config = _with_stage_engines(analyze={"id": "ollama", "model": "m", "effort": None})
    path = tmp_path / "pipeline.yaml"

    save_config(path, config)

    assert load_config(path) == config
    assert load_config(path).stages.review.engine is None


def test_stage_engines_are_valid_pipeline_defaults_and_null_means_the_translation_engine() -> None:
    defaults = {
        "stages": {
            "analyze": {"engine": {"id": "ollama", "model": "gemma4:e4b"}},
            "review": {"engine": None},
        }
    }

    assert validate_pipeline_defaults(defaults) == defaults
    preset = load_preset("quality", target_language="pt-BR")
    config = apply_pipeline_defaults(preset, defaults)
    assert config.stages.analyze.engine == StageEngine(id="ollama", model="gemma4:e4b")
    assert config.stages.review.engine is None


def test_an_unknown_stage_engine_in_the_defaults_is_refused_with_its_path() -> None:
    with pytest.raises(PipelineDefaultsError) as info:
        validate_pipeline_defaults({"stages": {"review": {"engine": {"id": "gpt"}}}})
    [(path, message, _)] = info.value.errors
    assert path == "stages.review.engine.id"
    assert "Unknown engine 'gpt'" in message

    with pytest.raises(PipelineDefaultsError) as info:
        validate_pipeline_defaults({"stages": {"analyze": {"engine": {"model": "m"}}}})
    assert [path for path, _, _ in info.value.errors] == ["stages.analyze.engine.id"]


def test_a_partial_stage_engine_default_merges_into_the_one_of_the_preset() -> None:
    config = load_preset("fast", target_language="pt-BR")
    config = apply_pipeline_defaults(config, {"stages": {"review": {"engine": {"id": "fake"}}}})

    again = apply_pipeline_defaults(config, {"stages": {"review": {"engine": {"model": "m"}}}})

    assert again.stages.review.engine == StageEngine(id="fake", model="m")


# ---------------------------------------------------------------- embeddings (E17)


def test_embeddings_are_off_by_default() -> None:
    config = PipelineConfig(target_language="pt-BR")

    assert config.embeddings.provider == "none"
    assert config.embeddings.model is None
    assert config.stages.translate.context.similar_blocks == 2  # used only with embeddings
    assert config.stages.analyze.sampling == "openings"
    assert config.stages.review.meaning.enabled is True
    assert config.stages.review.meaning.min_similarity is None


def test_embedding_settings_are_validated() -> None:
    with pytest.raises(ValidationError, match="provider"):
        PipelineConfig.model_validate(
            {"target_language": "pt-BR", "embeddings": {"provider": "torch"}}
        )
    with pytest.raises(ValidationError, match="similar_blocks"):
        PipelineConfig.model_validate(
            {
                "target_language": "pt-BR",
                "stages": {"translate": {"context": {"similar_blocks": 11}}},
            }
        )
    with pytest.raises(ValidationError, match="sampling"):
        PipelineConfig.model_validate(
            {"target_language": "pt-BR", "stages": {"analyze": {"sampling": "random"}}}
        )


def test_embeddings_can_be_set_app_wide() -> None:
    defaults = {"embeddings": {"provider": "ollama", "model": "bge-m3"}}
    assert validate_pipeline_defaults(defaults) == defaults
    config = apply_pipeline_defaults(PipelineConfig(target_language="pt-BR"), defaults)
    assert (config.embeddings.provider, config.embeddings.model) == ("ollama", "bge-m3")


def test_analyze_coverage_is_sample_by_default_and_validated() -> None:
    assert PipelineConfig(target_language="pt-BR").stages.analyze.coverage == "sample"
    full = PipelineConfig.model_validate(
        {"target_language": "pt-BR", "stages": {"analyze": {"coverage": "full"}}}
    )
    assert full.stages.analyze.coverage == "full"
    with pytest.raises(ValidationError, match="coverage"):
        PipelineConfig.model_validate(
            {"target_language": "pt-BR", "stages": {"analyze": {"coverage": "half"}}}
        )
