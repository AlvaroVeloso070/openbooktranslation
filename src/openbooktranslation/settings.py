"""Application settings: data directory, logging level, server address and default engine.

Resolution order for every field (highest first):

1. explicit arguments (CLI flags such as ``--data-dir``)
2. environment variables (``OBT_DATA_DIR``, ``OBT_LOG_LEVEL``, ``OBT_HOST``, ``OBT_PORT``)
3. ``settings.yaml`` in the data directory (optional; never holds ``data_dir`` itself)
4. built-in defaults (``platformdirs.user_data_dir("openbooktranslation")``, ``INFO``,
   ``127.0.0.1``, port ``0`` = pick a free port)

``default_engine`` comes from ``settings.yaml`` only: the engine of new projects when
``obt translate`` gets no ``--engine`` (otherwise the preset's engine is used). So does
``max_upload_mb``, the largest book the web UI accepts (default 200 MB).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal

import platformdirs
import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

APP_NAME = "openbooktranslation"
SETTINGS_FILENAME = "settings.yaml"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_MAX_UPLOAD_MB = 200

ENV_DATA_DIR = "OBT_DATA_DIR"
ENV_LOG_LEVEL = "OBT_LOG_LEVEL"
ENV_HOST = "OBT_HOST"
ENV_PORT = "OBT_PORT"


def _upper(value: object) -> object:
    return value.upper() if isinstance(value, str) else value


LogLevel = Annotated[
    Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], BeforeValidator(_upper)
]


class SettingsError(Exception):
    """Raised when settings cannot be loaded (bad YAML, invalid values)."""


class FileSettings(BaseModel):
    """The optional ``settings.yaml`` file. Unknown keys are rejected."""

    model_config = ConfigDict(extra="forbid")

    log_level: LogLevel | None = None
    host: str | None = None
    port: int | None = Field(default=None, ge=0, le=65535)
    default_engine: str | None = None
    """Engine id for new projects (``claude-subscription``, ``anthropic-api``, ``fake``)."""
    max_upload_mb: int | None = Field(default=None, ge=1)
    """The largest book file the web UI accepts, in MB."""


class Settings(BaseModel):
    """Resolved application settings."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    data_dir: Path
    log_level: LogLevel = "INFO"
    host: str = DEFAULT_HOST
    port: int = Field(default=0, ge=0, le=65535)
    default_engine: str | None = None
    max_upload_mb: int = Field(default=DEFAULT_MAX_UPLOAD_MB, ge=1)

    @property
    def settings_file(self) -> Path:
        return self.data_dir / SETTINGS_FILENAME

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"


def default_data_dir() -> Path:
    """The per-user data directory chosen by ``platformdirs``."""
    return Path(platformdirs.user_data_dir(APP_NAME))


def resolve_data_dir(flag: Path | str | None = None, env: Mapping[str, str] | None = None) -> Path:
    """Resolve the data directory: ``flag`` > ``OBT_DATA_DIR`` > platformdirs default."""
    environ = os.environ if env is None else env
    if flag is not None and str(flag) != "":
        return Path(flag).expanduser()
    from_env = environ.get(ENV_DATA_DIR, "")
    if from_env != "":
        return Path(from_env).expanduser()
    return default_data_dir()


def load_settings_file(path: Path) -> FileSettings:
    """Load and validate ``settings.yaml``. A missing file yields empty settings."""
    if not path.is_file():
        return FileSettings()
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SettingsError(f"Invalid settings file {path}: not valid YAML ({exc})") from exc
    if raw is None:
        return FileSettings()
    if not isinstance(raw, dict):
        raise SettingsError(f"Invalid settings file {path}: expected a mapping at the top level")
    try:
        return FileSettings.model_validate(raw)
    except ValidationError as exc:
        raise SettingsError(f"Invalid settings file {path}:\n{_format_errors(exc)}") from exc


def load_settings(
    data_dir: Path | str | None = None,
    *,
    log_level: str | None = None,
    host: str | None = None,
    port: int | None = None,
    env: Mapping[str, str] | None = None,
) -> Settings:
    """Build :class:`Settings` from arguments, environment, ``settings.yaml`` and defaults."""
    environ = os.environ if env is None else env
    resolved_dir = resolve_data_dir(data_dir, environ)
    file_settings = load_settings_file(resolved_dir / SETTINGS_FILENAME)

    values: dict[str, Any] = {
        "data_dir": resolved_dir,
        "default_engine": file_settings.default_engine,
    }
    if file_settings.max_upload_mb is not None:
        values["max_upload_mb"] = file_settings.max_upload_mb
    candidates: dict[str, tuple[Any, str | None, Any]] = {
        "log_level": (log_level, environ.get(ENV_LOG_LEVEL), file_settings.log_level),
        "host": (host, environ.get(ENV_HOST), file_settings.host),
        "port": (port, environ.get(ENV_PORT), file_settings.port),
    }
    for name, (explicit, from_env, from_file) in candidates.items():
        if explicit is not None:
            values[name] = explicit
        elif from_env:
            values[name] = from_env
        elif from_file is not None:
            values[name] = from_file

    try:
        return Settings.model_validate(values)
    except ValidationError as exc:
        raise SettingsError(f"Invalid settings:\n{_format_errors(exc)}") from exc


def _format_errors(exc: ValidationError) -> str:
    lines: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "<root>"
        lines.append(f"  - {location}: {error['msg']}")
    return "\n".join(lines)
