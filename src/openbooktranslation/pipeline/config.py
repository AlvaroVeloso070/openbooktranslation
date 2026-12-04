"""Pipeline configuration (``pipeline.yaml``) and presets (architecture §4).

E02 ships the *minimal* model needed to import a project: the format version and the source and
target languages are validated; every other section (``engine``, ``stages``, ``output``,
``segmentation``) is kept as-is so it round-trips untouched. E04 extends :class:`PipelineConfig`
in place with typed sections and rejects unknown keys.
"""

from __future__ import annotations

import os
import re
import tempfile
from importlib import resources
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

AUTO_LANGUAGE = "auto"

# A pragmatic BCP 47 shape check: a 2-3 letter primary subtag, then alphanumeric subtags.
_LANGUAGE_TAG_RE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*")


class ConfigError(Exception):
    """A configuration file (``pipeline.yaml``, ``glossary.yaml``) is missing or invalid."""


class UnknownPresetError(ValueError):
    """No preset with this name exists."""


def is_language_tag(value: str) -> bool:
    """Whether ``value`` looks like a BCP 47 language tag (``en``, ``pt-BR``, ``zh-Hant``)."""
    return _LANGUAGE_TAG_RE.fullmatch(value) is not None and value.lower() != AUTO_LANGUAGE


class PipelineConfig(BaseModel):
    """The contents of a project's ``pipeline.yaml``."""

    # E04: replace with typed sections and extra="forbid".
    model_config = ConfigDict(extra="allow")

    version: Literal[1] = 1
    source_language: str = AUTO_LANGUAGE
    """``auto`` (detect) or a BCP 47 tag."""
    target_language: str
    """BCP 47 tag, e.g. ``pt-BR``."""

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


def format_validation_error(exc: ValidationError) -> str:
    lines: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "<root>"
        lines.append(f"  - {location}: {error['msg']}")
    return "\n".join(lines)


def _validate(data: dict[str, Any], origin: str) -> PipelineConfig:
    try:
        return PipelineConfig.model_validate(data)
    except ValidationError as exc:
        details = format_validation_error(exc)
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
        raise ValueError(format_validation_error(exc)) from exc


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


def save_config(path: Path, config: PipelineConfig) -> None:
    """Write ``config`` to ``path`` (a clean file; comments are not kept)."""
    atomic_write_text(path, dump_yaml(config.model_dump(mode="json")))
