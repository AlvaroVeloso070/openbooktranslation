"""``codex-cli``: the user's ChatGPT plan (or OpenAI key) through the official Codex CLI.

The user installs OpenAI's ``codex`` command and signs in with ``codex login`` themselves; the
CLI authenticates on its own. This module never reads, stores, logs or forwards credentials and
never looks under ``~/.codex`` (ADR 0002). Sign-in state comes only from ``codex login status``
(its exit status; the output is not kept).

Every call is one non-interactive ``codex exec`` run, locked down to a text task (see
:func:`build_exec_args`): read-only sandbox, no web search, no session files, none of the
user's ``config.toml``, rules or ``AGENTS.md``, in an empty temporary directory. The prompt goes
through stdin, the answer comes back as JSONL events (``--json``), and ``translate`` constrains
the final message with ``--output-schema``.

Docs: https://developers.openai.com/codex/noninteractive (``codex exec``), checked 2026-12-04.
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
    TRANSLATION_OUTPUT_SCHEMA,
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
    CliTimeout,
    isolated_workdir,
    json_events,
    retry_after_from_text,
    run_cli,
)

logger = logging.getLogger(__name__)

CODEX_CLI = "codex"
LOGIN_HINT = "Run `codex login` in a terminal and sign in with your ChatGPT account."
INSTALL_HINT = (
    "Install the Codex CLI (https://developers.openai.com/codex/cli, e.g. "
    "`npm install -g @openai/codex`), then run `codex login`. If `codex` is installed outside "
    "your PATH and the standard install folders, set its location in Settings → Engines."
)
NOT_FOUND = "The `codex` command was not found on PATH or in the standard install folders."
MODEL_HINT = (
    "Pick a model your Codex sign-in can use, or set the model to `default` to use the Codex "
    "default."
)
DEFAULT_TIMEOUT_SECONDS = 900.0
STATUS_TIMEOUT_SECONDS = 30.0

# ``-c key=value`` overrides (TOML values). They only switch features *off*.
CONFIG_OVERRIDES: tuple[str, ...] = (
    'web_search="disabled"',  # no web search tool
    'history.persistence="none"',  # no prompt history file
    "project_doc_max_bytes=0",  # no AGENTS.md in the instructions
    "analytics.enabled=false",
    "check_for_update_on_startup=false",
)

_RATE_LIMIT_RE = re.compile(
    r"usage limit|rate limit|too many requests|\b429\b|quota|usage_limit", re.IGNORECASE
)
_AUTH_RE = re.compile(
    r"\b401\b|unauthori[sz]ed|not logged in|log ?in again|codex login|sign in again|"
    r"access token|refresh token|authenticat",
    re.IGNORECASE,
)
_UNAVAILABLE_RE = re.compile(
    r"\b5\d\d\b|service unavailable|overloaded|stream disconnected|error sending request|"
    r"connection (?:reset|refused)|timed out|network",
    re.IGNORECASE,
)
_OUTDATED_RE = re.compile(
    r"unexpected argument|unknown (?:argument|option)|unrecognized (?:argument|option)",
    re.IGNORECASE,
)
UPDATE_HINT = (
    "Update the Codex CLI (`npm install -g @openai/codex@latest`); this engine needs a 2026 "
    "release."
)
_MODEL_RE = re.compile(r"model .*(?:not supported|does not exist|not found)|unknown model", re.I)


def build_exec_args(
    *,
    executable: str,
    workdir: str,
    model: str | None,
    effort: Effort | None,
    output_schema: str | None,
) -> list[str]:
    """The ``codex exec`` command line for one isolated, non-interactive text task.

    - ``--json``: JSONL events on stdout; ``--color never``.
    - ``--sandbox read-only``: anything the model tries to run cannot write files or use the
      network; ``--cd <empty temp dir>`` + ``--skip-git-repo-check``: nothing to read either.
    - ``--ephemeral``: no session rollout files on disk (book text is not persisted).
    - ``--ignore-user-config`` / ``--ignore-rules``: none of the user's ``config.toml`` (MCP
      servers, profiles, ...) or execpolicy rules. Authentication still works: the CLI keeps
      using its own sign-in.
    - ``-c`` overrides: :data:`CONFIG_OVERRIDES`, plus ``model_reasoning_effort`` for ``effort``.
    - ``--model`` only when a non-default model is asked for (:func:`vendor_model`).
    - ``--output-schema``: a JSON Schema file for the final answer (translate only).
    - ``-``: the prompt is read from stdin (no size limit, not visible in ``ps``).
    """
    args = [
        executable,
        "exec",
        "--json",
        "--color",
        "never",
        "--sandbox",
        "read-only",
        "--skip-git-repo-check",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--cd",
        workdir,
    ]
    for override in CONFIG_OVERRIDES:
        args += ["-c", override]
    if effort is not None:
        args += ["-c", f'model_reasoning_effort="{effort}"']
    if model is not None:
        args += ["--model", model]
    if output_schema is not None:
        args += ["--output-schema", output_schema]
    args.append("-")
    return args


def build_prompt(system: str, user: str) -> str:
    """``codex exec`` has no system-prompt flag: our instructions lead the prompt."""
    return f"<instructions>\n{system}\n</instructions>\n\n{user}"


@dataclass
class _Run:
    """What one ``codex exec`` run reported."""

    message: str | None = None
    usage: Usage | None = None
    completed: bool = False
    errors: list[str] = field(default_factory=list[str])


def _parse_events(lines: Sequence[str]) -> _Run:
    run = _Run()
    for event in json_events(lines):
        kind = event.get("type")
        if kind == "item.completed":
            item = event.get("item")
            if isinstance(item, dict):
                item = cast(dict[str, Any], item)
                text = item.get("text")
                if item.get("type") == "agent_message" and isinstance(text, str):
                    run.message = text
        elif kind == "turn.completed":
            run.completed = True
            run.usage = _usage(event.get("usage"))
        elif kind == "turn.failed":
            error = event.get("error")
            message = None
            if isinstance(error, dict):
                message = cast(dict[str, Any], error).get("message")
            run.errors.append(str(message or "turn failed"))
        elif kind == "error":
            run.errors.append(str(event.get("message") or "error"))
    return run


def _int(value: Any) -> int:
    return value if isinstance(value, int) else 0


def _usage(data: Any) -> Usage | None:
    if not isinstance(data, dict):
        return None
    usage = cast(dict[str, Any], data)
    total_input = _int(usage.get("input_tokens"))
    cached = _int(usage.get("cached_input_tokens"))
    return Usage(
        input_tokens=max(0, total_input - cached),
        output_tokens=_int(usage.get("output_tokens")),
        cache_read_tokens=cached,
    )


class CodexCliEngine:
    """Translate with the user's ChatGPT plan through ``codex exec``."""

    id: ClassVar[str] = "codex-cli"
    capabilities: ClassVar[EngineCapabilities] = EngineCapabilities(
        structured_output=True,
        reports_usage=True,
        supports_effort=True,
        subscription_based=True,
    )

    def __init__(
        self,
        *,
        concurrency: int = 1,
        default_model: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        cli_path: str | None = None,
        which: Callable[[str], str | None] = shutil.which,
        env: Mapping[str, str] | None = None,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self.concurrency = concurrency
        self.default_model = default_model
        """``None``: the model configured in Codex itself."""
        self.timeout = timeout
        self.cli_path = cli_path
        """The ``cli_path`` setting: where the user says ``codex`` is (``None``: look)."""
        self._which = which
        self._env = env
        self._semaphore = asyncio.Semaphore(concurrency)

    # ---------------------------------------------------------------- protocol

    def locate(self) -> LocatedTool | None:
        """Where the ``codex`` command is (``engines/locate.py``), or ``None``."""
        return find_cli(CODEX_CLI, self.cli_path, which=self._which, env=self._env)

    def configured(self) -> bool:
        """Whether ``codex`` is found (its sign-in is only known to :meth:`health`)."""
        return self.locate() is not None

    async def health(self) -> EngineHealth:
        tool = self.locate()
        if tool is None:
            return EngineHealth(
                status=HealthStatus.NOT_INSTALLED, message=NOT_FOUND, hint=INSTALL_HINT
            )
        try:
            result = await run_cli(
                [tool.path, "login", "status"],
                timeout=STATUS_TIMEOUT_SECONDS,
                env=self._child_env(tool),
            )
        except CliNotFound:
            return EngineHealth(
                status=HealthStatus.NOT_INSTALLED,
                message="The `codex` command could not be started.",
                hint=INSTALL_HINT,
            )
        except CliTimeout as exc:
            return EngineHealth(status=HealthStatus.ERROR, message=exc.message)
        # Only the exit status is used: the status text can show a (masked) API key.
        if result.ok:
            return EngineHealth.ok("Signed in with the `codex` CLI.")
        return EngineHealth(
            status=HealthStatus.AUTH_REQUIRED,
            message="The `codex` CLI is not signed in.",
            hint=LOGIN_HINT,
        )

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        model = vendor_model(req.model) or self.default_model
        text, usage = await self._complete(
            system=req.system,
            user=render_user_message(req),
            model=model,
            effort=req.effort,
            schema=TRANSLATION_OUTPUT_SCHEMA,
        )
        translations = parse_translation_output(text, req)
        return TranslationResult(translations=translations, usage=usage, model=model)

    async def complete_json[M: BaseModel](
        self,
        system: str,
        user: str,
        schema: type[M],
        *,
        model: str | None = None,
        effort: Effort | None = None,
    ) -> M:
        # No --output-schema here: OpenAI's strict schemas reject many pydantic schemas
        # (optional fields, defaults); the answer is parsed and validated instead.
        text, _ = await self._complete(
            system=system,
            user=user,
            model=vendor_model(model) or self.default_model,
            effort=effort,
            schema=None,
        )
        return parse_json_output(text, schema)

    # ---------------------------------------------------------------- internals

    def _child_env(self, tool: LocatedTool) -> dict[str, str]:
        env = child_env(tool.path, env=self._env, which=self._which)
        env["NO_COLOR"] = "1"
        return env

    async def _complete(
        self,
        *,
        system: str,
        user: str,
        model: str | None,
        effort: Effort | None,
        schema: dict[str, object] | None,
    ) -> tuple[str, Usage | None]:
        tool = self.locate()
        if tool is None:
            raise EngineUnavailable(f"{NOT_FOUND} {INSTALL_HINT}")
        async with self._semaphore:
            with isolated_workdir(prefix="obt-codex-") as workdir:
                schema_path: str | None = None
                if schema is not None:
                    path = Path(workdir) / "output-schema.json"
                    path.write_text(json.dumps(schema), encoding="utf-8")
                    schema_path = str(path)
                args = build_exec_args(
                    executable=tool.path,
                    workdir=str(workdir),
                    model=model,
                    effort=effort,
                    output_schema=schema_path,
                )
                try:
                    result = await run_cli(
                        args,
                        stdin=build_prompt(system, user),
                        timeout=self.timeout,
                        cwd=workdir,
                        env=self._child_env(tool),
                    )
                except CliNotFound as exc:
                    raise EngineUnavailable(f"{exc.message}. {INSTALL_HINT}") from exc
        return self._finish(result)

    def _finish(self, result: CliResult) -> tuple[str, Usage | None]:
        run = _parse_events(result.stdout_lines)
        if run.completed and run.message is not None and run.message.strip():
            return run.message, run.usage
        if run.completed and not run.errors:
            raise InvalidOutput(InvalidOutputReason.NO_OUTPUT, "the model returned no text")
        raise self._classify(run, result)

    def _classify(self, run: _Run, result: CliResult) -> EngineError:
        """Map a failed run (error events, exit status, stderr) to one of our errors."""
        text = " ".join([*run.errors, result.stderr]).strip()
        detail = text[:300] or "no details"
        if _RATE_LIMIT_RE.search(text):
            return RateLimited(
                f"Codex usage limit reached: {detail}", retry_after=retry_after_from_text(text)
            )
        if _AUTH_RE.search(text):
            return AuthRequired(f"The `codex` CLI is not signed in: {detail}", hint=LOGIN_HINT)
        if _OUTDATED_RE.search(text):
            return EngineUnavailable(
                f"The `codex` CLI rejected its arguments: {detail}. {UPDATE_HINT}"
            )
        if _MODEL_RE.search(text):
            return EngineError(f"Codex cannot use this model: {detail}. {MODEL_HINT}")
        if _UNAVAILABLE_RE.search(text) or not run.errors:
            return EngineUnavailable(
                f"The `codex` CLI failed (exit code {result.returncode}): {detail}"
            )
        return EngineError(f"The `codex` CLI reported an error: {detail}")
