"""Engine setup under ``obt serve --engine-override fake`` (tests, demos; E15).

The end-to-end suite must walk the guided setup (install, sign in, download a model) without
installing or opening anything. In fake mode only, :class:`FakeSetup`:

- plans a harmless install recipe for each engine that has real recipes: the server's own
  Python prints a few lines and exits 0 (:func:`fake_recipe`);
- simulates the health of those engines: *not installed* until the fake install has run, then
  *needs sign-in* (Ollama: *no model*) until the fake sign-in (or model download), then *ok*;
- makes the sign-in open nothing (the route still answers with the command);
- downloads a model by yielding a few progress reports (:meth:`FakeSetup.pull`);
- answers the health of ``anthropic-api`` from whether a key is set (the environment or the
  keychain) without asking the API, so the first-run assistant's status cards make no network
  request in the end-to-end suite;
- says which engines look set up (``configured`` in ``GET /api/engines``) from the same
  simulated state, with the fake engine always set up.

None of this exists outside fake mode: :func:`~openbooktranslation.server.app.create_app`
builds a :class:`FakeSetup` only for ``engine_override == "fake"``, and the routes take the fake
paths only when it exists. The CLI never uses it.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator
from typing import Literal

from openbooktranslation.engines import credentials
from openbooktranslation.engines.base import EngineHealth, HealthStatus
from openbooktranslation.engines.install.plan import InstallPlan, os_name
from openbooktranslation.engines.install.recipes import RECIPES, InstallRecipe
from openbooktranslation.engines.ollama import MODEL_HINT, PullProgress

FakeStage = Literal["not_installed", "installed", "ready"]

FAKE_SOURCE_URL = "https://github.com/AlvaroVeloso070/openbooktranslation/blob/main/docs/testing.md"
FAKE_LINES = 5
FAKE_LINE_DELAY = 0.2
"""Seconds between the fake installer's lines (so the UI shows a live log)."""
FAKE_PULL_STEPS = 4
API_ENGINE = "anthropic-api"
FAKE_ENGINE = "fake"


def fake_installer_code(
    engine_id: str, lines: int = FAKE_LINES, delay: float = FAKE_LINE_DELAY
) -> str:
    """The Python code of the fake installer: it prints ``lines`` lines and exits 0."""
    return (
        "import sys, time\n"
        f"for i in range(1, {lines} + 1):\n"
        f"    print(f'[fake] installing {engine_id}: step {{i}} of {lines}', flush=True)\n"
        f"    time.sleep({delay})\n"
        "print('[fake] done (nothing was installed)', flush=True)\n"
    )


def fake_recipe(engine_id: str, tool: str, *, delay: float = FAKE_LINE_DELAY) -> InstallRecipe:
    """A harmless recipe for ``engine_id``: the server's own Python prints a few lines."""
    argv = (sys.executable, "-c", fake_installer_code(engine_id, delay=delay))
    return InstallRecipe(
        id=f"fake.{engine_id}",
        engine_id=engine_id,
        tool=tool,
        vendor="OpenBookTranslation (simulated)",
        os=os_name(sys.platform) or "linux",
        method="script",
        argv=argv,
        documented_command=f"# simulated install of {tool}",
        source_url=FAKE_SOURCE_URL,
        note="Fake mode: nothing is installed.",
    )


class FakeSetup:
    """The simulated setup state of the engines that have install recipes."""

    def __init__(self, *, line_delay: float = FAKE_LINE_DELAY, pull_delay: float = 0.2) -> None:
        self.line_delay = line_delay
        self.pull_delay = pull_delay
        self.stages: dict[str, FakeStage] = {
            engine_id: "not_installed" for engine_id in RECIPES if engine_id in _TOOLS
        }

    def simulates(self, engine_id: str) -> bool:
        return engine_id in self.stages

    def plan(self, engine_id: str) -> InstallPlan | None:
        """The fake plan for a simulated engine (``None``: not simulated)."""
        if not self.simulates(engine_id):
            return None
        return InstallPlan(
            engine_id=engine_id,
            status="recipe",
            recipe=fake_recipe(engine_id, _TOOLS[engine_id], delay=self.line_delay),
            message="Fake mode: a simulated installer runs; nothing is installed.",
        )

    def tool_path(self, engine_id: str) -> str | None:
        """Where the simulated tool "is" once installed."""
        if self.stages.get(engine_id, "not_installed") == "not_installed":
            return None
        return f"/fake/bin/{_TOOLS[engine_id]}"

    def installed(self, engine_id: str) -> None:
        if self.stages.get(engine_id) == "not_installed":
            self.stages[engine_id] = "installed"

    def signed_in(self, engine_id: str) -> None:
        if self.stages.get(engine_id) == "installed":
            self.stages[engine_id] = "ready"

    def configured(self, engine_id: str) -> bool | None:
        """Whether the engine looks set up in the simulation, for ``GET /api/engines``
        (``None``: the engine is not simulated). Tools count once the fake install ran; the
        API engine when a key is set; the fake engine always."""
        if engine_id == FAKE_ENGINE:
            return True
        if engine_id == API_ENGINE:
            return credentials.has_api_key(engine_id)
        stage = self.stages.get(engine_id)
        if stage is None:
            return None
        return stage != "not_installed"

    def health(self, engine_id: str) -> EngineHealth | None:
        """The simulated health (``None``: the engine is not simulated)."""
        if engine_id == API_ENGINE:
            has_key = credentials.environment_has_key(engine_id)
            if not has_key and credentials.load_api_key(engine_id) is None:
                return EngineHealth(
                    status=HealthStatus.AUTH_REQUIRED,
                    message="Fake mode: no Anthropic API key is set.",
                    hint="Save a key in the field above (the fake mode does not check it).",
                )
            return EngineHealth.ok("Fake mode: a key is set (it was not checked).")
        stage = self.stages.get(engine_id)
        if stage is None:
            return None
        tool = _TOOLS[engine_id]
        if stage == "not_installed":
            return EngineHealth(
                status=HealthStatus.NOT_INSTALLED,
                message=f"Fake mode: `{tool}` is not installed.",
                hint="Install it from the app (simulated).",
            )
        if stage == "installed":
            if engine_id == "ollama":
                return EngineHealth(
                    status=HealthStatus.ERROR,
                    message="Fake mode: Ollama is running, but no model is installed.",
                    hint=MODEL_HINT,
                )
            return EngineHealth(
                status=HealthStatus.AUTH_REQUIRED,
                message=f"Fake mode: `{tool}` is not signed in.",
                hint="Sign in from the app (simulated).",
            )
        return EngineHealth.ok(f"Fake mode: `{tool}` is ready.")

    async def pull(self, name: str) -> AsyncIterator[PullProgress]:
        """A simulated model download."""
        total = 1000
        yield PullProgress(status="pulling manifest")
        for step in range(1, FAKE_PULL_STEPS + 1):
            await asyncio.sleep(self.pull_delay)
            completed = total * step // FAKE_PULL_STEPS
            yield PullProgress(
                status=f"pulling {name}", digest="sha256:fake", total=total, completed=completed
            )
        yield PullProgress(status="success")
        self.signed_in("ollama")


_TOOLS: dict[str, str] = {
    "claude-subscription": "claude",
    "codex-cli": "codex",
    "gemini-cli": "gemini",
    "ollama": "ollama",
}
