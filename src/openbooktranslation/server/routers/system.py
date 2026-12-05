"""Health, engines, presets and the pipeline JSON schema."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from openbooktranslation import __version__
from openbooktranslation.engines.models import ModelList, engine_models
from openbooktranslation.pipeline.config import available_presets, load_preset, pipeline_json_schema
from openbooktranslation.server.errors import ERROR_RESPONSES
from openbooktranslation.server.schemas import EngineHealthOut, EngineOut, HealthOut, PresetOut
from openbooktranslation.server.state import StateDep

router = APIRouter(tags=["system"], responses=ERROR_RESPONSES)

_PRESET_LANGUAGES = {"source_language", "target_language"}


@router.get("/health")
async def health(state: StateDep) -> HealthOut:
    """Liveness and app version."""
    return HealthOut(version=__version__, engine_override=state.options.engine_override)


@router.get("/engines")
async def list_engines(state: StateDep) -> list[EngineOut]:
    """Every engine with its capabilities and setup hint (no health check)."""
    return [
        EngineOut(
            id=info.id,
            display_name=info.display_name,
            subscription_based=info.subscription_based,
            setup_hint=info.setup_hint,
            capabilities=info.capabilities,
            cli_name=info.cli_name,
        )
        for info in state.registry.list()
    ]


@router.get("/engines/{engine_id}/health")
async def engine_health(engine_id: str, state: StateDep) -> EngineHealthOut:
    """Check whether an engine is ready. Runs only when called; cached for 30 s.

    For ``claude-subscription`` the check sends one tiny request with the user's plan.
    """
    result = await state.health.check(engine_id)
    return EngineHealthOut(
        engine=result.engine,
        status=result.health.status,
        message=result.health.message,
        hint=result.hint,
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
