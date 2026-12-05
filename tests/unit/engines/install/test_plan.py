"""``plan_install`` for every engine x OS x prerequisite combination (E15-2)."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pytest

from openbooktranslation.engines.install.plan import (
    InstallPlan,
    Which,
    os_name,
    plan_install,
    tool_which,
)
from openbooktranslation.engines.install.recipes import CODEX_DOCS, NODE_DOCS, OLLAMA_DOCS

PLATFORMS = {"linux": "linux", "macos": "darwin", "windows": "win32"}


def which_of(*names: str) -> Which:
    present = set(names)

    def which(name: str) -> str | None:
        return f"/bin/{name}" if name in present else None

    return which


def plan(engine_id: str, os: str, tools: Iterable[str]) -> InstallPlan:
    return plan_install(engine_id, PLATFORMS[os], which_of(*tools))


POSIX_BASE = ("bash", "curl")

# (engine, os, tools present) -> expected recipe id, or "manual"
MATRIX: list[tuple[str, str, tuple[str, ...], str]] = [
    # Claude: the vendor script, else Homebrew/WinGet.
    ("claude-subscription", "linux", POSIX_BASE, "claude-subscription.linux.script"),
    ("claude-subscription", "linux", ("bash",), "manual"),
    ("claude-subscription", "macos", (*POSIX_BASE, "brew"), "claude-subscription.macos.script"),
    ("claude-subscription", "macos", ("bash", "brew"), "claude-subscription.macos.brew"),
    ("claude-subscription", "macos", (), "manual"),
    (
        "claude-subscription",
        "windows",
        ("powershell", "winget"),
        "claude-subscription.windows.script",
    ),
    ("claude-subscription", "windows", ("winget",), "claude-subscription.windows.winget"),
    ("claude-subscription", "windows", (), "manual"),
    # Codex: the vendor script, else Homebrew (macOS) or npm.
    ("codex-cli", "linux", POSIX_BASE, "codex-cli.linux.script"),
    ("codex-cli", "linux", ("npm",), "codex-cli.linux.npm"),
    ("codex-cli", "linux", (), "manual"),
    ("codex-cli", "macos", (*POSIX_BASE, "brew", "npm"), "codex-cli.macos.script"),
    ("codex-cli", "macos", ("brew", "npm"), "codex-cli.macos.brew"),
    ("codex-cli", "macos", ("npm",), "codex-cli.macos.npm"),
    ("codex-cli", "windows", ("powershell", "npm"), "codex-cli.windows.script"),
    ("codex-cli", "windows", ("npm",), "codex-cli.windows.npm"),
    ("codex-cli", "windows", (), "manual"),
    # Gemini: npm only, with Node.js as the prerequisite.
    ("gemini-cli", "linux", ("npm",), "gemini-cli.linux.npm"),
    ("gemini-cli", "linux", POSIX_BASE, "manual"),
    ("gemini-cli", "macos", ("npm", "brew"), "gemini-cli.macos.npm"),
    ("gemini-cli", "macos", ("brew",), "node.macos.brew"),
    ("gemini-cli", "macos", POSIX_BASE, "manual"),
    ("gemini-cli", "windows", ("npm", "winget"), "gemini-cli.windows.npm"),
    ("gemini-cli", "windows", ("winget", "powershell"), "node.windows.winget"),
    ("gemini-cli", "windows", ("powershell",), "manual"),
    # Ollama: the vendor scripts.
    ("ollama", "linux", POSIX_BASE, "ollama.linux.script"),
    ("ollama", "linux", ("bash",), "manual"),
    ("ollama", "macos", POSIX_BASE, "ollama.macos.script"),
    ("ollama", "macos", ("brew",), "manual"),
    ("ollama", "windows", ("powershell",), "ollama.windows.script"),
    ("ollama", "windows", ("winget",), "manual"),
]


@pytest.mark.parametrize(("engine", "os", "tools", "expected"), MATRIX)
def test_plan_matrix(engine: str, os: str, tools: tuple[str, ...], expected: str) -> None:
    result = plan(engine, os, tools)

    assert result.engine_id == engine
    if expected == "manual":
        assert result.status == "manual"
        assert result.recipe is None
        assert result.manual_url is not None
        assert result.manual_url.startswith("https://")
    else:
        assert result.status == "recipe"
        assert result.recipe is not None
        assert result.recipe.id == expected
        assert result.recipe.os == os


def test_a_prerequisite_comes_first_with_the_engine_recipe_next() -> None:
    result = plan("gemini-cli", "macos", ["brew"])

    assert result.recipe is not None
    assert result.recipe.tool == "node"
    assert result.next_recipe is not None
    assert result.next_recipe.id == "gemini-cli.macos.npm"
    assert "Node.js is needed first" in result.message


def test_codex_on_windows_installs_node_first_when_only_winget_helps() -> None:
    result = plan("codex-cli", "windows", ["winget"])

    assert result.recipe is not None
    assert result.recipe.id == "node.windows.winget"
    assert result.next_recipe is not None
    assert result.next_recipe.id == "codex-cli.windows.npm"


def test_manual_points_to_node_when_only_node_is_missing() -> None:
    result = plan("gemini-cli", "linux", POSIX_BASE)

    assert result.manual_url == NODE_DOCS
    assert "Install Node.js first" in result.message
    assert "`npm`" in result.message


def test_manual_names_what_is_missing_and_the_vendor_docs() -> None:
    codex = plan("codex-cli", "linux", [])
    ollama = plan("ollama", "linux", ["bash"])

    assert codex.manual_url == CODEX_DOCS
    assert "`bash` or `curl` or `npm`" in codex.message
    assert ollama.manual_url == OLLAMA_DOCS
    assert "`curl`" in ollama.message


@pytest.mark.parametrize("engine", ["anthropic-api", "fake", "unknown-engine"])
def test_engines_without_a_tool_need_nothing(engine: str) -> None:
    result = plan(engine, "linux", POSIX_BASE)

    assert result.status == "not_needed"
    assert result.recipe is None


def test_an_unknown_os_gets_the_manual_answer() -> None:
    result = plan_install("claude-subscription", "freebsd14", which_of(*POSIX_BASE))

    assert result.status == "manual"
    assert "no automatic install for this system" in result.message


def test_plan_is_pure_for_a_pure_which() -> None:
    calls: list[str] = []

    def which(name: str) -> str | None:
        calls.append(name)
        return None

    first = plan_install("claude-subscription", "linux", which)
    second = plan_install("claude-subscription", "linux", which)

    assert first == second
    assert set(calls) == {"bash", "curl"}


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ("linux", "linux"),
        ("linux2", "linux"),
        ("darwin", "macos"),
        ("win32", "windows"),
        ("cygwin", None),
    ],
)
def test_os_name(platform: str, expected: str | None) -> None:
    assert os_name(platform) == expected


def test_tool_which_also_finds_standard_locations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openbooktranslation.engines import locate

    home = tmp_path / "home"
    npm = home / ".npm-global" / "bin" / "npm"
    npm.parent.mkdir(parents=True)
    npm.write_text("#!/bin/sh\n", encoding="utf-8")
    npm.chmod(0o755)
    monkeypatch.setattr(locate, "default_home", lambda: home)
    monkeypatch.setattr(locate.sys, "platform", "linux")

    which = tool_which(lambda _name: None)

    assert which("npm") == str(npm)
    assert which("brew") is None
