"""``claude-subscription``: the user's own Claude plan, through the official ``claude-agent-sdk``.

The SDK runs the user's installed, unmodified ``claude`` binary, which authenticates on its
own (the user runs ``claude`` and ``/login`` once). This module never reads, stores, logs or
forwards credentials, never inspects token environment variables and never reads anything
under ``~/.claude`` (ADR 0002); locating the CLI only checks whether the legacy binary
``~/.claude/local/claude`` exists (``engines/locate.py``, ADR 0012).

Every call is configured as a pure text completion (see :func:`build_options`): no tools, a
single turn, our own system prompt, an isolated temporary working directory, and none of the
user's settings, CLAUDE.md memory, skills, plugins or MCP servers.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import tempfile
import time
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKError,
    CLINotFoundError,
    Message,
    ProcessError,
    RateLimitEvent,
    ResultError,
    ResultMessage,
    TextBlock,
    query,
)
from pydantic import BaseModel

from openbooktranslation import __version__
from openbooktranslation.engines.base import (
    DEFAULT_CLAUDE_MODEL,
    Effort,
    EngineCapabilities,
    EngineHealth,
    HealthStatus,
    TranslationRequest,
    TranslationResult,
    Usage,
    render_user_message,
)
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.locate import LocatedTool, child_env, find_cli, path_key
from openbooktranslation.engines.output import parse_json_output, parse_translation_output

logger = logging.getLogger(__name__)

CLAUDE_CLI = "claude"
LOGIN_HINT = "Run `claude` in a terminal, then `/login`, and sign in with your Claude plan."
INSTALL_HINT = (
    "Install Claude Code (https://code.claude.com/docs/en/setup), then run `claude` and "
    "`/login`. If `claude` is installed outside your PATH and the standard install folders, "
    "set its location in Settings → Engines."
)
NOT_FOUND = "The `claude` command was not found on PATH or in the standard install folders."
PROBE_MODEL = "claude-haiku-5-5"
PROBE_SYSTEM = "You are a health check. Reply with the single word OK."

# Environment for the CLI subprocess. These only switch features *off*; nothing here reads or
# carries credentials. Names are documented Claude Code environment variables.
ISOLATION_ENV: dict[str, str] = {
    # no CLAUDE.md files (user, project or nested) are loaded into the prompt
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    # no auto memory is read or written
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    # no telemetry, error reporting, auto-update checks or other non-essential traffic
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
}
# Extra CLI flags (``ClaudeAgentOptions.extra_args``; ``None`` = boolean flag).
ISOLATION_FLAGS: dict[str, str | None] = {
    # book text is not written to session transcripts on disk
    "no-session-persistence": None,
    # a block that starts with "/" is text, never a slash command
    "disable-slash-commands": None,
}

_USAGE_LIMIT_EPOCH_RE = re.compile(r"limit reached\|(\d{9,})", re.IGNORECASE)
_RATE_LIMIT_TEXT_RE = re.compile(
    r"usage limit|rate limit|hit your limit|limit reached|too many requests|\b429\b", re.IGNORECASE
)
_AUTH_TEXT_RE = re.compile(
    r"/login|not logged in|log ?in again|authenticat|invalid api key|oauth token|"
    r"unauthori[sz]ed|\b401\b",
    re.IGNORECASE,
)


class QueryFn(Protocol):
    """The shape of ``claude_agent_sdk.query`` (injectable for tests)."""

    def __call__(self, *, prompt: str, options: ClaudeAgentOptions) -> AsyncIterator[Message]: ...


def _default_query(*, prompt: str, options: ClaudeAgentOptions) -> AsyncIterator[Message]:
    return query(prompt=prompt, options=options)


def build_options(
    *,
    system: str,
    model: str,
    effort: Effort | None,
    cwd: str,
    cli_path: str,
    path_env: Mapping[str, str] | None = None,
) -> ClaudeAgentOptions:
    """Build the ``ClaudeAgentOptions`` for one isolated, single-turn, tool-less call.

    Option names are those of ``claude_agent_sdk.ClaudeAgentOptions`` (claude-agent-sdk
    0.2.x; https://code.claude.com/docs/en/agent-sdk/python):

    - ``tools=[]``: disables every built-in tool (CLI ``--tools ""``); ``allowed_tools=[]``
      and ``permission_mode="dontAsk"`` deny anything not pre-approved, as a second fence.
    - ``max_turns=1``: a single turn.
    - ``system_prompt=<str>``: our own system prompt replaces Claude Code's.
    - ``model`` / ``effort``: the requested model and effort level.
    - ``cwd``: an isolated, empty temporary directory.
    - ``setting_sources=[]``: no user, project or local settings files (SDK isolation mode),
      hence no project CLAUDE.md, hooks or permission rules.
    - ``skills=[]``: no skills listed; ``plugins=[]``: no plugins.
    - ``mcp_servers={}`` + ``strict_mcp_config=True``: no MCP servers from any config.
    - ``verbatim_prompts=True``: the prompt is delivered as written (no ``@path`` file
      expansion of book text, no per-turn context attachments).
    - ``cli_path``: the user's installed ``claude`` binary (found by ``engines/locate.py``),
      rather than the copy bundled in the SDK wheel.
    - ``env`` / ``extra_args``: see :data:`ISOLATION_ENV` and :data:`ISOLATION_FLAGS`;
      ``path_env`` (the ``PATH`` from :func:`~openbooktranslation.engines.locate.child_env`)
      is added to ``env``.
    - ``client_app``: identifies OpenBookTranslation in the User-Agent, nothing else.
    """
    return ClaudeAgentOptions(
        tools=[],
        allowed_tools=[],
        permission_mode="dontAsk",
        max_turns=1,
        system_prompt=system,
        model=model,
        effort=effort,
        cwd=cwd,
        setting_sources=[],
        skills=[],
        plugins=[],
        mcp_servers={},
        strict_mcp_config=True,
        verbatim_prompts=True,
        cli_path=cli_path,
        env={**(path_env or {}), **ISOLATION_ENV},
        extra_args=dict(ISOLATION_FLAGS),
        client_app=f"openbooktranslation/{__version__}",
    )


@dataclass
class _RunState:
    """What one CLI run reported, gathered from the message stream."""

    texts: list[str] = field(default_factory=list[str])
    assistant_error: str | None = None
    rate_limit_resets_at: float | None = None
    model: str | None = None
    result: ResultMessage | None = None


@dataclass(frozen=True)
class _Completion:
    text: str
    usage: Usage | None
    model: str | None


class ClaudeSubscriptionEngine:
    """Translate with the user's Claude subscription via ``claude-agent-sdk``."""

    id: ClassVar[str] = "claude-subscription"
    capabilities: ClassVar[EngineCapabilities] = EngineCapabilities(
        structured_output=False,
        reports_usage=True,
        supports_effort=True,
        subscription_based=True,
    )

    def __init__(
        self,
        *,
        concurrency: int = 1,
        default_model: str = DEFAULT_CLAUDE_MODEL,
        probe_model: str = PROBE_MODEL,
        query_fn: QueryFn | None = None,
        cli_path: str | None = None,
        which: Callable[[str], str | None] = shutil.which,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self.concurrency = concurrency
        self.default_model = default_model
        self.probe_model = probe_model
        self._query: QueryFn = query_fn or _default_query
        self.cli_path = cli_path
        """The ``cli_path`` setting: where the user says ``claude`` is (``None``: look)."""
        self._which = which
        self._clock = clock
        self._semaphore = asyncio.Semaphore(concurrency)

    # ---------------------------------------------------------------- protocol

    def locate(self) -> LocatedTool | None:
        """Where the ``claude`` command is (``engines/locate.py``), or ``None``."""
        return find_cli(CLAUDE_CLI, self.cli_path, which=self._which)

    def configured(self) -> bool:
        """Whether ``claude`` is found (its sign-in is only known to :meth:`health`)."""
        return self.locate() is not None

    async def health(self) -> EngineHealth:
        if self.locate() is None:
            return EngineHealth(
                status=HealthStatus.NOT_INSTALLED, message=NOT_FOUND, hint=INSTALL_HINT
            )
        try:
            await self._complete(
                system=PROBE_SYSTEM, prompt="Health check.", model=self.probe_model, effort="low"
            )
        except AuthRequired as exc:
            return EngineHealth(
                status=HealthStatus.AUTH_REQUIRED, message=exc.message, hint=LOGIN_HINT
            )
        except RateLimited as exc:
            when = "" if exc.retry_after is None else f" (resets in {exc.retry_after:.0f} s)"
            return EngineHealth(
                status=HealthStatus.ERROR,
                message=f"Signed in, but the usage limit is reached{when}.",
            )
        except EngineError as exc:
            return EngineHealth(status=HealthStatus.ERROR, message=exc.message)
        return EngineHealth.ok("Signed in with the `claude` CLI.")

    async def translate(self, req: TranslationRequest) -> TranslationResult:
        completion = await self._complete(
            system=req.system,
            prompt=render_user_message(req),
            model=req.model,
            effort=req.effort,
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
            system=system, prompt=user, model=model or self.default_model, effort=effort
        )
        return parse_json_output(completion.text, schema)

    # ---------------------------------------------------------------- internals

    async def _complete(
        self, *, system: str, prompt: str, model: str, effort: Effort | None
    ) -> _Completion:
        tool = self.locate()
        if tool is None:
            raise EngineUnavailable(f"{NOT_FOUND} {INSTALL_HINT}")
        # Only PATH is passed on: the SDK starts `claude` with our environment plus `env`.
        env = child_env(tool.path, which=self._which)
        key = path_key(env)
        async with self._semaphore:
            # Best-effort removal: on Windows the `claude` process can still hold its working
            # folder for a moment after the SDK closed it; that must not hide the result.
            with tempfile.TemporaryDirectory(
                prefix="obt-claude-", ignore_cleanup_errors=True
            ) as cwd:
                options = build_options(
                    system=system,
                    model=model,
                    effort=effort,
                    cwd=cwd,
                    cli_path=tool.path,
                    path_env={key: env[key]},
                )
                state = await self._run(prompt, options)
        return self._finish(state)

    async def _run(self, prompt: str, options: ClaudeAgentOptions) -> _RunState:
        state = _RunState()
        stream = self._query(prompt=prompt, options=options)
        try:
            async for message in stream:
                self._observe(state, message)
        except ClaudeSDKError as exc:
            raise self._map_sdk_exception(exc, state) from exc
        finally:
            # Closing the SDK's generator closes the transport, which terminates the CLI
            # process. This also runs on cancellation (asyncio.CancelledError), so no orphan
            # `claude` process is left behind.
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                await aclose()
        return state

    def _observe(self, state: _RunState, message: Message) -> None:
        if isinstance(message, AssistantMessage):
            if message.parent_tool_use_id is None:
                state.model = message.model or state.model
                state.texts.extend(
                    block.text for block in message.content if isinstance(block, TextBlock)
                )
            if message.error is not None:
                state.assistant_error = message.error
        elif isinstance(message, RateLimitEvent):
            info = message.rate_limit_info
            if info.status == "rejected":
                resets_at = info.resets_at or info.overage_resets_at
                state.rate_limit_resets_at = float(resets_at) if resets_at else None
        elif isinstance(message, ResultMessage):
            state.result = message

    def _finish(self, state: _RunState) -> _Completion:
        result = state.result
        if result is None:
            raise EngineUnavailable("The `claude` CLI ended without a result.")
        if result.is_error or state.assistant_error is not None:
            raise self._classify(
                assistant_error=state.assistant_error,
                api_status=result.api_error_status,
                subtype=result.subtype,
                text=" ".join([result.result or "", *(result.errors or [])]).strip(),
                resets_at=state.rate_limit_resets_at,
            )
        text = result.result if isinstance(result.result, str) else "".join(state.texts)
        if not text.strip():
            raise InvalidOutput(InvalidOutputReason.NO_OUTPUT, "the model returned no text")
        return _Completion(text=text, usage=_usage(result), model=state.model)

    def _map_sdk_exception(self, exc: ClaudeSDKError, state: _RunState) -> EngineError:
        if isinstance(exc, CLINotFoundError):
            return EngineUnavailable(f"The `claude` CLI could not be started. {INSTALL_HINT}")
        if isinstance(exc, ResultError):
            return self._classify(
                assistant_error=state.assistant_error,
                api_status=exc.api_error_status,
                subtype=exc.subtype,
                text=" ".join([exc.result or "", *exc.errors]).strip(),
                resets_at=state.rate_limit_resets_at,
            )
        if isinstance(exc, ProcessError):
            stderr = exc.stderr or ""
            if state.assistant_error is not None or state.rate_limit_resets_at is not None:
                return self._classify(
                    assistant_error=state.assistant_error,
                    api_status=None,
                    subtype=None,
                    text=stderr,
                    resets_at=state.rate_limit_resets_at,
                )
            if _AUTH_TEXT_RE.search(stderr):
                return AuthRequired("The `claude` CLI is not signed in.", hint=LOGIN_HINT)
            return EngineUnavailable(f"The `claude` CLI failed (exit code {exc.exit_code}).")
        return EngineUnavailable(f"Could not talk to the `claude` CLI: {type(exc).__name__}")

    def _classify(
        self,
        *,
        assistant_error: str | None,
        api_status: int | None,
        subtype: str | None,
        text: str,
        resets_at: float | None,
    ) -> EngineError:
        """Map what the CLI reported about a failed run to one of our errors."""
        detail = text[:300] or "no details"
        if (
            assistant_error == "rate_limit"
            or api_status == 429
            or resets_at is not None
            or _RATE_LIMIT_TEXT_RE.search(text)
        ):
            return RateLimited(
                f"Claude usage limit reached: {detail}",
                retry_after=self._retry_after(resets_at, text),
            )
        if (
            assistant_error == "authentication_failed"
            or api_status in (401, 403)
            or _AUTH_TEXT_RE.search(text)
        ):
            return AuthRequired(f"The `claude` CLI is not signed in: {detail}", hint=LOGIN_HINT)
        if assistant_error == "server_error" or (api_status is not None and api_status >= 500):
            return EngineUnavailable(f"Claude is unavailable right now: {detail}")
        if subtype == "error_max_turns":
            return InvalidOutput(
                InvalidOutputReason.NO_OUTPUT, "the model tried to use tools instead of answering"
            )
        return EngineError(f"The `claude` CLI reported an error: {detail}")

    def _retry_after(self, resets_at: float | None, text: str) -> float | None:
        if resets_at is None:
            match = _USAGE_LIMIT_EPOCH_RE.search(text)
            if match is None:
                return None
            resets_at = float(match.group(1))
        return max(0.0, resets_at - self._clock())


def _int(value: Any) -> int:
    return value if isinstance(value, int) else 0


def _usage(result: ResultMessage) -> Usage | None:
    usage = result.usage
    if usage is None:
        return None
    cost = result.total_cost_usd
    return Usage(
        input_tokens=_int(usage.get("input_tokens")),
        output_tokens=_int(usage.get("output_tokens")),
        cache_read_tokens=_int(usage.get("cache_read_input_tokens")),
        cache_write_tokens=_int(usage.get("cache_creation_input_tokens")),
        cost_usd=float(cost) if isinstance(cost, int | float) else None,
    )
