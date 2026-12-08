"""App settings (E12): read them, and change the editable ones from the settings window."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter
from pydantic import ValidationError

from openbooktranslation.pipeline.config import PipelineDefaultsError, validate_pipeline_defaults
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, FieldError, field_errors
from openbooktranslation.server.schemas import (
    EngineSettingsOut,
    NumberSetting,
    SettingsIn,
    SettingsOut,
    TextSetting,
    UpdateSettingsOut,
)
from openbooktranslation.server.state import StateDep
from openbooktranslation.settings import (
    EDITABLE_FIELDS,
    RESTART_FIELDS,
    FileSettings,
    Settings,
    SettingsError,
    apply_file_settings,
    credential_paths,
    load_settings_file,
    save_settings_file,
)

router = APIRouter(tags=["settings"], responses=ERROR_RESPONSES)

logger = logging.getLogger(__name__)


def settings_out(settings: Settings, *, restart_required: bool = False) -> SettingsOut:
    return SettingsOut(
        default_engine=settings.default_engine,
        default_model=settings.default_model,
        default_target_language=settings.default_target_language,
        default_preset=settings.default_preset,
        max_upload_mb=settings.max_upload_mb,
        log_level=settings.log_level,
        pipeline_defaults=settings.pipeline_defaults,
        engines={
            engine_id: EngineSettingsOut(cli_path=entry.cli_path)
            for engine_id, entry in settings.engines.items()
        },
        updates=UpdateSettingsOut(
            auto=settings.updates.auto, last_check=settings.updates.last_check
        ),
        onboarding_completed=settings.onboarding_completed,
        window=settings.window,
        overridden=[name for name in EDITABLE_FIELDS if settings.source(name) in ("flag", "env")],
        data_dir=TextSetting(value=str(settings.data_dir), source=settings.source("data_dir")),
        host=TextSetting(value=settings.host, source=settings.source("host")),
        port=NumberSetting(value=settings.port, source=settings.source("port")),
        restart_required=restart_required,
    )


@router.get("/settings")
async def get_settings(state: StateDep) -> SettingsOut:
    """The resolved settings, with where the read-only ones came from."""
    return settings_out(state.settings)


def _invalid(fields: list[FieldError]) -> ApiError:
    shown = "; ".join(f"{f.path}: {f.message}" for f in fields[:3])
    return ApiError(422, "validation_error", f"invalid settings: {shown}", fields=fields)


def _new_file_settings(current: FileSettings, body: SettingsIn) -> FileSettings:
    offending = credential_paths(body.model_dump(exclude_none=True))
    if offending:
        raise _invalid(
            [
                FieldError(path=path, message="credentials are never stored here", type="value")
                for path in offending
            ]
        )
    if body.pipeline_defaults:
        try:
            validate_pipeline_defaults(body.pipeline_defaults)
        except PipelineDefaultsError as exc:
            raise _invalid(
                [
                    FieldError(path=f"pipeline_defaults.{path}", message=message, type=kind)
                    for path, message, kind in exc.errors
                ]
            ) from None
    data = current.model_dump()
    for name in body.model_fields_set & set(EDITABLE_FIELDS):
        value = getattr(body, name)
        if name == "engines":
            data[name] = _merged_engines(data[name], body)
        elif name == "updates":  # only `auto` is editable; `last_check` is the app's
            data[name] = {**data[name], "auto": None if body.updates is None else body.updates.auto}
        else:
            data[name] = {} if name == "pipeline_defaults" and value is None else value
    try:
        return FileSettings.model_validate(data)
    except ValidationError as exc:
        raise _invalid(field_errors(exc.errors())) from None


def _merged_engines(current: dict[str, Any], body: SettingsIn) -> dict[str, Any]:
    """``engines`` merged by engine id: those left out keep their settings."""
    if body.engines is None:
        return {}
    merged = dict(current)
    for engine_id, entry in body.engines.items():
        if entry is None or entry.cli_path is None or not entry.cli_path.strip():
            merged.pop(engine_id, None)
        else:
            merged[engine_id] = entry.model_dump()
    return merged


@router.put("/settings")
async def put_settings(body: SettingsIn, state: StateDep) -> SettingsOut:
    """Change the editable settings and write ``settings.yaml`` atomically.

    Keys left out keep their value; ``null`` resets one; unknown keys are dropped. Invalid
    values are a 422 with field paths. ``pipeline_defaults`` applies to projects created from
    now on.
    """
    path = state.settings.settings_file
    try:
        current = await asyncio.to_thread(load_settings_file, path)
    except SettingsError as exc:
        raise ApiError(400, "invalid_config", str(exc)) from None
    new_file = _new_file_settings(current, body)
    try:
        await asyncio.to_thread(save_settings_file, path, new_file)
    except SettingsError as exc:
        raise ApiError(422, "validation_error", str(exc)) from None
    before = state.settings
    state.settings = apply_file_settings(before, new_file)
    if state.settings.log_level != before.log_level:
        logging.getLogger().setLevel(state.settings.log_level)
    for engine_id in set(before.engines) | set(state.settings.engines):
        if before.cli_path(engine_id) != state.settings.cli_path(engine_id):
            state.health.invalidate(engine_id)  # the tool is looked for again
    changed = {
        name for name in EDITABLE_FIELDS if getattr(before, name) != getattr(state.settings, name)
    }
    logger.info("settings changed: %s", ", ".join(sorted(changed)) or "nothing")
    return settings_out(state.settings, restart_required=bool(changed & RESTART_FIELDS))
