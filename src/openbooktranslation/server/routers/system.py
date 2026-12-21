"""Health, quit, restart, updates, add-ons, engines, presets and the pipeline JSON schema."""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query

from openbooktranslation import __version__, addons, desktop, updates
from openbooktranslation.engines.models import ModelList, engine_models
from openbooktranslation.pipeline.config import available_presets, load_preset, pipeline_json_schema
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError
from openbooktranslation.server.schemas import (
    AddonOut,
    AddonsOut,
    EngineHealthOut,
    EngineOut,
    HealthOut,
    PresetOut,
    QuitOut,
    RestartOut,
    UpdateApplyOut,
    UpdateOut,
    UpdateOutcomeOut,
)
from openbooktranslation.server.security import AppOriginDep
from openbooktranslation.server.state import AppState, StateDep
from openbooktranslation.settings import SettingsError, apply_file_settings, record_update_check

router = APIRouter(tags=["system"], responses=ERROR_RESPONSES)

logger = logging.getLogger(__name__)

_PRESET_LANGUAGES = {"source_language", "target_language"}
QUIT_DELAY_SECONDS = 0.2
"""Lets the response leave before the server starts shutting down."""


@router.get("/health")
async def health(state: StateDep) -> HealthOut:
    """Liveness and app version."""
    return HealthOut(
        version=__version__,
        engine_override=state.options.engine_override,
        app_window=state.options.app_window,
    )


def _schedule_quit(state: AppState) -> None:
    quit_server = state.quit
    if quit_server is None:
        raise ApiError(
            409, "quit_unavailable", "this server was not started by obt, so it cannot stop itself"
        )
    asyncio.get_running_loop().call_later(QUIT_DELAY_SECONDS, quit_server)


@router.post("/system/quit", status_code=202)
async def quit_app(state: StateDep) -> QuitOut:
    """Stop the server gracefully (the UI's Quit). Running jobs stop like on Ctrl-C and are
    resumed on the next start."""
    _schedule_quit(state)
    logger.info("quit requested from the UI")
    return QuitOut()


async def _record_check(state: AppState, when: datetime) -> None:
    try:
        new_file = await asyncio.to_thread(record_update_check, state.settings.settings_file, when)
    except (SettingsError, OSError) as exc:
        logger.warning("could not record the update check time: %s", exc)
        return
    state.settings = apply_file_settings(state.settings, new_file)


@router.get("/system/update")
async def update_status(state: StateDep, check: bool = False) -> UpdateOut:
    """The update status (ADR 0011). PyPI is asked only when ``check`` is true (a click on
    "Check now") or, with ``updates.auto`` true, when the last check is 24 hours old."""
    data_dir = state.settings.data_dir
    method = updates.detect_install_method(data_dir)
    prefs = state.settings.updates
    now = datetime.now(UTC)
    automatic = prefs.auto is True and updates.check_due(prefs.last_check, now)
    error: str | None = None
    checked = check or automatic
    if checked:
        await _record_check(state, now)
        try:
            async with updates.make_client(updates.CHECK_TIMEOUT_SECONDS) as client:
                state.latest_version = await updates.fetch_latest(client, __version__)
        except updates.UpdateCheckError as exc:
            logger.debug("update check failed: %s", exc)
            if check:  # an automatic check fails silently
                error = str(exc)
    outcome = state.options.after_update
    latest = state.latest_version
    return UpdateOut(
        current=__version__,
        latest=latest,
        method=method,
        auto=state.settings.updates.auto,
        last_check=state.settings.updates.last_check,
        checked=checked,
        error=error,
        can_apply=latest is not None
        and updates.can_apply(method, updates.read_install_info(data_dir)),
        command=updates.update_command(method),
        after_update=None
        if outcome is None
        else UpdateOutcomeOut(
            ok=outcome.ok,
            old_version=outcome.old_version,
            new_version=outcome.new_version,
            error=outcome.error,
            at=outcome.at,
            action=outcome.action,
            addon=outcome.addon,
        ),
    )


@router.post("/system/update/apply", status_code=202)
async def apply_update(state: StateDep) -> UpdateApplyOut:
    """Update and restart: start the update helper, then stop the server. Only for installs
    made by the installer script (400 ``update_not_supported`` otherwise); 409 ``job_running``
    while a job runs."""
    data_dir = state.settings.data_dir
    method = updates.detect_install_method(data_dir)
    info = updates.read_install_info(data_dir)
    if info is None or not updates.can_apply(method, info):
        raise ApiError(
            400,
            "update_not_supported",
            "this installation cannot update itself; run: " + updates.update_command(method),
        )
    if state.manager.any_running():
        raise ApiError(
            409, "job_running", "a book is being translated: pause it or let it finish first"
        )
    if state.quit is None:
        raise ApiError(
            409, "quit_unavailable", "this server was not started by obt, so it cannot restart"
        )
    try:
        launcher = desktop.find_launcher()
    except desktop.LauncherNotFound as exc:
        raise ApiError(400, "update_not_supported", str(exc)) from None
    updates.apply_update(
        uv_path=info.uv_path,
        data_dir=data_dir,
        relaunch=launcher.command(),
        current=__version__,
        wait_pid=os.getpid(),
    )
    _schedule_quit(state)
    return UpdateApplyOut()


# ---------------------------------------------------------------- add-ons and restart (ADR 0019)


def _can_restart(state: AppState) -> bool:
    if state.quit is None:
        return False
    try:
        desktop.find_launcher()
    except desktop.LauncherNotFound:
        return False
    return True


def _refuse_while_busy(state: AppState, what: str) -> None:
    """A restart stops whatever runs: refuse while a book translates or a download or an
    engine install runs (409 ``job_running`` / ``busy``)."""
    if state.manager.any_running():
        raise ApiError(
            409, "job_running", f"a book is being translated: pause it or let it finish {what}"
        )
    downloads = [state.pulls, state.embedding_downloads]
    if state.installs.current is not None or any(
        manager is not None and manager.current is not None for manager in downloads
    ):
        raise ApiError(409, "busy", f"a download or an install is running: wait for it {what}")


def _relaunch(state: AppState, code: str) -> list[str]:
    if state.quit is None:
        raise ApiError(
            409, "quit_unavailable", "this server was not started by obt, so it cannot restart"
        )
    try:
        return desktop.find_launcher().command()
    except desktop.LauncherNotFound as exc:
        raise ApiError(400, code, str(exc)) from None


@router.get("/system/addons")
async def list_addons(state: StateDep) -> AddonsOut:
    """The optional add-ons, whether each is installed, and whether this install can add them
    and restart itself (no command is ever shown to the user, ADR 0019)."""
    data_dir = state.settings.data_dir

    def look() -> AddonsOut:
        method = updates.detect_install_method(data_dir)
        info = updates.read_install_info(data_dir)
        restart = _can_restart(state)
        return AddonsOut(
            can_install=restart and addons.can_install(method, info, addons.read_receipt()),
            can_restart=restart,
            addons=[
                AddonOut(name=addon.name, installed=addon.installed(), size=addon.size)
                for addon in addons.ADDONS.values()
            ],
        )

    return await asyncio.to_thread(look)


@router.post("/system/addons/{name}/install", status_code=202, dependencies=[AppOriginDep])
async def install_addon(name: str, state: StateDep) -> UpdateApplyOut:
    """Install an add-on and restart: start the helper, then stop the server; the app opens
    again and tells how it went (``after_update`` with ``action: addon``). 404
    ``unknown_addon``; 409 ``addon_installed``; 400 ``install_not_supported`` when the app was
    not installed by the installer script; 409 ``job_running`` or ``busy``."""
    addon = addons.ADDONS.get(name)
    if addon is None:
        raise ApiError(404, "unknown_addon", f"there is no add-on named {name!r}")
    if await asyncio.to_thread(addon.installed):
        raise ApiError(409, "addon_installed", f"the {name} add-on is already installed")
    data_dir = state.settings.data_dir
    method = updates.detect_install_method(data_dir)
    info = updates.read_install_info(data_dir)
    receipt = addons.read_receipt()
    if info is None or receipt is None or not addons.can_install(method, info, receipt):
        raise ApiError(
            400,
            "install_not_supported",
            "this copy of the app was not installed by the installer, so it cannot add "
            "the add-on itself",
        )
    _refuse_while_busy(state, "before installing an add-on")
    relaunch = _relaunch(state, "install_not_supported")
    addons.start_addon_install(
        name,
        uv_path=info.uv_path,
        receipt=receipt,
        data_dir=data_dir,
        relaunch=relaunch,
        current=__version__,
        wait_pid=os.getpid(),
    )
    _schedule_quit(state)
    return UpdateApplyOut()


@router.post("/system/restart", status_code=202, dependencies=[AppOriginDep])
async def restart_app(state: StateDep) -> RestartOut:
    """Restart the app (a changed address or port needs a new server): start the helper that
    opens the app again, then stop the server. 409 ``job_running``, ``busy`` or
    ``quit_unavailable``; 400 ``restart_not_supported`` without the ``obt`` launcher."""
    _refuse_while_busy(state, "before restarting")
    relaunch = _relaunch(state, "restart_not_supported")
    addons.start_restart(data_dir=state.settings.data_dir, relaunch=relaunch, wait_pid=os.getpid())
    _schedule_quit(state)
    logger.info("restart requested from the UI")
    return RestartOut()


@router.get("/engines")
async def list_engines(state: StateDep) -> list[EngineOut]:
    """Every engine with its capabilities, setup hint and whether it looks set up
    (``configured``). No health check: nothing is sent to any vendor."""
    infos = state.registry.list()
    configured = await asyncio.to_thread(
        lambda: [state.health.configured(info.id) for info in infos]
    )
    return [
        EngineOut(
            id=info.id,
            display_name=info.display_name,
            subscription_based=info.subscription_based,
            setup_hint=info.setup_hint,
            capabilities=info.capabilities,
            cli_name=info.cli_name,
            configured=is_configured,
        )
        for info, is_configured in zip(infos, configured, strict=True)
    ]


@router.get("/engines/{engine_id}/health")
async def engine_health(
    engine_id: str,
    state: StateDep,
    fresh: Annotated[
        bool,
        Query(description="Check again even when a result is cached (sign-in polling)."),
    ] = False,
) -> EngineHealthOut:
    """Check whether an engine is ready. Runs only when called; cached for 30 s.

    For ``claude-subscription`` the check sends one tiny request with the user's plan.
    ``fresh=true`` skips the cache: the web UI asks so every 5 s while it waits for the user
    to sign in (E15-4), so the answer comes as soon as the sign-in is done.
    """
    result = await state.health.check(engine_id, fresh=fresh)
    return EngineHealthOut(
        engine=result.engine,
        status=result.health.status,
        message=result.health.message,
        hint=result.hint,
        can_start=result.health.can_start,
        checked_at=result.checked_at,
        cached=result.cached,
    )


@router.get("/engines/{engine_id}/models")
async def list_engine_models(engine_id: str, state: StateDep) -> ModelList:
    """The models an engine offers (suggestions: ``engine.model`` stays free text).

    Static lists for the Claude, Codex and Gemini engines; the installed models for Ollama
    (an empty list plus ``unavailable_reason`` when Ollama cannot be reached).
    """
    return await engine_models(state.registry.get(engine_id))


@router.get("/presets")
async def presets() -> list[PresetOut]:
    """The built-in pipeline presets (without languages, which stay the project's)."""
    result: list[PresetOut] = []
    for name in available_presets():
        config = load_preset(name, target_language="en")
        data = config.model_dump(mode="json", exclude=_PRESET_LANGUAGES)
        result.append(PresetOut(name=name, config=data))
    return result


@router.get("/schema/pipeline")
async def pipeline_schema() -> dict[str, Any]:
    """The JSON schema of ``pipeline.yaml`` (for the settings form)."""
    return pipeline_json_schema()
