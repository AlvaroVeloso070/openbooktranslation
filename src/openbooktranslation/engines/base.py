"""The engine protocol and the models that cross the engine boundary.

Every LLM backend implements :class:`Engine`. The pipeline only depends on this module and
on :mod:`openbooktranslation.engines.errors`, never on a vendor SDK.
"""

from __future__ import annotations

import json
from enum import StrEnum
from typing import ClassVar, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

Effort = Literal["low", "medium", "high"]
"""Pipeline effort levels. Engines map them to their own setting, or ignore them."""

DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"


MAX_NOTE_CHARS = 2000
"""Longest reviewer note sent with a block (E12)."""

MAX_FEEDBACK_CHARS = 2000
"""Longest retry feedback sent with a request (the rejection details of the previous answer)."""


class BlockIn(BaseModel):
    """One block to translate: its stable id and its text (with placeholders)."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1)
    text: str
    note: str | None = Field(default=None, max_length=MAX_NOTE_CHARS)
    """Guidance from the person reviewing the translation (a single-block retranslation);
    rendered after the blocks as reviewer guidance, never stored."""


class TranslationRequest(BaseModel):
    """One chunk to translate."""

    model_config = ConfigDict(frozen=True)

    system: str
    """The rendered system prompt (role, languages, style, glossary)."""
    context: list[tuple[str, str]] = Field(default_factory=list[tuple[str, str]])
    """Previous ``(source, translation)`` pairs, for continuity."""
    blocks: list[BlockIn] = Field(min_length=1)
    model: str
    effort: Effort | None = None
    feedback: str | None = Field(default=None, max_length=MAX_FEEDBACK_CHARS)
    """Why the previous answer for these blocks was rejected (a retry after invalid output);
    rendered after the blocks so the model can fix it."""

    @model_validator(mode="after")
    def _unique_ids(self) -> TranslationRequest:
        ids = [block.id for block in self.blocks]
        if len(set(ids)) != len(ids):
            raise ValueError("block ids must be unique within a request")
        return self

    @property
    def block_ids(self) -> list[str]:
        return [block.id for block in self.blocks]


class Usage(BaseModel):
    """Token usage reported by an engine for one call."""

    model_config = ConfigDict(frozen=True)

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float | None = None
    """Cost as reported by the vendor tooling. Informational only (notional on subscriptions)."""


class TranslationResult(BaseModel):
    """A validated translation of every block in the request."""

    model_config = ConfigDict(frozen=True)

    translations: dict[str, str]
    """Block id → translated text. Ids match the request exactly; placeholders are valid."""
    usage: Usage | None = None
    """``None`` when the engine does not report usage."""
    model: str | None = None
    """The model that actually served the request, when the engine reports it."""


class EngineCapabilities(BaseModel):
    """Static facts about an engine, used by the UI and the pipeline."""

    model_config = ConfigDict(frozen=True)

    structured_output: bool
    """The engine constrains output with a JSON schema (otherwise it is parsed and validated)."""
    reports_usage: bool
    supports_effort: bool
    subscription_based: bool
    analysis_batch_tokens: int | None = None
    """Split the book analysis into calls of about this many sample tokens (small local models
    find more terms in shorter prompts); ``None``: one call. ``stages.analyze.batch_tokens``
    overrides it."""
    review_scope: Literal["findings", "all"] = "findings"
    """The blocks the LLM review pass sends when ``stages.review.llm_scope`` is ``auto``:
    those with QA findings, or every translated block. ``all`` for local models, which cost
    nothing per request and whose translations have errors the checks rarely see."""


class HealthStatus(StrEnum):
    OK = "ok"
    NOT_INSTALLED = "not_installed"
    AUTH_REQUIRED = "auth_required"
    ERROR = "error"


class EngineHealth(BaseModel):
    """Result of :meth:`Engine.health`."""

    model_config = ConfigDict(frozen=True)

    status: HealthStatus
    message: str | None = None
    hint: str | None = None
    """What the user can do about it (shown in the UI)."""
    can_start: bool = False
    """The engine's local service is installed but not running, and the app can start it
    (``POST /api/engines/{id}/start``; Ollama only)."""

    @classmethod
    def ok(cls, message: str | None = None) -> EngineHealth:
        return cls(status=HealthStatus.OK, message=message)


@runtime_checkable
class Engine(Protocol):
    """A translation backend. See ``docs/architecture.md`` §5."""

    id: ClassVar[str]
    capabilities: ClassVar[EngineCapabilities]

    async def health(self) -> EngineHealth:
        """Check whether the engine can be used right now. Never reads credential files."""
        ...

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        """Translate every block of ``req``.

        Raises one of the errors in :mod:`openbooktranslation.engines.errors`; never returns
        a partial result.
        """
        ...

    async def complete_json[M: BaseModel](
        self,
        system: str,
        user: str,
        schema: type[M],
        *,
        model: str | None = None,
        effort: Effort | None = None,
    ) -> M:
        """Ask for a JSON answer matching ``schema`` (used by the analyze and review stages)."""
        ...


@runtime_checkable
class SetupAware(Protocol):
    """An engine that can tell, cheaply, whether it looks set up (optional, next to
    :class:`Engine`).

    :meth:`configured` answers without sending anything anywhere: no request to the vendor,
    no plan request, no child process, and it never reads credential files or OAuth tokens.
    It only looks at what the app may look at anyway: where the vendor's command is
    (``engines/locate.py``), whether an API key variable is set or a key is saved in the OS
    keychain (ADR 0010). The UI lists such engines before any health check has run.
    """

    def configured(self) -> bool | None:
        """``True``: looks set up (a health check may still find it signed out); ``False``:
        not set up; ``None``: cannot tell without asking it."""
        ...


def engine_configured(engine: Engine) -> bool | None:
    """:meth:`SetupAware.configured` for engines that implement it, else ``None``."""
    if isinstance(engine, SetupAware):
        return engine.configured()
    return None


OUTPUT_INSTRUCTIONS = (
    "Translate the blocks below. Reply with JSON only, with no commentary, in the form "
    '{"translations": [{"id": "<block id>", "text": "<translation>"}]}, with exactly one '
    "entry per block id. Keep every placeholder such as ⟦1⟧…⟦/1⟧ or ⟦2/⟧; you may move "
    "them to fit the target language's word order."
)


def render_user_message(req: TranslationRequest) -> str:
    """Render the user turn for a translate call: fixed instructions + the chunk as JSON,
    then the reviewer's note of a block, if any (after the glossary, in the system prompt,
    and the context, in the JSON), then the retry feedback, if any.

    The prompt templates proper (system prompt, style, glossary) are rendered by the pipeline
    (E04) into ``req.system``; this only fixes the input/output contract.
    """
    payload: dict[str, object] = {}
    if req.context:
        payload["context"] = [
            {"source": source, "translation": translation} for source, translation in req.context
        ]
    payload["blocks"] = [{"id": block.id, "text": block.text} for block in req.blocks]
    message = f"{OUTPUT_INSTRUCTIONS}\n\n{json.dumps(payload, ensure_ascii=False)}"
    for block in req.blocks:
        if block.note and block.note.strip():
            message += (
                f"\n\nReviewer guidance for block {block.id} (from the person reviewing this"
                " translation; apply it to that block only, and keep to the reply format"
                f" above):\n{block.note.strip()}"
            )
    if req.feedback and req.feedback.strip():
        message += (
            f"\n\nYour previous answer was rejected: {req.feedback.strip()}\nAnswer again in"
            " the same format, keeping every placeholder of each block exactly once and never"
            " adding placeholders that its text does not have."
        )
    return message


TRANSLATION_OUTPUT_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
                "required": ["id", "text"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["translations"],
    "additionalProperties": False,
}
"""JSON schema of the expected translate output, for engines with structured output."""


CLAUDE_MODEL_PREFIX = "claude-"
DEFAULT_MODEL_ALIASES = frozenset({"", "default", "auto"})


def vendor_model(requested: str | None) -> str | None:
    """The model to ask a non-Claude engine for, or ``None`` for "the tool's own default".

    ``pipeline.yaml`` defaults to a Claude model id, and switching engines does not change it.
    Engines of other vendors (Codex, Gemini, Ollama) treat a Claude model id, an empty value,
    ``default`` or ``auto`` as "no model chosen" instead of sending a model id their vendor
    cannot serve.
    """
    if requested is None:
        return None
    model = requested.strip()
    lowered = model.lower()
    if lowered in DEFAULT_MODEL_ALIASES or lowered.startswith(CLAUDE_MODEL_PREFIX):
        return None
    return model
