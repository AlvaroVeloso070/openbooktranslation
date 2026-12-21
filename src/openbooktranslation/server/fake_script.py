"""``obt serve --engine-override fake``: every job uses the fake engine (tests, demos).

The end-to-end suite (E06) also needs scripted trouble, such as a rate limit after a few
chunks. The environment variable :data:`FAKE_SCRIPT_ENV` names a JSON file that configures the
fake engine::

    {
        "mode": "prefix",  # or "identity"
        "prefix": null,  # default "[<target language>] "
        "latency": 0.2,  # seconds per call
        "failures": [{"call": 3, "error": "rate_limited", "retry_after": 30}],
        "analysis": {
            "terms": [{"term": "Fox", "translation": "Raposa", "kind": "name"}],
            "style_notes": "Plain prose.",
        },
        "review_suffix": " (reviewed)",
        "review_false_alarms": ["glossary"],
        "book_metadata": {"title": "Fábulas", "authors": ["Esopo"]},
    }

``call`` counts engine calls (translations and JSON requests) over the whole server process
(1-based), so a failure fires once: after a resume, the job goes on. ``error`` is one of
``rate_limited``, ``auth_required``, ``unavailable``, ``refused`` and ``invalid_output``.

The quality stages (E07) ask for JSON: the analyze stage gets ``analysis`` (no terms and no
style notes by default) and the LLM review pass corrects every block it is sent by appending
``review_suffix`` to its translation (no corrections without it): one span edit (E18-3) whose
quote is the shortest end of the translation that occurs only once in it. A block sent with a
finding of a check listed in ``review_false_alarms`` is kept as it is instead, and those
findings are reported as false alarms.

The import (and a job, when the import got none) also asks for the book's title and authors in
the target language (E16): the answer is ``book_metadata`` (none by default, so the library
and the exports keep the original title). That request is **not** counted in ``call``, so
adding it did not move the scripted failures of the e2e suite, and it is answered without
``latency``, so an import stays quick.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from openbooktranslation.engines.base import (
    Effort,
    Engine,
    TranslationRequest,
    TranslationResult,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    ContentRefused,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.output import validate_json_payload
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.edits import count_occurrences
from openbooktranslation.pipeline.stages.analyze import AnalysisResult
from openbooktranslation.pipeline.stages.metadata import BookMetadataResult
from openbooktranslation.pipeline.stages.review import ReviewResult

FAKE_SCRIPT_ENV = "OBT_FAKE_ENGINE_SCRIPT"
OVERRIDABLE_ENGINES = ("fake",)

FailureKind = Literal["rate_limited", "auth_required", "unavailable", "refused", "invalid_output"]


class FakeScriptError(Exception):
    """The engine override or its script is invalid."""


class FakeFailure(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call: int = Field(ge=1)
    error: FailureKind
    retry_after: float | None = Field(default=None, ge=0)
    message: str | None = None

    def exception(self) -> EngineError:
        message = self.message or f"scripted {self.error.replace('_', ' ')}"
        match self.error:
            case "rate_limited":
                return RateLimited(message, retry_after=self.retry_after)
            case "auth_required":
                return AuthRequired(message, hint="Scripted: nothing to do, just resume.")
            case "unavailable":
                return EngineUnavailable(message)
            case "refused":
                return ContentRefused(message, category="scripted")
            case "invalid_output":
                return InvalidOutput(InvalidOutputReason.BAD_SHAPE, message)


class FakeScript(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["prefix", "identity"] = "prefix"
    prefix: str | None = None
    latency: float = Field(default=0.0, ge=0, le=60)
    failures: list[FakeFailure] = Field(default_factory=list[FakeFailure])
    analysis: AnalysisResult = Field(
        default_factory=lambda: AnalysisResult(terms=[], style_notes="")
    )
    review_suffix: str | None = None
    review_false_alarms: list[str] = Field(default_factory=list[str])
    """Checks whose findings the review pass calls false alarms (keeping the block as is)."""
    book_metadata: BookMetadataResult | None = None
    """The title and authors suggested in the target language (``None``: no suggestion)."""


class _Counter:
    def __init__(self) -> None:
        self.calls = 0


class ScriptedFakeEngine(FakeEngine):
    """A :class:`FakeEngine` whose calls are counted by a shared counter, raising the scripted
    failure when its call number comes up."""

    def __init__(
        self, script: FakeScript, counter: _Counter, *, prefix: str, concurrency: int
    ) -> None:
        super().__init__(
            script.mode, prefix=prefix, latency=script.latency, concurrency=concurrency
        )
        self._failures = {failure.call: failure for failure in script.failures}
        self._counter = counter

        self._analysis = script.analysis
        self._review_suffix = script.review_suffix
        self._false_alarms = set(script.review_false_alarms)
        self._book_metadata = script.book_metadata

    def _count_call(self) -> None:
        self._counter.calls += 1
        failure = self._failures.get(self._counter.calls)
        if failure is not None:
            raise failure.exception()

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        self._count_call()
        return await super().translate(req)

    async def complete_json[M: BaseModel](
        self,
        system: str,
        user: str,
        schema: type[M],
        *,
        model: str | None = None,
        effort: Effort | None = None,
    ) -> M:
        payload: Any
        if schema is BookMetadataResult:
            # Not counted: scripted failures keep their positions in the e2e scripts.
            # Nor delayed: the import asks for it, and ``latency`` paces the jobs.
            payload = {} if self._book_metadata is None else self._book_metadata.model_dump()
            self.json_calls.append((system, user))
            return validate_json_payload(payload, schema)
        self._count_call()
        if schema is AnalysisResult:
            payload = self._analysis.model_dump()
        elif schema is ReviewResult:
            blocks: list[dict[str, Any]] = json.loads(user)["blocks"]
            payload = {"blocks": [r for b in blocks if (r := self._review(b)) is not None]}
        else:
            return await super().complete_json(system, user, schema, model=model, effort=effort)
        self.json_calls.append((system, user))
        await self._delay()
        return validate_json_payload(payload, schema)

    def _review(self, block: dict[str, Any]) -> dict[str, Any] | None:
        """The scripted review of one block: false alarms, a correction, or nothing."""
        findings: list[dict[str, Any]] = block.get("findings", [])
        alarms = sorted({f["check"] for f in findings if f.get("check") in self._false_alarms})
        if alarms:
            return {
                "id": block["id"],
                "edits": [],
                "false_alarms": [{"check": c, "reason": "Scripted false alarm."} for c in alarms],
            }
        if self._review_suffix is None:
            return None
        quote = unique_tail(block["translation"])
        edit = {
            "quote": quote,
            "fix": quote + self._review_suffix,
            "category": "grammar",
            "severity": "minor",
            "reason": "Scripted correction.",
        }
        return {"id": block["id"], "edits": [edit], "false_alarms": []}


def unique_tail(text: str, shortest: int = 12) -> str:
    """The shortest end of ``text`` (at least ``shortest`` characters, or all of it) that
    occurs only once in it."""
    for size in range(min(shortest, len(text)), len(text)):
        tail = text[-size:]
        if count_occurrences(text, tail) == 1:
            return tail
    return text  # the whole text occurs once


class FakeEngineFactory:
    """The job manager's engine factory under ``--engine-override fake``."""

    def __init__(self, script: FakeScript | None = None) -> None:
        self.script = script or FakeScript()
        self._counter = _Counter()

    @property
    def calls(self) -> int:
        return self._counter.calls

    def __call__(self, config: PipelineConfig) -> Engine:
        prefix = self.script.prefix
        if prefix is None:
            prefix = f"[{config.target_language}] "
        return ScriptedFakeEngine(
            self.script, self._counter, prefix=prefix, concurrency=config.engine.concurrency
        )


def load_fake_script(path: Path) -> FakeScript:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FakeScriptError(f"{FAKE_SCRIPT_ENV}: cannot read {path}: {exc}") from exc
    try:
        return FakeScript.model_validate(raw)
    except ValidationError as exc:
        raise FakeScriptError(f"{FAKE_SCRIPT_ENV}: invalid script {path}:\n{exc}") from exc


def override_factory(
    engine_override: str | None, env: Mapping[str, str] | None = None
) -> FakeEngineFactory | None:
    """The engine factory for ``--engine-override`` (``None`` without an override).

    Only ``fake`` can be forced; the script in :data:`FAKE_SCRIPT_ENV` is read only then.
    """
    if engine_override is None:
        return None
    if engine_override not in OVERRIDABLE_ENGINES:
        raise FakeScriptError(
            f"--engine-override only accepts {', '.join(OVERRIDABLE_ENGINES)} (for tests and "
            f"demos), not {engine_override!r}"
        )
    environ = os.environ if env is None else env
    path = environ.get(FAKE_SCRIPT_ENV, "")
    return FakeEngineFactory(load_fake_script(Path(path)) if path else None)
