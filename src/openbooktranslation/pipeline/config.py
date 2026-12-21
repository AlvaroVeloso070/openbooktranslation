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
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import ErrorDetails

from openbooktranslation.engines.base import DEFAULT_CLAUDE_MODEL, Effort
from openbooktranslation.engines.registry import UnknownEngineError, get_engine_info
from openbooktranslation.formats.base import FormatOptions
from openbooktranslation.formats.epub.ereader import (
    DEFAULT_CHARS_PER_PAGE,
    EreaderOptions,
    PageNumbers,
)
from openbooktranslation.formats.pdf_export.document import PageSize, PdfOptions

AUTO_LANGUAGE = "auto"
DEFAULT_ENGINE = "claude-subscription"
MAX_STYLE_PROMPT_CHARS = 10_000
"""Keeps the rendered system prompt far below the 128 KiB command-line argument limit."""

CONFIG_HEADER = "# OpenBookTranslation pipeline configuration (docs/architecture.md §4).\n"

# A pragmatic BCP 47 shape check: a 2-3 letter primary subtag, then alphanumeric subtags.
_LANGUAGE_TAG_RE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*")

OutputFormat = Literal["epub", "bilingual-epub", "md", "txt", "docx", "pdf"]

# PDF comes last everywhere, so the default (the first format) stays the source's own.
_OUTPUT_FORMATS: dict[str, tuple[OutputFormat, ...]] = {
    "epub": ("epub", "bilingual-epub", "pdf"),
    "md": ("md", "pdf"),
    "txt": ("txt", "pdf"),
    "docx": ("docx", "epub", "pdf"),
}


def valid_output_formats(source_format: str) -> tuple[OutputFormat, ...]:
    """The output formats that can be written for a source format (the first is the default).

    Writers produce a translated copy of the source, so the output keeps the source's format;
    EPUB sources can also be written as ``bilingual-epub`` (each original block followed by its
    translation). DOCX books can also be exported as EPUB (built from the model, E08). Every
    book can also be exported as ``pdf`` (made from the translated EPUB, E16). PDF books are
    stored as EPUB (converted at import), so their source format is ``epub`` and they get the
    EPUB choices, ``bilingual-epub`` included.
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


def _known_engine(value: str) -> str:
    try:
        get_engine_info(value)
    except UnknownEngineError as exc:
        raise ValueError(str(exc)) from None
    return value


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
        return _known_engine(value)


class StageEngine(_Section):
    """The engine of the analysis or of the review, when it is not the translation engine
    (E18-4). Absent (``None`` in its stage): the stage uses the translation engine."""

    id: str
    """A registered engine id."""
    model: str | None = Field(default=None, min_length=1)
    """``None``: that engine's own default model."""
    effort: Effort | None = None
    """``None``: the translation engine's effort."""

    @field_validator("id")
    @classmethod
    def _check_engine(cls, value: str) -> str:
        return _known_engine(value)


MAX_STYLE_NOTES_CHARS = 10_000

DialogueStyle = Literal["dashes", "quotes"]
"""How a translation punctuates dialogue: lines opened with a dash (—), or quotation marks."""

CONVENTIONAL_DIALOGUE: dict[str, DialogueStyle] = {
    **dict.fromkeys(("en", "de", "nl", "cs", "sk", "ja", "zh", "ko"), "quotes"),
    **dict.fromkeys(("pt", "es", "ca", "ru", "uk", "bg", "pl"), "dashes"),
}
"""The dialogue style published fiction uses, for languages with one firm convention (by
primary subtag). Elsewhere (French, Italian, ...) both are common and the analysis chooses."""


def conventional_dialogue(language: str) -> DialogueStyle | None:
    """The dialogue style of :data:`CONVENTIONAL_DIALOGUE` for ``language`` (BCP 47)."""
    return CONVENTIONAL_DIALOGUE.get(language.split("-", 1)[0].lower())


class AnalyzeStage(_Section):
    """Glossary and style analysis before translating (E07)."""

    enabled: bool = False
    """Run the analysis at the start of a job when it has not run yet (``obt analyze`` and the
    API run it on demand)."""
    engine: StageEngine | None = None
    """The engine of the analysis and of the title suggestion; ``None``: the translation engine."""
    sample_tokens: int = Field(default=600, ge=50, le=20_000)
    """Estimated tokens taken from the start of each chapter (headings are always taken)."""
    max_total_tokens: int = Field(default=24_000, ge=100, le=150_000)
    """Upper bound of the whole sample, so a long book stays one reasonable request."""
    batch_tokens: int | None = Field(default=None, ge=500, le=150_000)
    """Split the sample into calls of about this many tokens (whole chapters where they fit);
    ``None``: the engine's own choice (Ollama splits, the others send one call)."""
    style_notes: str = Field(default="", max_length=MAX_STYLE_NOTES_CHARS)
    """Style notes written by the analysis (editable); the translate prompt includes them."""
    dialogue: DialogueStyle | None = None
    """The dialogue punctuation of the whole translation, chosen by the analysis (editable):
    the translate and review prompts require it and the ``dialogue`` check flags the
    paragraphs that do not follow it. ``None``: no rule."""
    source_dialogue: DialogueStyle | None = None
    """How the original itself marks speech, computed by the analysis (editable): a thought
    or a quotation the original puts between quotation marks in a book that speaks with
    dashes is not dialogue. ``None``: unknown."""
    coverage: Literal["sample", "full"] = "sample"
    """``sample``: read a sample of the book up to ``max_total_tokens`` (``sampling`` chooses
    it). ``full``: read every section of the book, in batches (``batch_tokens``, the
    engine's own size or 20,000 tokens), so names that appear late reach the glossary."""
    sampling: Literal["openings", "diverse"] = "openings"
    """``openings``: headings and the start of each chapter. ``diverse`` (needs
    ``embeddings``): the same openings, then varied passages from anywhere in the book up to
    ``max_total_tokens`` (E17)."""


class ContextConfig(_Section):
    previous_blocks: int = Field(default=3, ge=0, le=50)
    """How many previous source/translation pairs of the same document go with each chunk."""
    similar_blocks: int = Field(default=2, ge=0, le=10)
    """How many already translated blocks most similar to the chunk, from anywhere in the
    book, go with it as well (E17). Only used when ``embeddings`` are on; ``0`` turns it off."""


class TranslateStage(_Section):
    chunk_tokens: int = Field(default=2000, ge=1, le=200_000)
    """Token budget of a chunk (estimated source tokens). An oversized block is its own chunk."""
    max_retries: int = Field(default=2, ge=0, le=10)
    """Retries of a chunk after invalid output, before the split-in-half fallback."""
    context: ContextConfig = ContextConfig()
    style_prompt: str = Field(default="", max_length=MAX_STYLE_PROMPT_CHARS)
    """Free text, e.g. "keep the archaic tone; translate idioms naturally"."""


class RatioBounds(_Section):
    """Accepted ``len(translation) / len(source)`` range (characters, placeholders ignored)."""

    min: float = Field(default=0.5, gt=0, le=100)
    max: float = Field(default=2.0, gt=0, le=100)

    @model_validator(mode="after")
    def _ordered(self) -> RatioBounds:
        if self.min >= self.max:
            raise ValueError(f"min ({self.min}) must be smaller than max ({self.max})")
        return self


class LengthRatioConfig(RatioBounds):
    """Length-ratio check bounds: a default range plus overrides per language pair.

    ``pairs`` keys are ``source:target`` language tags (``en:ja``); a key with primary subtags
    (``en:zh``) also matches regional tags (``en:zh-Hant``). Built-in defaults cover pairs
    whose scripts differ a lot in density (e.g. alphabetic → CJK)."""

    pairs: dict[str, RatioBounds] = Field(default_factory=dict[str, RatioBounds])

    @field_validator("pairs")
    @classmethod
    def _check_pairs(cls, value: dict[str, RatioBounds]) -> dict[str, RatioBounds]:
        for key in value:
            source, sep, target = key.partition(":")
            if not sep or not is_language_tag(source) or not is_language_tag(target):
                raise ValueError(f"pair keys look like 'en:ja', got {key!r}")
        return value


class MeaningCheckConfig(_Section):
    """The ``meaning`` QA check: sentences omitted from or added to a translation, found by
    aligning the sentences of both sides by their embeddings (needs ``embeddings``; E17)."""

    enabled: bool = True
    """Run the check when an embedding provider is configured."""
    min_similarity: float | None = Field(default=None, ge=-1, le=1)
    """Sentences less similar than this are not a translation of each other; ``None``: the
    model's built-in value."""


class ReviewStage(_Section):
    """Quality checks and an optional LLM revision pass (E07)."""

    enabled: bool = False
    """Run the deterministic QA checks after translating."""
    engine: StageEngine | None = None
    """The engine of the LLM pass; ``None``: the translation engine (a retranslation to repair
    a block always uses the translation engine)."""
    llm_pass: bool = False
    """Then ask the engine to correct the flagged translations (needs ``enabled``)."""
    llm_scope: Literal["auto", "findings", "all"] = "auto"
    """Blocks the LLM pass sends: those with QA findings, or every translated block; ``auto``:
    the engine decides (``EngineCapabilities.review_scope``: every block with a local model,
    the flagged ones otherwise)."""
    length_ratio: LengthRatioConfig = LengthRatioConfig()
    min_detect_chars: int = Field(default=40, ge=1, le=10_000)
    """Language detection is skipped for translations shorter than this (unreliable)."""
    meaning: MeaningCheckConfig = MeaningCheckConfig()


class StagesConfig(_Section):
    analyze: AnalyzeStage = AnalyzeStage()
    translate: TranslateStage = TranslateStage()
    review: ReviewStage = ReviewStage()


class BilingualConfig(_Section):
    """Options of the ``bilingual-epub`` output."""

    headings: Literal["both", "translation"] = "both"
    """Headings and table of contents: "Original / Translation", or the translation only."""
    css: str | None = Field(default=None, max_length=MAX_STYLE_PROMPT_CHARS)
    """Stylesheet for the translations (class ``obt-translation``); ``None`` uses the built-in
    one."""


class EreaderConfig(_Section):
    """E-reader optimization of EPUB exports (Kindle, Kobo; E11)."""

    enabled: bool = True
    """Optimize EPUB exports: cover, navigation, metadata and page numbers."""
    page_numbers: PageNumbers = "synthetic"
    """``synthetic``: page numbers generated from the translated text (shown by Kindle as
    "Page x of y"); ``off``: no page list."""
    chars_per_page: int = Field(default=DEFAULT_CHARS_PER_PAGE, ge=500, le=10_000)
    """Characters per generated page (1850 is the size Kindle uses)."""
    normalize_cover: bool = True
    """Re-encode covers that e-readers may not show (CMYK, progressive JPEG, EXIF, too large)."""
    upgrade_epub2: bool = True
    """Turn EPUB 2 books into EPUB 3, whose page list Kindle reads."""

    def options(self) -> EreaderOptions:
        return EreaderOptions(
            page_numbers=self.page_numbers,
            chars_per_page=self.chars_per_page,
            normalize_cover=self.normalize_cover,
            upgrade_epub2=self.upgrade_epub2,
        )


class PdfConfig(_Section):
    """Options of the ``pdf`` output (E16)."""

    page_size: PageSize = "a5"
    """``a5``, ``a4``, ``us-letter`` or ``6x9in`` (a common paperback size)."""
    toc: bool = True
    """Add a table of contents (when the book has at least two headings)."""

    def options(self) -> PdfOptions:
        """The renderer's options (with the system's fonts, for scripts Typst lacks)."""
        return PdfOptions(page_size=self.page_size, toc=self.toc)


class OutputConfig(_Section):
    format: OutputFormat = "epub"
    """Must be valid for the source (``epub`` or ``bilingual-epub`` for EPUB and PDF, ``md`` for
    Markdown, ``txt`` for TXT, ``docx`` or ``epub`` for DOCX); ``pdf`` is valid for every
    source."""
    bilingual: BilingualConfig = BilingualConfig()
    ereader: EreaderConfig = EreaderConfig()
    pdf: PdfConfig = PdfConfig()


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


EmbeddingProvider = Literal["none", "ollama", "onnx", "fake"]


class EmbeddingsConfig(_Section):
    """Where embeddings come from (E17): ``none`` (off), the user's ``ollama``, ``onnx`` (in
    process, the ``embed`` extra) or ``fake`` (tests and demos). They power the ``meaning``
    QA check, similar passages in the translate context and diverse sampling for the
    analysis."""

    provider: EmbeddingProvider = "none"
    model: str | None = Field(default=None, min_length=1, max_length=200)
    """``None``: the provider's default (``bge-m3`` for Ollama,
    ``paraphrase-multilingual-minilm-l12-v2`` in process)."""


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
    embeddings: EmbeddingsConfig = EmbeddingsConfig()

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


_CLAUDE_ENGINES = frozenset({"claude-subscription", "anthropic-api"})


def stage_engine_config(
    config: PipelineConfig, stage: Literal["analyze", "review"]
) -> PipelineConfig:
    """``config`` with the ``engine`` section of ``stage`` (E18-4): its id, model and effort,
    and the concurrency of the translation engine. ``config`` itself when the stage has no
    engine of its own.

    A model left out is the translation model for the same engine, the Claude default for a
    Claude engine, and ``default`` (the tool's own choice) for the others.
    """
    chosen = config.stages.analyze.engine if stage == "analyze" else config.stages.review.engine
    if chosen is None:
        return config
    base = config.engine
    model = chosen.model
    if model is None:
        if chosen.id == base.id:
            model = base.model
        elif chosen.id in _CLAUDE_ENGINES:
            model = base.model if base.model.startswith("claude-") else DEFAULT_CLAUDE_MODEL
        else:
            model = "default"
    engine = EngineConfig(
        id=chosen.id,
        model=model,
        effort=chosen.effort or base.effort,
        concurrency=base.concurrency,
    )
    return config.model_copy(update={"engine": engine})


# ---------------------------------------------------------------- app-wide defaults (E12)

PIPELINE_DEFAULTS_EXCLUDED: tuple[tuple[str, ...], ...] = (
    ("version",),
    ("source_language",),
    ("target_language",),
    ("engine", "id"),
    ("engine", "model"),
)
"""Keys ``pipeline_defaults`` may not hold: the languages belong to each project, and the engine
and model have settings of their own (``default_engine``, ``default_model``)."""


class PipelineDefaultsError(ValueError):
    """``pipeline_defaults`` (``settings.yaml``) is not a valid partial pipeline config."""

    def __init__(self, errors: list[tuple[str, str, str]]) -> None:
        self.errors = errors
        """``(dotted path, message, error type)`` of each problem."""
        lines = "\n".join(f"  - {path or '<root>'}: {message}" for path, message, _ in errors)
        super().__init__(f"invalid pipeline_defaults:\n{lines}")


def merge_config_data(base: Mapping[str, Any], overrides: Mapping[str, Any]) -> dict[str, Any]:
    """``base`` with ``overrides`` applied: mappings are merged key by key, recursively; any
    other value (lists included) replaces the base value."""
    merged: dict[str, Any] = dict(base)
    for key, value in overrides.items():
        current = merged.get(key)
        if isinstance(value, Mapping) and isinstance(current, Mapping):
            merged[key] = merge_config_data(
                cast("Mapping[str, Any]", current), cast("Mapping[str, Any]", value)
            )
        else:
            merged[key] = value
    return merged


def _has_path(data: Mapping[str, Any], path: tuple[str, ...]) -> bool:
    current: Any = data
    for part in path:
        if not isinstance(current, Mapping) or part not in current:
            return False
        current = cast("Mapping[str, Any]", current)[part]
    return True


def validate_pipeline_defaults(data: Mapping[str, Any]) -> dict[str, Any]:
    """Check a partial pipeline config (``pipeline_defaults`` in ``settings.yaml``).

    It is merged over the default pipeline configuration and validated against the pipeline
    schema, so unknown keys and invalid values are refused. Raises
    :class:`PipelineDefaultsError`; returns a plain copy of ``data``.
    """
    errors = [
        (".".join(path), "not allowed in pipeline_defaults", "value_error")
        for path in PIPELINE_DEFAULTS_EXCLUDED
        if _has_path(data, path)
    ]
    if errors:
        raise PipelineDefaultsError(errors)
    base = PipelineConfig(target_language="en").model_dump(mode="json")
    try:
        PipelineConfig.model_validate(merge_config_data(base, data))
    except ValidationError as exc:
        raise PipelineDefaultsError(
            [
                (
                    ".".join(str(part) for part in error["loc"]),
                    _describe(error, PipelineConfig),
                    error["type"],
                )
                for error in exc.errors()
            ]
        ) from None
    return merge_config_data({}, data)


def apply_pipeline_defaults(config: PipelineConfig, defaults: Mapping[str, Any]) -> PipelineConfig:
    """``config`` with the app-wide ``defaults`` (a partial config) applied over it.

    Raises :class:`ConfigError` when the result is not valid.
    """
    if not defaults:
        return config
    data = merge_config_data(config.model_dump(mode="json"), defaults)
    try:
        return PipelineConfig.model_validate(data)
    except ValidationError as exc:
        details = format_validation_error(exc, PipelineConfig)
        raise ConfigError(f"settings.yaml: pipeline_defaults do not fit:\n{details}") from exc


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
