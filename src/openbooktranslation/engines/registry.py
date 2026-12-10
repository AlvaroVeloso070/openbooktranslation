"""Engine id → factory, plus the metadata the UI shows (display name, setup hint).

Factories import their engine module lazily, so listing engines (``obt doctor``, the
``/api/engines`` route) does not load the vendor SDKs.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from openbooktranslation.engines.base import Engine, EngineCapabilities


class UnknownEngineError(LookupError):
    """Raised for an engine id that is not registered."""

    def __init__(self, engine_id: str, known: list[str]) -> None:
        super().__init__(f"Unknown engine {engine_id!r}; known engines: {', '.join(known)}")
        self.engine_id = engine_id


@dataclass(frozen=True)
class EngineInfo:
    """A registered engine."""

    id: str
    display_name: str
    subscription_based: bool
    setup_hint: str
    capabilities: EngineCapabilities
    factory: Callable[..., Engine]
    cli_name: str | None = None
    """The vendor command the engine runs (``claude``, ``codex``, ``gemini``); such engines
    accept a ``cli_path`` option (the ``engines.<id>.cli_path`` setting)."""

    def create(self, **options: Any) -> Engine:
        return self.factory(**options)


def _fake(**options: Any) -> Engine:
    from openbooktranslation.engines.fake import FakeEngine

    return FakeEngine(**options)


def _claude_subscription(**options: Any) -> Engine:
    from openbooktranslation.engines.claude_subscription import ClaudeSubscriptionEngine

    return ClaudeSubscriptionEngine(**options)


def _anthropic_api(**options: Any) -> Engine:
    from openbooktranslation.engines.anthropic_api import AnthropicApiEngine

    return AnthropicApiEngine(**options)


def _codex_cli(**options: Any) -> Engine:
    from openbooktranslation.engines.codex_cli import CodexCliEngine

    return CodexCliEngine(**options)


def _gemini_cli(**options: Any) -> Engine:
    from openbooktranslation.engines.gemini_cli import GeminiCliEngine

    return GeminiCliEngine(**options)


def _ollama(**options: Any) -> Engine:
    from openbooktranslation.engines.ollama import OllamaEngine

    return OllamaEngine(**options)


_ENGINES: dict[str, EngineInfo] = {
    info.id: info
    for info in (
        EngineInfo(
            id="claude-subscription",
            display_name="Claude (your subscription)",
            subscription_based=True,
            setup_hint=(
                "Install Claude Code so that `claude` is on your PATH, then run `claude` and "
                "`/login` with your Claude plan. OpenBookTranslation never sees your credentials."
            ),
            capabilities=EngineCapabilities(
                structured_output=False,
                reports_usage=True,
                supports_effort=True,
                subscription_based=True,
            ),
            factory=_claude_subscription,
            cli_name="claude",
        ),
        EngineInfo(
            id="anthropic-api",
            display_name="Anthropic API",
            subscription_based=False,
            setup_hint=(
                "Save your Anthropic API key in the settings (it is kept in your OS keychain, "
                "never in our files), set ANTHROPIC_API_KEY, or run `ant auth login`."
            ),
            capabilities=EngineCapabilities(
                structured_output=True,
                reports_usage=True,
                supports_effort=True,
                subscription_based=False,
            ),
            factory=_anthropic_api,
        ),
        EngineInfo(
            id="codex-cli",
            display_name="OpenAI Codex CLI (your ChatGPT plan)",
            subscription_based=True,
            setup_hint=(
                "Install the Codex CLI so that `codex` is on your PATH, then run `codex login` "
                "and sign in with your ChatGPT account. Set the model to `default` to use the "
                "Codex default. OpenBookTranslation never sees your credentials."
            ),
            capabilities=EngineCapabilities(
                structured_output=True,
                reports_usage=True,
                supports_effort=True,
                subscription_based=True,
            ),
            factory=_codex_cli,
            cli_name="codex",
        ),
        EngineInfo(
            id="gemini-cli",
            display_name="Gemini CLI",
            subscription_based=False,
            setup_hint=(
                "Install the Gemini CLI so that `gemini` is on your PATH, and set GEMINI_API_KEY "
                "(a paid Gemini API key) or sign in with a Gemini Code Assist Standard/Enterprise "
                "license. Google AI Pro/Ultra sign-ins no longer work with the Gemini CLI. Set "
                "the model to `auto` for the default. OpenBookTranslation never sees your "
                "credentials."
            ),
            capabilities=EngineCapabilities(
                structured_output=False,
                reports_usage=True,
                supports_effort=False,
                subscription_based=False,
            ),
            factory=_gemini_cli,
            cli_name="gemini",
        ),
        EngineInfo(
            id="ollama",
            display_name="Ollama (local models)",
            subscription_based=False,
            setup_hint=(
                "Install and start Ollama, pull a model (e.g. `ollama pull gemma4:e4b`) and set "
                "the engine's model to its name. Runs on your computer; set OLLAMA_HOST if Ollama "
                "does not listen on http://127.0.0.1:11434."
            ),
            capabilities=EngineCapabilities(
                structured_output=True,
                reports_usage=True,
                supports_effort=False,
                subscription_based=False,
                analysis_batch_tokens=6000,  # ollama.ANALYSIS_BATCH_TOKENS (not imported here)
                review_scope="all",
            ),
            factory=_ollama,
        ),
        EngineInfo(
            id="fake",
            display_name="Fake (testing)",
            subscription_based=False,
            setup_hint="No setup needed. Returns the source text; for tests and development.",
            capabilities=EngineCapabilities(
                structured_output=True,
                reports_usage=True,
                supports_effort=False,
                subscription_based=False,
            ),
            factory=_fake,
        ),
    )
}


def list_engines() -> list[EngineInfo]:
    """Every registered engine, in display order."""
    return list(_ENGINES.values())


def get_engine_info(engine_id: str) -> EngineInfo:
    """Metadata for ``engine_id``; raises :class:`UnknownEngineError`."""
    try:
        return _ENGINES[engine_id]
    except KeyError:
        raise UnknownEngineError(engine_id, list(_ENGINES)) from None


def create_engine(engine_id: str, **options: Any) -> Engine:
    """Build an engine by id, passing ``options`` to its constructor."""
    return get_engine_info(engine_id).create(**options)


class EngineRegistry:
    """A set of engines, injectable where the built-in registry would be used (the server).

    The default holds every built-in engine; tests pass their own :class:`EngineInfo` list.
    """

    def __init__(self, engines: Iterable[EngineInfo] | None = None) -> None:
        infos = list_engines() if engines is None else list(engines)
        self._engines = {info.id: info for info in infos}

    def list(self) -> list[EngineInfo]:
        """Every engine, in display order."""
        return list(self._engines.values())

    def get(self, engine_id: str) -> EngineInfo:
        """Metadata for ``engine_id``; raises :class:`UnknownEngineError`."""
        try:
            return self._engines[engine_id]
        except KeyError:
            raise UnknownEngineError(engine_id, list(self._engines)) from None

    def create(self, engine_id: str, **options: Any) -> Engine:
        return self.get(engine_id).create(**options)
