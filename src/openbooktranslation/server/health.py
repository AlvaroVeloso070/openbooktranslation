"""Engine health checks for the API, cached and only run on demand.

``claude-subscription``'s ``health()`` spends one tiny turn of the user's plan, so the server
never polls: a check runs only when ``GET /api/engines/{id}/health`` is called, its result is
cached for :data:`DEFAULT_TTL` seconds, and concurrent requests share one check.

:meth:`HealthCache.configured` is the cheap answer that ``GET /api/engines`` gives for every
engine: whether it looks set up, without a health check (``SetupAware`` in ``engines/base.py``).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from openbooktranslation.engines.base import EngineHealth, HealthStatus, engine_configured
from openbooktranslation.engines.registry import EngineRegistry

logger = logging.getLogger(__name__)

DEFAULT_TTL = 30.0
DEFAULT_TIMEOUT = 120.0


@dataclass(frozen=True)
class HealthResult:
    engine: str
    health: EngineHealth
    hint: str | None
    checked_at: datetime
    cached: bool


class HealthCache:
    def __init__(
        self,
        registry: EngineRegistry,
        *,
        ttl: float = DEFAULT_TTL,
        timeout: float = DEFAULT_TIMEOUT,
        monotonic: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        engine_options: Callable[[str], Mapping[str, Any]] | None = None,
        override: Callable[[str], EngineHealth | None] | None = None,
        configured_override: Callable[[str], bool | None] | None = None,
    ) -> None:
        """``engine_options(engine_id)``: options for building the engine (its ``cli_path``
        setting), asked at every check. ``override(engine_id)``: a health to report instead of
        probing the engine (the simulated setup of ``--engine-override fake``), or ``None``;
        ``configured_override(engine_id)`` likewise for :meth:`configured`."""
        self.registry = registry
        self.engine_options = engine_options
        self.override = override
        self.configured_override = configured_override
        self.ttl = ttl
        self.timeout = timeout
        self._monotonic = monotonic
        self._now = now
        self._results: dict[str, tuple[float, HealthResult]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def check(self, engine_id: str, *, fresh: bool = False) -> HealthResult:
        """The engine's health, from the cache when it is younger than the TTL. With ``fresh``
        only a probe that ended after the call counts (one that ran while it waited for the
        lock), so concurrent checks of one engine still share one probe.

        Raises :class:`~openbooktranslation.engines.registry.UnknownEngineError`.
        """
        info = self.registry.get(engine_id)
        lock = self._locks.setdefault(engine_id, asyncio.Lock())
        asked = self._monotonic()
        async with lock:
            cached = self._results.get(engine_id)
            # A fresh check still takes the result of a probe that ended while it waited.
            if cached is not None and (
                cached[0] > asked if fresh else self._monotonic() - cached[0] < self.ttl
            ):
                return HealthResult(
                    engine=engine_id,
                    health=cached[1].health,
                    hint=cached[1].hint,
                    checked_at=cached[1].checked_at,
                    cached=True,
                )
            health = await self._probe(engine_id)
            hint = None
            if health.status is not HealthStatus.OK:
                hint = health.hint or info.setup_hint
            result = HealthResult(
                engine=engine_id, health=health, hint=hint, checked_at=self._now(), cached=False
            )
            self._results[engine_id] = (self._monotonic(), result)
            return result

    def configured(self, engine_id: str) -> bool | None:
        """Whether the engine looks set up, without a health check: its tool is found, its
        API key is available, ... (``None``: it cannot tell). Blocking but quick (file checks,
        the OS keychain): call it from a worker thread. Never cached, so an install, a new
        ``cli_path`` or a saved key shows at once.

        Raises :class:`~openbooktranslation.engines.registry.UnknownEngineError`.
        """
        self.registry.get(engine_id)
        if self.configured_override is not None:
            simulated = self.configured_override(engine_id)
            if simulated is not None:
                return simulated
        try:
            options: Mapping[str, Any] = (
                {} if self.engine_options is None else self.engine_options(engine_id)
            )
            return engine_configured(self.registry.create(engine_id, **options))
        except Exception as exc:
            logger.debug("could not tell whether %s is set up: %s", engine_id, type(exc).__name__)
            return None

    def invalidate(self, engine_id: str) -> None:
        """Forget the cached result (the engine's credentials or tool location changed, or its
        tool was just installed or signed in)."""
        self._results.pop(engine_id, None)

    async def _probe(self, engine_id: str) -> EngineHealth:
        if self.override is not None:
            simulated = self.override(engine_id)
            if simulated is not None:
                return simulated
        try:
            options: Mapping[str, Any] = (
                {} if self.engine_options is None else self.engine_options(engine_id)
            )
            engine = self.registry.create(engine_id, **options)
            return await asyncio.wait_for(engine.health(), self.timeout)
        except TimeoutError:
            return EngineHealth(status=HealthStatus.ERROR, message="health check timed out")
        except Exception as exc:
            return EngineHealth(status=HealthStatus.ERROR, message=f"{type(exc).__name__}: {exc}")
