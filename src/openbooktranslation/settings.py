"""Application settings: data directory, logging, server address and the defaults of new projects.

Resolution order for every field (highest first):

1. explicit arguments (CLI flags such as ``--data-dir``)
2. environment variables (``OBT_DATA_DIR``, ``OBT_LOG_LEVEL``, ``OBT_HOST``, ``OBT_PORT``)
3. ``settings.yaml`` in the data directory (optional; never holds ``data_dir`` itself)
4. built-in defaults (``platformdirs.user_data_dir("openbooktranslation")``, ``INFO``,
   ``127.0.0.1``, port ``0`` = pick a free port)

:attr:`Settings.sources` records where each value came from (``flag``, ``env``, ``file``,
``default``).

These come from ``settings.yaml`` only (the settings window of the web UI edits them through
``PUT /api/settings``):

- ``default_engine`` and ``default_model``: the engine and model of new projects;
- ``default_target_language`` and ``default_preset``: used when an import names none;
- ``pipeline_defaults``: a partial pipeline config (``quality.*``-like sections such as
  ``stages.review``, ``output.ereader``, ``stages.translate.concurrency``, ``engine.effort``)
  applied over the preset of every new project. Existing projects keep their ``pipeline.yaml``;
- ``max_upload_mb``: the largest book the web UI accepts (default 200 MB);
- ``engines``: per-engine settings, today only ``engines.<id>.cli_path``, where the vendor tool of
  a command-line engine (``claude``, ``codex``, ``gemini``) is when it is not found on ``PATH``
  or in a standard install folder (``engines/locate.py``, ADR 0012). An absolute path to the
  executable or to its folder.
- ``updates``: the opt-in update check (ADR 0011). ``updates.auto`` is ``true``, ``false`` or
  ``null`` (not asked yet, the default); only ``true`` allows automatic checks.
  ``updates.last_check`` is the time of the last check, written by the app.
- ``onboarding_completed``: whether the first-run assistant of the web UI was finished or
  dismissed (E15-6). Without a value in the file it counts as ``true`` for an install that is
  already in use, so upgrading users are not interrupted: one with at least one project
  (``<data_dir>/projects/<slug>/project.sqlite``) or with ``default_engine`` set in the file
  (:func:`already_in_use`). Otherwise it is ``false`` and the assistant opens on the next start.
- ``window``: where ``obt launch`` opens the app (ADR 0018): ``app`` (the default) in a window of
  its own when a Chromium-based browser is installed, ``browser`` in a tab of the default
  browser. ``obt serve`` always uses the default browser.

``settings.yaml`` never holds a credential: :func:`save_settings_file` refuses any key or value
that looks like one (the Anthropic API key lives in the OS keychain, ADR 0010).
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, cast

import platformdirs
import yaml
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
)

from openbooktranslation.appwindow import DEFAULT_WINDOW_MODE, WindowMode
from openbooktranslation.engines.registry import UnknownEngineError, get_engine_info
from openbooktranslation.pipeline.config import (
    PipelineDefaultsError,
    atomic_write_text,
    available_presets,
    dump_yaml,
    is_language_tag,
    validate_pipeline_defaults,
)
from openbooktranslation.storage.paths import DB_FILENAME, projects_dir

APP_NAME = "openbooktranslation"
SETTINGS_FILENAME = "settings.yaml"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_MAX_UPLOAD_MB = 200
SETTINGS_HEADER = (
    "# OpenBookTranslation settings (docs/architecture.md §9). Edited by the web UI too;\n"
    "# never put a credential here (the API key goes to the OS keychain).\n"
)

ENV_DATA_DIR = "OBT_DATA_DIR"
ENV_LOG_LEVEL = "OBT_LOG_LEVEL"
ENV_HOST = "OBT_HOST"
ENV_PORT = "OBT_PORT"

SettingSource = Literal["flag", "env", "file", "default"]

EDITABLE_FIELDS = (
    "default_engine",
    "default_model",
    "default_target_language",
    "default_preset",
    "max_upload_mb",
    "log_level",
    "pipeline_defaults",
    "engines",
    "updates",
    "onboarding_completed",
    "window",
)
"""Settings the web UI may change (``PUT /api/settings``); none of them needs a restart."""
RESTART_FIELDS: frozenset[str] = frozenset()
"""Editable settings that only take effect after a restart (none today)."""
_FILE_FIELDS = ("host", "port", *EDITABLE_FIELDS)


def _upper(value: object) -> object:
    return value.upper() if isinstance(value, str) else value


LogLevel = Annotated[
    Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], BeforeValidator(_upper)
]


class SettingsError(Exception):
    """Raised when settings cannot be loaded or saved (bad YAML, invalid values)."""


# ---------------------------------------------------------------- credentials never go here

_CREDENTIAL_NAME = re.compile(
    r"(?:^|[_\-.])(?:api[_-]?key|apikey|key|token|secret|password|passwd|credentials?)"
    r"(?:$|[_\-.])",
    re.IGNORECASE,
)
_CREDENTIAL_VALUE = re.compile(
    r"\bsk-[A-Za-z0-9_\-]{16,}"  # Anthropic / OpenAI style keys (sk-ant-..., sk-proj-...)
    r"|\bAIza[0-9A-Za-z_\-]{20,}"  # Google API keys
    r"|\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S{8,}",
    re.IGNORECASE,
)


def credential_paths(data: Any, path: str = "") -> list[str]:
    """Dotted paths of the keys and string values in ``data`` that look like credentials.

    Key names count when ``key``, ``token``, ``secret`` or ``password`` is a whole word of
    them (``api_key``, ``auth-token``; not ``chunk_tokens``). String values count when they
    look like an API key (``sk-...``, ``AIza...``) or an assignment (``token=...``).
    """
    found: list[str] = []
    if isinstance(data, Mapping):
        for key, value in cast("Mapping[object, Any]", data).items():
            name = str(key)
            child = f"{path}.{name}" if path else name
            if _CREDENTIAL_NAME.search(name):
                found.append(child)
            else:
                found.extend(credential_paths(value, child))
    elif isinstance(data, list | tuple):
        for index, item in enumerate(cast("list[Any]", data)):
            found.extend(credential_paths(item, f"{path}.{index}" if path else str(index)))
    elif isinstance(data, str) and _CREDENTIAL_VALUE.search(data):
        found.append(path or "<root>")
    return found


# ---------------------------------------------------------------- models


def _check_engine(value: str | None) -> str | None:
    if value is None:
        return value
    try:
        get_engine_info(value)
    except UnknownEngineError as exc:
        raise ValueError(str(exc)) from None
    return value


def _check_language(value: str | None) -> str | None:
    if value is not None and not is_language_tag(value):
        raise ValueError(f"not a language tag: {value!r}")
    return value


def _check_preset(value: str | None) -> str | None:
    if value is not None and value not in available_presets():
        raise ValueError(f"unknown preset {value!r}; available: {', '.join(available_presets())}")
    return value


def _check_pipeline_defaults(value: dict[str, Any]) -> dict[str, Any]:
    try:
        return validate_pipeline_defaults(value)
    except PipelineDefaultsError as exc:
        raise ValueError(str(exc)) from None


def _check_cli_path(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if "\0" in value:
        raise ValueError("not a valid path")
    expanded = os.path.expanduser(value)
    if not os.path.isabs(expanded):
        raise ValueError(f"must be an absolute path (got {value!r})")
    return expanded


class EngineSettings(BaseModel):
    """Settings of one engine (``engines.<id>`` in ``settings.yaml``)."""

    model_config = ConfigDict(extra="forbid")

    cli_path: str | None = Field(default=None, max_length=4096)
    """Where the engine's vendor tool is: an absolute path to the executable or its folder.
    ``None``: look on ``PATH`` and in the standard install folders."""

    _cli_path = field_validator("cli_path")(_check_cli_path)


def _check_engines(value: dict[str, EngineSettings]) -> dict[str, EngineSettings]:
    for engine_id in value:
        try:
            info = get_engine_info(engine_id)
        except UnknownEngineError as exc:
            raise ValueError(str(exc)) from None
        if info.cli_name is None:
            raise ValueError(f"{engine_id!r} runs no command-line tool, so it has no settings here")
    return {engine_id: entry for engine_id, entry in value.items() if entry.cli_path is not None}


class UpdateSettings(BaseModel):
    """The opt-in update check (``updates`` in ``settings.yaml``, ADR 0011)."""

    model_config = ConfigDict(extra="forbid")

    auto: bool | None = None
    """``True``: check (and, for installer-based installs, apply) updates by themselves.
    ``False``: never check unless asked. ``None``: not asked yet; behaves like ``False``."""
    last_check: datetime | None = None
    """When PyPI was last asked for the newest version (written by the app)."""

    @property
    def is_empty(self) -> bool:
        return self.auto is None and self.last_check is None


class FileSettings(BaseModel):
    """The optional ``settings.yaml`` file. Unknown keys are rejected."""

    model_config = ConfigDict(extra="forbid")

    log_level: LogLevel | None = None
    host: str | None = None
    port: int | None = Field(default=None, ge=0, le=65535)
    default_engine: str | None = None
    """Engine id of new projects (``claude-subscription``, ``anthropic-api``, ``fake``, ...)."""
    default_model: str | None = Field(default=None, min_length=1, max_length=200)
    """Model of new projects (free text, like ``engine.model``)."""
    default_target_language: str | None = None
    """Target language (BCP 47) used when an import names none."""
    default_preset: str | None = None
    """Preset (``fast``, ``quality``) used when an import names none."""
    max_upload_mb: int | None = Field(default=None, ge=1)
    """The largest book file the web UI accepts, in MB."""
    pipeline_defaults: dict[str, Any] = Field(default_factory=dict[str, Any])
    """A partial pipeline config applied over the preset of every new project."""
    engines: dict[str, EngineSettings] = Field(default_factory=dict[str, EngineSettings])
    """Per-engine settings, by engine id (only command-line engines have any)."""
    updates: UpdateSettings = Field(default_factory=UpdateSettings)
    """The opt-in update check (ADR 0011)."""
    onboarding_completed: bool | None = None
    """Whether the first-run assistant was finished or dismissed (``None``: not written; see
    :func:`already_in_use`)."""
    window: WindowMode | None = None
    """Where ``obt launch`` opens the app (ADR 0018)."""

    _engine = field_validator("default_engine")(_check_engine)
    _engines = field_validator("engines")(_check_engines)
    _language = field_validator("default_target_language")(_check_language)
    _preset = field_validator("default_preset")(_check_preset)
    _defaults = field_validator("pipeline_defaults")(_check_pipeline_defaults)


class Settings(BaseModel):
    """Resolved application settings."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    data_dir: Path
    log_level: LogLevel = "INFO"
    host: str = DEFAULT_HOST
    port: int = Field(default=0, ge=0, le=65535)
    default_engine: str | None = None
    default_model: str | None = None
    default_target_language: str | None = None
    default_preset: str | None = None
    max_upload_mb: int = Field(default=DEFAULT_MAX_UPLOAD_MB, ge=1)
    pipeline_defaults: dict[str, Any] = Field(default_factory=dict[str, Any])
    engines: dict[str, EngineSettings] = Field(default_factory=dict[str, EngineSettings])
    updates: UpdateSettings = Field(default_factory=UpdateSettings)
    onboarding_completed: bool = False
    """Whether the web UI's first-run assistant is done (finished, dismissed, or not needed
    because the install was already in use)."""
    window: WindowMode = DEFAULT_WINDOW_MODE
    """Where ``obt launch`` opens the app: its own window, or a browser tab (ADR 0018)."""
    sources: dict[str, SettingSource] = Field(default_factory=dict[str, SettingSource])
    """Where each value came from; fields missing here have their built-in default."""

    @property
    def settings_file(self) -> Path:
        return self.data_dir / SETTINGS_FILENAME

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def run_dir(self) -> Path:
        """Files of the running app (``instance.json``), removed when it stops."""
        return self.data_dir / "run"

    def source(self, name: str) -> SettingSource:
        return self.sources.get(name, "default")

    def cli_path(self, engine_id: str) -> str | None:
        """The ``cli_path`` set for ``engine_id`` (``None``: the tool is looked for)."""
        entry = self.engines.get(engine_id)
        return None if entry is None else entry.cli_path

    def project_defaults(self) -> dict[str, Any]:
        """What new projects get over their preset: ``pipeline_defaults`` plus the default
        engine and model."""
        defaults = dict(self.pipeline_defaults)
        engine: dict[str, Any] = dict(defaults.get("engine") or {})
        if self.default_engine is not None:
            engine["id"] = self.default_engine
        if self.default_model is not None:
            engine["model"] = self.default_model
        if engine:
            defaults["engine"] = engine
        return defaults


def default_data_dir() -> Path:
    """The per-user data directory chosen by ``platformdirs``."""
    return Path(platformdirs.user_data_dir(APP_NAME))


def resolve_data_dir(flag: Path | str | None = None, env: Mapping[str, str] | None = None) -> Path:
    """Resolve the data directory: ``flag`` > ``OBT_DATA_DIR`` > platformdirs default."""
    return _resolve_data_dir(flag, os.environ if env is None else env)[0]


def _resolve_data_dir(
    flag: Path | str | None, environ: Mapping[str, str]
) -> tuple[Path, SettingSource]:
    if flag is not None and str(flag) != "":
        return Path(flag).expanduser(), "flag"
    from_env = environ.get(ENV_DATA_DIR, "")
    if from_env != "":
        return Path(from_env).expanduser(), "env"
    return default_data_dir(), "default"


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


def save_settings_file(path: Path, settings: FileSettings) -> None:
    """Write ``settings.yaml`` atomically (temporary file + rename), with only the values that
    are set. Raises :class:`SettingsError` if anything in it looks like a credential."""
    data = settings.model_dump(mode="json", exclude_none=True)
    for name in ("pipeline_defaults", "engines", "updates"):
        if not data.get(name):
            data.pop(name, None)
    offending = credential_paths(data)
    if offending:
        raise SettingsError(
            "refusing to write what looks like a credential to settings.yaml: "
            + ", ".join(offending)
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, SETTINGS_HEADER + (dump_yaml(data) if data else ""))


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
    resolved_dir, dir_source = _resolve_data_dir(data_dir, environ)
    file_settings = load_settings_file(resolved_dir / SETTINGS_FILENAME)

    values: dict[str, Any] = {"data_dir": resolved_dir}
    sources: dict[str, SettingSource] = {"data_dir": dir_source}
    candidates: dict[str, tuple[Any, str | None]] = {
        "log_level": (log_level, environ.get(ENV_LOG_LEVEL)),
        "host": (host, environ.get(ENV_HOST)),
        "port": (port, environ.get(ENV_PORT)),
    }
    for name, (explicit, from_env) in candidates.items():
        if explicit is not None:
            values[name], sources[name] = explicit, "flag"
        elif from_env:
            values[name], sources[name] = from_env, "env"
    values["sources"] = sources
    try:
        return apply_file_settings(Settings.model_validate(values), file_settings)
    except ValidationError as exc:
        raise SettingsError(f"Invalid settings:\n{_format_errors(exc)}") from exc


def already_in_use(data_dir: Path, file_settings: FileSettings) -> bool:
    """Whether an install whose ``settings.yaml`` has no ``onboarding_completed`` was in use
    before the first-run assistant existed: ``settings.yaml`` names a ``default_engine``, or the
    data directory holds at least one project (a ``projects/<slug>/`` folder with its
    ``project.sqlite``; the hidden staging and trash folders do not count)."""
    if file_settings.default_engine is not None:
        return True
    root = projects_dir(data_dir)
    try:
        folders = list(root.iterdir())
    except OSError:  # no projects folder yet (or unreadable: the projects list will say so)
        return False
    return any(
        folder.is_dir() and not folder.name.startswith(".") and (folder / DB_FILENAME).is_file()
        for folder in folders
    )


def apply_file_settings(settings: Settings, file_settings: FileSettings) -> Settings:
    """``settings`` with the values of ``settings.yaml`` re-applied (after an edit). Values
    that came from a flag or the environment win, as at startup."""
    values = settings.model_dump()
    sources: dict[str, SettingSource] = dict(settings.sources)
    for name in _FILE_FIELDS:
        if sources.get(name) in ("flag", "env"):
            continue
        value = getattr(file_settings, name)
        if value is None or value == {} or (isinstance(value, UpdateSettings) and value.is_empty):
            values.pop(name)
            sources.pop(name, None)
        else:
            values[name] = value
            sources[name] = "file"
    if file_settings.onboarding_completed is None:
        values["onboarding_completed"] = already_in_use(settings.data_dir, file_settings)
    values["sources"] = sources
    return Settings.model_validate(values)


def record_update_check(path: Path, when: datetime) -> FileSettings:
    """Write ``updates.last_check`` into ``settings.yaml`` (the rest of the file is kept) and
    return the new file settings."""
    current = load_settings_file(path)
    updates = current.updates.model_copy(update={"last_check": when})
    new_file = current.model_copy(update={"updates": updates})
    save_settings_file(path, new_file)
    return new_file


def _format_errors(exc: ValidationError) -> str:
    lines: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "<root>"
        lines.append(f"  - {location}: {error['msg']}")
    return "\n".join(lines)
