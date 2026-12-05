"""Recipe hygiene (E15-2, ADR 0012): every install command is documented, quoted safely and
never elevated in the background."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from openbooktranslation.engines.install import recipes as recipes_module
from openbooktranslation.engines.install.recipes import (
    CHECKED_ON,
    ENGINE_DOCS,
    NODE,
    PREREQUISITES,
    RECIPES,
    InstallRecipe,
    all_recipes,
    command_text,
)
from openbooktranslation.engines.registry import list_engines

ALL = all_recipes()
ONE_LINER_SHELLS = {"bash", "powershell"}


@pytest.mark.parametrize("recipe", ALL, ids=lambda r: r.id)
def test_every_recipe_names_an_https_source_and_has_a_command(recipe: InstallRecipe) -> None:
    assert recipe.source_url.startswith("https://")
    assert recipe.argv
    assert all(recipe.argv)
    assert recipe.documented_command.strip()
    assert recipe.vendor.strip()


@pytest.mark.parametrize("recipe", ALL, ids=lambda r: r.id)
def test_recipe_ids_name_engine_os_and_method(recipe: InstallRecipe) -> None:
    assert recipe.id == f"{recipe.engine_id}.{recipe.os}.{recipe.method}"


def test_recipe_ids_are_unique() -> None:
    ids = [recipe.id for recipe in ALL]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("recipe", ALL, ids=lambda r: r.id)
def test_one_liners_only_run_through_bash_c_or_powershell_command(recipe: InstallRecipe) -> None:
    piped = any("|" in arg for arg in recipe.argv)
    if recipe.method == "script" or piped:
        assert recipe.argv[0] in ONE_LINER_SHELLS
        if recipe.argv[0] == "bash":
            assert recipe.argv[:2] == ("bash", "-c")
            assert len(recipe.argv) == 3
        else:
            assert recipe.argv[1] == "-NoProfile"
            assert recipe.argv[-2] == "-Command"
        # The one-liner is exactly the vendor's documented command.
        assert recipe.argv[-1] in recipe.documented_command
    else:
        # Package managers run as a plain argument list: no shell, no pipes.
        assert recipe.argv[0] == recipe.method
        assert recipe.documented_command == " ".join(recipe.argv)


@pytest.mark.parametrize("recipe", ALL, ids=lambda r: r.id)
def test_nothing_runs_sudo_in_the_background(recipe: InstallRecipe) -> None:
    if recipe.mode == "background":
        assert not any(re.search(r"\bsudo\b", arg) for arg in recipe.argv)


@pytest.mark.parametrize("recipe", ALL, ids=lambda r: r.id)
def test_one_liners_fetch_from_the_vendor_over_https(recipe: InstallRecipe) -> None:
    for url in re.findall(r"https?://\S+", " ".join(recipe.argv)):
        assert url.startswith("https://")


def test_requirements_match_the_command() -> None:
    for recipe in ALL:
        if recipe.method in ("npm", "brew", "winget"):
            assert recipe.method in recipe.requires
        if recipe.argv[0] == "bash":
            assert "curl" in recipe.requires
            assert "bash" in recipe.requires
        if recipe.argv[0] == "powershell":
            assert recipe.requires == ("powershell",)


def test_every_engine_with_a_tool_has_recipes_and_docs() -> None:
    engines = {info.id: info for info in list_engines()}
    for engine_id in ("claude-subscription", "codex-cli", "gemini-cli", "ollama"):
        assert engine_id in engines
        oses = {recipe.os for recipe in RECIPES[engine_id]}
        assert oses == {"linux", "macos", "windows"}, engine_id
        assert ENGINE_DOCS[engine_id].startswith("https://")
    assert "anthropic-api" not in RECIPES
    assert "fake" not in RECIPES
    for prerequisite in PREREQUISITES.values():
        assert prerequisite in RECIPES
        assert ENGINE_DOCS[prerequisite].startswith("https://")


def test_known_vendor_changes_are_respected() -> None:
    commands = [" ".join(recipe.argv) for recipe in ALL]
    # The Homebrew gemini-cli formula is deprecated (disable date 2026-12-18): npm only.
    assert not any("brew install gemini-cli" in command for command in commands)
    assert {recipe.method for recipe in RECIPES["gemini-cli"]} == {"npm"}
    # The Ollama scripts use sudo on Linux (and may on macOS): a terminal window.
    ollama = {recipe.os: recipe for recipe in RECIPES["ollama"]}
    assert ollama["linux"].mode == "terminal"
    assert ollama["macos"].mode == "terminal"
    assert ollama["windows"].mode == "background"
    # winget may ask to accept its source agreements: always a terminal.
    assert all(recipe.mode == "terminal" for recipe in ALL if recipe.method == "winget")
    assert RECIPES[NODE]


def test_the_check_date_is_recorded() -> None:
    assert CHECKED_ON == "2026-12-05"
    source = Path(recipes_module.__file__).read_text(encoding="utf-8")
    assert "Checked against the vendors' documentation on 2026-12-05" in source
    for recipe in ALL:
        assert recipe.source_url in source or recipe.source_url in ENGINE_DOCS.values()


def test_command_text_quotes_for_the_os() -> None:
    argv = ("bash", "-c", "curl -fsSL https://claude.ai/install.sh | bash")
    assert command_text(argv, windows=False) == (
        "bash -c 'curl -fsSL https://claude.ai/install.sh | bash'"
    )
    windows = ("powershell", "-NoProfile", "-Command", "irm https://claude.ai/install.ps1 | iex")
    assert command_text(windows, windows=True) == (
        'powershell -NoProfile -Command "irm https://claude.ai/install.ps1 | iex"'
    )
    recipe = RECIPES["claude-subscription"][0]
    assert recipe.command == command_text(recipe.argv, windows=recipe.os == "windows")
