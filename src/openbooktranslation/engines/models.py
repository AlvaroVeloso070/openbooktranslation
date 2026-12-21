"""The models each engine offers, for the model picker of the web UI (E12).

The lists are suggestions: ``engine.model`` in ``pipeline.yaml`` stays free text and is never
checked against them.

- ``claude-subscription`` and ``anthropic-api``: one static list of Claude models; the default
  is the engine's default model.
- ``codex-cli`` and ``gemini-cli``: static lists holding the CLI's own default (``default`` for
  Codex, ``auto`` for Gemini) and, for Gemini, the aliases the CLI understands.
- ``ollama``: the chat models installed in the user's Ollama (``GET /api/tags``, embedding
  models left out); when Ollama cannot be reached the list is empty and ``unavailable_reason``
  says why.
- ``fake``: one model.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from openbooktranslation.engines.base import DEFAULT_CLAUDE_MODEL
from openbooktranslation.engines.errors import EngineError
from openbooktranslation.engines.registry import EngineInfo


class ModelInfo(BaseModel):
    """One model an engine can use."""

    model_config = ConfigDict(frozen=True)

    id: str
    """What goes into ``engine.model``."""
    display_name: str
    default: bool = False
    """The engine's default model (at most one per list)."""


class ModelList(BaseModel):
    """The models of one engine."""

    model_config = ConfigDict(frozen=True)

    engine: str
    models: list[ModelInfo]
    unavailable_reason: str | None = None
    """Why the list is empty although the engine lists models at runtime (Ollama down)."""


CLAUDE_MODELS: tuple[tuple[str, str], ...] = (
    ("claude-fable-5-2", "Claude Fable 5.2"),
    ("claude-opus-5-5", "Claude Opus 5.5"),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
    ("claude-haiku-5-5", "Claude Haiku 5.5"),
)
"""The Claude models offered by both Claude engines, most capable first."""


def _claude(default: str) -> tuple[ModelInfo, ...]:
    return tuple(
        ModelInfo(id=model_id, display_name=name, default=model_id == default)
        for model_id, name in CLAUDE_MODELS
    )


STATIC_MODELS: dict[str, tuple[ModelInfo, ...]] = {
    "claude-subscription": _claude(DEFAULT_CLAUDE_MODEL),
    "anthropic-api": _claude(DEFAULT_CLAUDE_MODEL),
    "codex-cli": (ModelInfo(id="default", display_name="Codex default", default=True),),
    "gemini-cli": (
        ModelInfo(id="auto", display_name="Gemini CLI default (auto)", default=True),
        ModelInfo(id="pro", display_name="Gemini Pro"),
        ModelInfo(id="flash", display_name="Gemini Flash"),
        ModelInfo(id="flash-lite", display_name="Gemini Flash-Lite"),
    ),
    "fake": (ModelInfo(id="fake", display_name="Fake model", default=True),),
}


@runtime_checkable
class ListsInstalledModels(Protocol):
    """An engine whose models are only known at runtime (Ollama)."""

    async def chat_models(self) -> list[str]: ...


async def engine_models(info: EngineInfo) -> ModelList:
    """The models of a registered engine: its static list, or the installed models.

    Never raises for an engine that cannot be reached: the list is empty and
    ``unavailable_reason`` explains it.
    """
    static = STATIC_MODELS.get(info.id)
    if static is not None:
        return ModelList(engine=info.id, models=list(static))
    engine = info.create()
    if not isinstance(engine, ListsInstalledModels):
        return ModelList(engine=info.id, models=[])
    try:
        names = await engine.chat_models()
    except EngineError as exc:
        return ModelList(engine=info.id, models=[], unavailable_reason=exc.message)
    default: object = getattr(engine, "default_model", None)
    defaults = {default, f"{default}:latest"} if isinstance(default, str) else set[str]()
    chosen = next((name for name in names if name in defaults), None)
    return ModelList(
        engine=info.id,
        models=[ModelInfo(id=name, display_name=name, default=name == chosen) for name in names],
    )
