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
        ),
        EngineInfo(
            id="anthropic-api",
            display_name="Anthropic API",
            subscription_based=False,
            setup_hint=(
                "Run `ant auth login`, or set ANTHROPIC_API_KEY. The official SDK finds the "
                "credentials itself; OpenBookTranslation stores nothing."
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
