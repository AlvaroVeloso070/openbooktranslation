"""``gemini-cli``: Google's Gemini models through the official Gemini CLI, headless.

The user installs Google's ``gemini`` command and sets up its authentication themselves (a
Gemini API key in ``GEMINI_API_KEY``, Vertex AI, or a Gemini Code Assist Standard/Enterprise
sign-in). The CLI authenticates on its own; this module never reads, stores, logs or forwards
credentials and never looks under ``~/.gemini`` (ADR 0002).

Note (December 2026): since 18 June 2026 the Gemini CLI no longer serves Google AI Pro/Ultra
or free personal sign-ins; Google moved those users to the Antigravity CLI. Paid API keys and
Code Assist Standard/Enterprise licenses keep working with the Gemini CLI.

Every call is one ``gemini --output-format stream-json`` run, locked down to a text task (see
:func:`build_args` and :data:`WORKSPACE_SETTINGS`): no built-in tools, no extensions, no MCP
servers, no skills, no ``GEMINI.md`` memory, our own system prompt (``GEMINI_SYSTEM_MD``) and an
empty temporary working directory. The prompt goes through stdin.

Docs: https://geminicli.com/docs/cli/headless/ and the CLI and configuration references,
checked 2026-12-04.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, cast

from pydantic import BaseModel

from openbooktranslation.engines.base import (
    Effort,
    EngineCapabilities,
    EngineHealth,
    HealthStatus,
    TranslationRequest,
    TranslationResult,
    Usage,
    render_user_message,
    vendor_model,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.locate import LocatedTool, child_env, find_cli
from openbooktranslation.engines.output import parse_json_output, parse_translation_output
from openbooktranslation.engines.subprocess_cli import (
    CliNotFound,
    CliResult,
    isolated_workdir,
    json_events,
    retry_after_from_text,
    run_cli,
)

logger = logging.getLogger(__name__)

GEMINI_CLI = "gemini"
AUTH_HINT = (
    "Set GEMINI_API_KEY to a paid Gemini API key in the environment you start "
    "OpenBookTranslation from, or sign in to the Gemini CLI with a Gemini Code Assist "
    "Standard/Enterprise license (run `gemini` once). Google AI Pro/Ultra and free personal "
    "sign-ins no longer work with the Gemini CLI."
)
INSTALL_HINT = (
    "Install the Gemini CLI (https://geminicli.com, e.g. `npm install -g @google/gemini-cli`). "
    "If `gemini` is installed outside your PATH and the standard install folders, set its "
    "location in Settings → Engines. " + AUTH_HINT
)
NOT_FOUND = "The `gemini` command was not found on PATH or in the standard install folders."
MODEL_HINT = "Pick a Gemini model (e.g. `flash` or `pro`), or set the model to `auto`."
PROBE_MODEL = "flash-lite"
PROBE_SYSTEM = "You are a health check. Reply with the single word OK."
DEFAULT_TIMEOUT_SECONDS = 900.0
PROBE_TIMEOUT_SECONDS = 120.0
PROMPT_FLAG_TEXT = "Follow the instructions above."
"""``--prompt`` text; the CLI appends it to the prompt read from stdin."""
NO_MCP_SERVERS = "obt-no-mcp-servers"
"""An MCP allowlist entry that matches no server, so none is started."""
EXIT_AUTH = 41
"""The Gemini CLI's exit status for authentication errors."""

SYSTEM_PROMPT_FILE = "system.md"
WORKSPACE_SETTINGS: dict[str, Any] = {
    # an empty allowlist registers no built-in tool; the exclusions are a second fence
    "tools": {
        "core": [],
        "exclude": [
            "run_shell_command",
            "write_file",
            "replace",
            "web_fetch",
            "google_web_search",
            "save_memory",
        ],
    },
    # no GEMINI.md memory (home or parents) in the prompt
    "context": {"fileName": ["OBT-NO-CONTEXT-FILE.md"], "memoryBoundaryMarkers": []},
    "skills": {"enabled": False},
    "privacy": {"usageStatisticsEnabled": False},
    "telemetry": {"enabled": False},
    "general": {"checkpointing": {"enabled": False}},
}
"""Workspace settings (``<temp dir>/.gemini/settings.json``); they override the user's own
settings for this run. They only switch features *off*."""

_RATE_LIMIT_RE = re.compile(
    r"\b429\b|resource[_ ]exhausted|quota|rate limit|too many requests|exhausted your capacity",
    re.IGNORECASE,
)
_AUTH_RE = re.compile(
    r"\b401\b|\b403\b|unauthenticated|permission[_ ]denied|auth method|authenticat|"
    r"api key not valid|invalid api key|GEMINI_API_KEY|log ?in|sign ?in",
    re.IGNORECASE,
)
_UNAVAILABLE_RE = re.compile(
    r"\b5\d\d\b|unavailable|overloaded|deadline[_ ]exceeded|internal error|fetch failed|"
    r"ECONNRESET|ECONNREFUSED|ETIMEDOUT|ENOTFOUND|network",
    re.IGNORECASE,
)
_OUTDATED_RE = re.compile(
    r"unexpected argument|unknown (?:argument|option)|unrecognized (?:argument|option)",
    re.IGNORECASE,
)
UPDATE_HINT = (
    "Update the Gemini CLI (`npm install -g @google/gemini-cli@latest`); this engine needs a "
    "2026 release."
)
_MODEL_RE = re.compile(r"model.*(?:not found|not supported|does not exist)", re.IGNORECASE)


def build_args(*, executable: str, model: str | None) -> list[str]:
    """The ``gemini`` command line for one headless, tool-less text task.

    - ``--output-format stream-json``: JSONL events (``init``, ``message``, ``result``, ...).
    - ``--approval-mode default``: nothing is auto-approved; headless runs cannot approve.
    - ``--extensions none``: no extensions; ``--allowed-mcp-server-names`` with a name that
      matches nothing: no MCP servers.
    - ``--model`` only when a non-default model is asked for (:func:`vendor_model`).
    - ``--prompt``: a short line the CLI appends to the prompt read from stdin (which carries
      the request, so its size is not limited by the command line).
    """
    args = [
        executable,
        "--output-format",
        "stream-json",
        "--approval-mode",
        "default",
        "--extensions",
        "none",
        "--allowed-mcp-server-names",
        NO_MCP_SERVERS,
    ]
    if model is not None:
        args += ["--model", model]
    args += ["--prompt", PROMPT_FLAG_TEXT]
    return args


def prepare_workdir(workdir: Path, system: str) -> dict[str, str]:
    """Write the system prompt and the workspace settings; return the isolation environment.

    - ``GEMINI_SYSTEM_MD``: our system prompt fully replaces the CLI's built-in one.
    - ``GEMINI_CLI_TRUST_WORKSPACE``: trust the (empty) temporary directory, so its settings
      apply in headless mode.
    - ``GEMINI_TELEMETRY_ENABLED=false``: no telemetry.
    """
    system_md = workdir / SYSTEM_PROMPT_FILE
    system_md.write_text(system, encoding="utf-8")
    settings_dir = workdir / ".gemini"
    settings_dir.mkdir()
    (settings_dir / "settings.json").write_text(json.dumps(WORKSPACE_SETTINGS), encoding="utf-8")
    return {
        "GEMINI_SYSTEM_MD": str(system_md),
        "GEMINI_CLI_TRUST_WORKSPACE": "true",
        "GEMINI_TELEMETRY_ENABLED": "false",
        "NO_COLOR": "1",
    }


@dataclass
class _Run:
    """What one ``gemini`` run reported."""

    texts: list[str] = field(default_factory=list[str])
    model: str | None = None
    status: str | None = None
    usage: Usage | None = None
    errors: list[str] = field(default_factory=list[str])


def _parse_events(lines: Sequence[str]) -> _Run:
    run = _Run()
    for event in json_events(lines):
        kind = event.get("type")
        if kind == "init":
            model = event.get("model")
            run.model = model if isinstance(model, str) and model else run.model
        elif kind == "message":
            content = event.get("content")
            if event.get("role") == "assistant" and isinstance(content, str):
                run.texts.append(content)
        elif kind == "error":
            if event.get("severity") != "warning":
                run.errors.append(str(event.get("message") or "error"))
        elif kind == "result":
            run.status = str(event.get("status"))
            error = event.get("error")
            if isinstance(error, dict):
                message = cast(dict[str, Any], error).get("message")
                run.errors.append(str(message or "error"))
            run.usage = _usage(event.get("stats"))
    return run


def _int(value: Any) -> int:
    return value if isinstance(value, int) else 0


def _usage(data: Any) -> Usage | None:
    if not isinstance(data, dict):
        return None
    stats = cast(dict[str, Any], data)
    cached = _int(stats.get("cached"))
    fresh = stats.get("input")
    input_tokens = fresh if isinstance(fresh, int) else _int(stats.get("input_tokens")) - cached
    return Usage(
        input_tokens=max(0, input_tokens),
        output_tokens=_int(stats.get("output_tokens")),
        cache_read_tokens=cached,
    )


@dataclass(frozen=True)
class _Completion:
    text: str
    usage: Usage | None
    model: str | None


class GeminiCliEngine:
    """Translate with Gemini through the user's own ``gemini`` CLI."""

    id: ClassVar[str] = "gemini-cli"
    capabilities: ClassVar[EngineCapabilities] = EngineCapabilities(
        structured_output=False,
        reports_usage=True,
        supports_effort=False,
        subscription_based=False,
    )

    def __init__(
        self,
        *,
        concurrency: int = 1,
        default_model: str | None = None,
        probe_model: str = PROBE_MODEL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        cli_path: str | None = None,
        which: Callable[[str], str | None] = shutil.which,
        env: Mapping[str, str] | None = None,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self.concurrency = concurrency
        self.default_model = default_model
        """``None``: the Gemini CLI's default (``auto``)."""
        self.probe_model = probe_model
        self.timeout = timeout
        self.cli_path = cli_path
        """The ``cli_path`` setting: where the user says ``gemini`` is (``None``: look)."""
        self._which = which
        self._env = env
        self._semaphore = asyncio.Semaphore(concurrency)

    # ---------------------------------------------------------------- protocol

    def locate(self) -> LocatedTool | None:
        """Where the ``gemini`` command is (``engines/locate.py``), or ``None``."""
        return find_cli(GEMINI_CLI, self.cli_path, which=self._which, env=self._env)

    def configured(self) -> bool:
        """Whether ``gemini`` is found (its sign-in is only known to :meth:`health`)."""
        return self.locate() is not None

    async def health(self) -> EngineHealth:
        if self.locate() is None:
            return EngineHealth(
                status=HealthStatus.NOT_INSTALLED, message=NOT_FOUND, hint=INSTALL_HINT
            )
        try:
            await self._complete(
                system=PROBE_SYSTEM,
                user="Health check.",
                model=self.probe_model,
                time_limit=PROBE_TIMEOUT_SECONDS,
            )
        except AuthRequired as exc:
            return EngineHealth(
                status=HealthStatus.AUTH_REQUIRED, message=exc.message, hint=AUTH_HINT
            )
        except RateLimited as exc:
            when = "" if exc.retry_after is None else f" (retry in {exc.retry_after:.0f} s)"
            return EngineHealth(
                status=HealthStatus.ERROR,
                message=f"Signed in, but a quota or rate limit is reached{when}.",
            )
        except EngineError as exc:
            return EngineHealth(status=HealthStatus.ERROR, message=exc.message)
        return EngineHealth.ok("The `gemini` CLI answered.")

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        completion = await self._complete(
            system=req.system,
            user=render_user_message(req),
            model=vendor_model(req.model) or self.default_model,
            time_limit=self.timeout,
        )
        translations = parse_translation_output(completion.text, req)
        return TranslationResult(
            translations=translations, usage=completion.usage, model=completion.model
        )

    async def complete_json[M: BaseModel](
        self,
        system: str,
        user: str,
        schema: type[M],
        *,
        model: str | None = None,
        effort: Effort | None = None,
    ) -> M:
        completion = await self._complete(
            system=system,
            user=user,
            model=vendor_model(model) or self.default_model,
            time_limit=self.timeout,
        )
        return parse_json_output(completion.text, schema)

    # ---------------------------------------------------------------- internals

    async def _complete(
        self, *, system: str, user: str, model: str | None, time_limit: float
    ) -> _Completion:
        tool = self.locate()
        if tool is None:
            raise EngineUnavailable(f"{NOT_FOUND} {INSTALL_HINT}")
        async with self._semaphore:
            with isolated_workdir(prefix="obt-gemini-") as workdir:
                env = child_env(tool.path, env=self._env, which=self._which)
                env.update(prepare_workdir(workdir, system))
                try:
                    result = await run_cli(
                        build_args(executable=tool.path, model=model),
                        stdin=user,
                        timeout=time_limit,
                        cwd=workdir,
                        env=env,
                    )
                except CliNotFound as exc:
                    raise EngineUnavailable(f"{exc.message}. {INSTALL_HINT}") from exc
        return self._finish(result)

    def _finish(self, result: CliResult) -> _Completion:
        run = _parse_events(result.stdout_lines)
        # `error` events are non-fatal; the `result` event says whether the run succeeded.
        if run.status == "success":
            text = "".join(run.texts)
            if not text.strip():
                raise InvalidOutput(InvalidOutputReason.NO_OUTPUT, "the model returned no text")
            return _Completion(text=text, usage=run.usage, model=run.model)
        raise self._classify(run, result)

    def _classify(self, run: _Run, result: CliResult) -> EngineError:
        """Map a failed run (error events, exit status, stderr) to one of our errors."""
        text = " ".join([*run.errors, result.stderr]).strip()
        detail = text[:300] or "no details"
        if _RATE_LIMIT_RE.search(text):
            return RateLimited(
                f"Gemini quota or rate limit reached: {detail}",
                retry_after=retry_after_from_text(text),
            )
        if result.returncode == EXIT_AUTH or _AUTH_RE.search(text):
            return AuthRequired(f"The `gemini` CLI is not authenticated: {detail}", hint=AUTH_HINT)
        if _OUTDATED_RE.search(text):
            return EngineUnavailable(
                f"The `gemini` CLI rejected its arguments: {detail}. {UPDATE_HINT}"
            )
        if _MODEL_RE.search(text):
            return EngineError(f"Gemini cannot use this model: {detail}. {MODEL_HINT}")
        if _UNAVAILABLE_RE.search(text) or not run.errors:
            return EngineUnavailable(
                f"The `gemini` CLI failed (exit code {result.returncode}): {detail}"
            )
        return EngineError(f"The `gemini` CLI reported an error: {detail}")
