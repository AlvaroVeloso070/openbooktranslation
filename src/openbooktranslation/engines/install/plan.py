"""Which install recipe applies on this computer (pure).

:func:`plan_install` takes the engine, the platform and a ``which`` function and returns an
:class:`InstallPlan`:

- ``recipe``: the first recipe of the engine whose requirements all exist;
- ``recipe`` with ``next_recipe``: a prerequisite comes first (Node.js before the Gemini CLI);
  after it, plan again;
- ``manual``: nothing applies (no ``brew`` on macOS, Node.js missing on Linux, an unknown OS):
  the plan names the documentation page instead;
- ``not_needed``: the engine has nothing to install (``anthropic-api``, ``fake``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from openbooktranslation.engines.install.recipes import (
    ENGINE_DOCS,
    PREREQUISITE_NAMES,
    PREREQUISITES,
    RECIPES,
    InstallRecipe,
    OsName,
)
from openbooktranslation.engines.locate import find_cli

Which = Callable[[str], str | None]
PlanStatus = Literal["recipe", "manual", "not_needed"]


class InstallPlan(BaseModel):
    """What installing an engine's tool takes on this computer."""

    model_config = ConfigDict(frozen=True)

    engine_id: str
    status: PlanStatus
    recipe: InstallRecipe | None = None
    """The recipe to run (``status == "recipe"``)."""
    next_recipe: InstallRecipe | None = None
    """When ``recipe`` installs a prerequisite: the engine's own recipe, which runs after it
    (plan again once the prerequisite is installed)."""
    manual_url: str | None = None
    """Where the vendor documents a manual install (``manual``; also set with a recipe)."""
    message: str
    """One sentence for the user."""


def os_name(platform: str) -> OsName | None:
    """``linux``, ``macos`` or ``windows`` for a ``sys.platform`` value (``None``: other)."""
    if platform.startswith("linux"):
        return "linux"
    if platform == "darwin":
        return "macos"
    if platform == "win32":
        return "windows"
    return None


def _missing(recipe: InstallRecipe, which: Which) -> list[str]:
    return [name for name in recipe.requires if which(name) is None]


def plan_install(
    engine_id: str,
    platform: str,
    which: Which,
    *,
    recipes: Mapping[str, Sequence[InstallRecipe]] = RECIPES,
) -> InstallPlan:
    """The install plan for ``engine_id`` on ``platform`` (a ``sys.platform`` value).

    ``which(name)`` answers whether a required command exists (its path, or ``None``); it is
    the only thing consulted, so the function is pure for a pure ``which``.
    """
    if engine_id not in recipes:
        return InstallPlan(
            engine_id=engine_id, status="not_needed", message="There is nothing to install."
        )
    docs = ENGINE_DOCS.get(engine_id)
    system = os_name(platform)
    candidates = [r for r in recipes[engine_id] if r.os == system]
    for recipe in candidates:
        if not _missing(recipe, which):
            return InstallPlan(
                engine_id=engine_id,
                status="recipe",
                recipe=recipe,
                manual_url=docs,
                message=f"Installs {recipe.tool} with the {recipe.vendor} installer.",
            )
    for recipe in candidates:
        for requirement in _missing(recipe, which):
            prerequisite = PREREQUISITES.get(requirement)
            if prerequisite is None:
                continue
            for first in recipes.get(prerequisite, ()):
                if first.os == system and not _missing(first, which):
                    name = PREREQUISITE_NAMES.get(prerequisite, prerequisite)
                    return InstallPlan(
                        engine_id=engine_id,
                        status="recipe",
                        recipe=first,
                        next_recipe=recipe,
                        manual_url=docs,
                        message=f"{name} is needed first; then {recipe.tool} can be installed.",
                    )
    url, message = _manual(engine_id, candidates, which)
    return InstallPlan(engine_id=engine_id, status="manual", manual_url=url, message=message)


def _manual(
    engine_id: str, candidates: list[InstallRecipe], which: Which
) -> tuple[str | None, str]:
    """The ``manual`` answer: where to read, and why nothing can run here."""
    docs = ENGINE_DOCS.get(engine_id)
    if not candidates:
        return docs, "There is no automatic install for this system; follow the vendor's guide."
    missing = [_missing(recipe, which) for recipe in candidates]
    only_prerequisites = all(names and set(names) <= PREREQUISITES.keys() for names in missing)
    if only_prerequisites:
        requirement = missing[0][0]
        prerequisite = PREREQUISITES[requirement]
        label = PREREQUISITE_NAMES.get(prerequisite, prerequisite)
        return ENGINE_DOCS.get(prerequisite, docs), (
            f"Install {label} first (it provides `{requirement}`), then install from the app again."
        )
    needed = " or ".join(f"`{name}`" for name in sorted({n for names in missing for n in names}))
    return docs, f"Automatic install needs {needed}; follow the vendor's guide instead."


def tool_which(
    override: Callable[[str], str | None] | None = None,
) -> Which:
    """A ``which`` that also finds tools in the standard install folders
    (:func:`~openbooktranslation.engines.locate.find_cli`), as the runner will."""

    def which(name: str) -> str | None:
        tool = find_cli(name, which=override)
        return None if tool is None else tool.path

    return which
