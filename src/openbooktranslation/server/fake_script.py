"""``obt serve --engine-override fake``: every job uses the fake engine (tests, demos).

The end-to-end suite (E06) also needs scripted trouble, such as a rate limit after a few
chunks. The environment variable :data:`FAKE_SCRIPT_ENV` names a JSON file that configures the
fake engine::

    {
        "mode": "prefix",  # or "identity"
        "prefix": null,  # default "[<target language>] "
        "latency": 0.2,  # seconds per call
        "failures": [{"call": 3, "error": "rate_limited", "retry_after": 30}],
    }

``call`` counts engine calls over the whole server process (1-based), so a failure fires once:
after a resume, the job goes on. ``error`` is one of ``rate_limited``, ``auth_required``,
``unavailable``, ``refused`` and ``invalid_output``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from openbooktranslation.engines.base import Engine, TranslationRequest, TranslationResult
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
from openbooktranslation.pipeline.config import PipelineConfig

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

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        self._counter.calls += 1
        failure = self._failures.get(self._counter.calls)
        if failure is not None:
            raise failure.exception()
        return await super().translate(req)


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
