"""Pipeline configuration (``pipeline.yaml``) and presets (architecture §4).

:class:`PipelineConfig` is the typed model of a project's ``pipeline.yaml``. Every section is
validated and unknown keys are rejected with a message that names the allowed keys (and the
closest match, for typos). Presets (``presets/*.yaml``) are complete configurations that are
copied into a project's ``pipeline.yaml`` at import and edited there.
"""

from __future__ import annotations

import difflib
import os
import re
import tempfile
from importlib import resources
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pydantic_core import ErrorDetails

from openbooktranslation.engines.base import DEFAULT_CLAUDE_MODEL, Effort
from openbooktranslation.engines.registry import UnknownEngineError, get_engine_info
from openbooktranslation.formats.base import FormatOptions

AUTO_LANGUAGE = "auto"
DEFAULT_ENGINE = "claude-subscription"
MAX_STYLE_PROMPT_CHARS = 10_000
"""Keeps the rendered system prompt far below the 128 KiB command-line argument limit."""

CONFIG_HEADER = "# OpenBookTranslation pipeline configuration (docs/architecture.md §4).\n"

# A pragmatic BCP 47 shape check: a 2-3 letter primary subtag, then alphanumeric subtags.
_LANGUAGE_TAG_RE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*")

OutputFormat = Literal["epub", "bilingual-epub", "md", "txt", "docx"]

_OUTPUT_FORMATS: dict[str, tuple[OutputFormat, ...]] = {
    "epub": ("epub",),
    "md": ("md",),
    "txt": ("txt",),
    "docx": ("docx", "epub"),
}


def valid_output_formats(source_format: str) -> tuple[OutputFormat, ...]:
    """The output formats that can be written for a source format (the first is the default).

    Writers produce a translated copy of the source, so the output keeps the source's format;
    DOCX books can also be exported as EPUB (built from the model, E08). PDF books are stored
    as EPUB (converted at import), so their source format is ``epub``. ``bilingual-epub``
    (E07) will be added for EPUB sources.
    """
    return _OUTPUT_FORMATS.get(source_format, ())


class ConfigError(Exception):
    """A configuration file (``pipeline.yaml``, ``glossary.yaml``) is missing or invalid."""


class UnknownPresetError(ValueError):
    """No preset with this name exists."""


def is_language_tag(value: str) -> bool:
    """Whether ``value`` looks like a BCP 47 language tag (``en``, ``pt-BR``, ``zh-Hant``)."""
    return _LANGUAGE_TAG_RE.fullmatch(value) is not None and value.lower() != AUTO_LANGUAGE


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EngineConfig(_Section):
    """Which engine translates, with which model and how many parallel requests."""

    id: str = DEFAULT_ENGINE
    """A registered engine id (``claude-subscription``, ``anthropic-api``, ``fake``, ...)."""
    model: str = Field(default=DEFAULT_CLAUDE_MODEL, min_length=1)
    effort: Effort = "medium"
    """Mapped per engine; ignored by engines that do not support it."""
    concurrency: int = Field(default=1, ge=1, le=16)
    """Parallel chunk requests. Keep 1-2 for subscriptions."""

    @field_validator("id")
    @classmethod
    def _check_engine(cls, value: str) -> str:
        try:
            get_engine_info(value)
        except UnknownEngineError as exc:
            raise ValueError(str(exc)) from None
        return value


class AnalyzeStage(_Section):
    """Glossary and style analysis before translating (E07)."""

    enabled: bool = False


class ContextConfig(_Section):
    previous_blocks: int = Field(default=3, ge=0, le=50)
    """How many previous source/translation pairs of the same document go with each chunk."""


class TranslateStage(_Section):
    chunk_tokens: int = Field(default=2000, ge=1, le=200_000)
    """Token budget of a chunk (estimated source tokens). An oversized block is its own chunk."""
    max_retries: int = Field(default=2, ge=0, le=10)
    """Retries of a chunk after invalid output, before the split-in-half fallback."""
    context: ContextConfig = ContextConfig()
    style_prompt: str = Field(default="", max_length=MAX_STYLE_PROMPT_CHARS)
    """Free text, e.g. "keep the archaic tone; translate idioms naturally"."""


class ReviewStage(_Section):
    """Quality checks and an optional LLM revision pass (E07)."""

    enabled: bool = False
    llm_pass: bool = False


class StagesConfig(_Section):
    analyze: AnalyzeStage = AnalyzeStage()
    translate: TranslateStage = TranslateStage()
    review: ReviewStage = ReviewStage()


class OutputConfig(_Section):
    format: OutputFormat = "epub"
    """Must be valid for the source (``epub`` for EPUB, ``md`` for Markdown, ``txt`` for TXT);
    ``bilingual-epub`` arrives with E07."""


class SegmentationConfig(_Section):
    skip_selectors: list[str] = Field(default_factory=list[str])
    """Extra CSS selectors for elements that are never translated. They are applied when the
    book is imported (segmentation happens once); changing them later needs a re-import."""

    @field_validator("skip_selectors")
    @classmethod
    def _non_empty(cls, value: list[str]) -> list[str]:
        if any(not selector.strip() for selector in value):
            raise ValueError("selectors must not be empty")
        return value


class PipelineConfig(_Section):
    """The contents of a project's ``pipeline.yaml``."""

    version: Literal[1] = 1
    source_language: str = AUTO_LANGUAGE
    """``auto`` (detect) or a BCP 47 tag."""
    target_language: str
    """BCP 47 tag, e.g. ``pt-BR``."""
    engine: EngineConfig = EngineConfig()
    stages: StagesConfig = StagesConfig()
    output: OutputConfig = OutputConfig()
    segmentation: SegmentationConfig = SegmentationConfig()

    @field_validator("source_language")
    @classmethod
    def _check_source_language(cls, value: str) -> str:
        if value != AUTO_LANGUAGE and not is_language_tag(value):
            raise ValueError(f"not a language tag (or 'auto'): {value!r}")
        return value

    @field_validator("target_language")
    @classmethod
    def _check_target_language(cls, value: str) -> str:
        if not is_language_tag(value):
            raise ValueError(f"not a language tag: {value!r}")
        return value


def pipeline_json_schema() -> dict[str, Any]:
    """The JSON schema of :class:`PipelineConfig` (for the settings form of the web UI)."""
    return PipelineConfig.model_json_schema()


def format_options_for(config: PipelineConfig, base: FormatOptions | None = None) -> FormatOptions:
    """``base`` (default options if ``None``) with the config's ``skip_selectors`` applied."""
    options = base or FormatOptions()
    segmentation = options.segmentation.model_copy(
        update={"skip_selectors": tuple(config.segmentation.skip_selectors)}
    )
    return options.model_copy(update={"segmentation": segmentation})


def _presets_dir() -> Any:
    return resources.files("openbooktranslation.pipeline") / "presets"


def available_presets() -> list[str]:
    """Names of the built-in presets (``fast``, ``quality``)."""
    return sorted(
        entry.name.removesuffix(".yaml")
        for entry in _presets_dir().iterdir()
        if entry.name.endswith(".yaml")
    )


def _read_mapping(text: str, origin: str) -> dict[str, Any]:
    try:
        raw: Any = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{origin}: not valid YAML ({exc})") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{origin}: expected a mapping at the top level")
    mapping = cast("dict[Any, Any]", raw)
    return {str(key): value for key, value in mapping.items()}


def _known_keys(model: type[BaseModel], path: tuple[int | str, ...]) -> list[str] | None:
    """The keys allowed in the mapping at ``path`` inside ``model``, if it is a nested model."""
    current = model
    for part in path:
        field = current.model_fields.get(str(part))
        annotation = None if field is None else field.annotation
        if not (isinstance(annotation, type) and issubclass(annotation, BaseModel)):
            return None
        current = annotation
    return list(current.model_fields)


def _describe(error: ErrorDetails, model: type[BaseModel] | None) -> str:
    if error["type"] != "extra_forbidden" or model is None or not error["loc"]:
        return error["msg"]
    *parent, key = error["loc"]
    known = _known_keys(model, tuple(parent))
    if known is None:
        return "unknown key"
    message = f"unknown key; allowed keys here: {', '.join(known)}"
    close = difflib.get_close_matches(str(key), known, n=1)
    if close:
        message += f" (did you mean {close[0]!r}?)"
    return message


def format_validation_error(exc: ValidationError, model: type[BaseModel] | None = None) -> str:
    """One line per error; unknown keys of ``model`` list the allowed keys and the closest one."""
    lines: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "<root>"
        lines.append(f"  - {location}: {_describe(error, model)}")
    return "\n".join(lines)


def _validate(data: dict[str, Any], origin: str) -> PipelineConfig:
    try:
        return PipelineConfig.model_validate(data)
    except ValidationError as exc:
        details = format_validation_error(exc, PipelineConfig)
        raise ConfigError(f"{origin}: invalid pipeline config:\n{details}") from exc


def load_preset(
    name: str, *, target_language: str, source_language: str = AUTO_LANGUAGE
) -> PipelineConfig:
    """A preset with the project's languages filled in."""
    if name not in available_presets():
        raise UnknownPresetError(
            f"unknown preset {name!r}; available: {', '.join(available_presets())}"
        )
    text = (_presets_dir() / f"{name}.yaml").read_text(encoding="utf-8")
    data = _read_mapping(text, f"preset {name}")
    data.update(source_language=source_language, target_language=target_language)
    # Keep version and languages first, as in the documented file layout.
    ordered = {key: data.pop(key) for key in ("version", "source_language", "target_language")}
    try:
        return PipelineConfig.model_validate(ordered | data)
    except ValidationError as exc:
        # Invalid languages are the caller's mistake, not the preset's.
        raise ValueError(format_validation_error(exc, PipelineConfig)) from exc


def load_config(path: Path) -> PipelineConfig:
    """Load and validate a ``pipeline.yaml`` file."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"{path}: not found") from exc
    return _validate(_read_mapping(text, str(path)), str(path))


def atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` through a temporary file, so readers never see half a file."""
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def dump_yaml(data: Any) -> str:
    text: str = yaml.safe_dump(  # pyright: ignore[reportUnknownMemberType] - partial stubs
        data, sort_keys=False, allow_unicode=True, default_flow_style=False
    )
    return text


def _leading_comments(path: Path) -> str:
    """The comment block at the top of an existing file (kept when the file is rewritten)."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except (FileNotFoundError, UnicodeDecodeError):
        return ""
    header: list[str] = []
    for line in lines:
        if not line.startswith("#"):
            break
        header.append(line if line.endswith("\n") else line + "\n")
    return "".join(header)


def save_config(path: Path, config: PipelineConfig) -> None:
    """Write ``config`` to ``path``.

    The comment block at the top of an existing file is kept (a new file gets a short header);
    other comments are not, since the file is rewritten from the validated model.
    """
    header = _leading_comments(path) or CONFIG_HEADER
    atomic_write_text(path, header + dump_yaml(config.model_dump(mode="json")))
