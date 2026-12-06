"""Install recipes: each vendor's official install commands, as data (ADR 0012).

A recipe is one documented way to install one tool on one OS. :data:`RECIPES` lists them per
engine in order of preference; :func:`~openbooktranslation.engines.install.plan.plan_install`
picks the first one whose prerequisites exist. Fixing a vendor change is a one-line edit here.

Rules (checked by ``tests/unit/engines/install/test_recipes.py``):

- Only commands published in the vendor's own documentation; each recipe names that page in
  ``source_url`` (``https``).
- Commands are argument lists. A vendor one-liner (``curl … | sh``, ``irm … | iex``) runs
  exactly as documented through ``bash -c`` or ``powershell … -Command``. When it runs, a
  PowerShell one-liner goes in on standard input (``-Command -``, see :func:`stdin_form`), not
  on the command line: Microsoft Defender blocks ``powershell -Command "irm … | iex"`` as a
  download cradle (``Trojan:Win32/Commando.C!ml``), and the process then fails to start with
  "Access denied". Typed or piped in, the same text is checked through AMSI and runs.
  Windows PowerShell also runs without ``PSModulePath`` (:func:`installer_env`).
- A recipe that needs ``sudo``, a password or other interaction is ``terminal`` mode: it opens
  a terminal window where the user sees and answers the prompts. ``background`` recipes never
  contain ``sudo``.

**Checked against the vendors' documentation on 2026-12-05** (:data:`CHECKED_ON`):

- Claude Code: https://code.claude.com/docs/en/setup — native installer (``curl -fsSL
  https://claude.ai/install.sh | bash``; ``irm https://claude.ai/install.ps1 | iex``), Homebrew
  ``brew install --cask claude-code``, WinGet ``winget install Anthropic.ClaudeCode``. Sign in:
  run ``claude`` and follow the prompts (``/login``).
- Codex CLI: https://github.com/openai/codex (README) — ``curl -fsSL
  https://chatgpt.com/codex/install.sh | sh``, ``powershell -ExecutionPolicy ByPass -c "irm
  https://chatgpt.com/codex/install.ps1 | iex"``, ``npm install -g @openai/codex``, ``brew install
  --cask codex``. No WinGet package is documented, so none is used. Sign in: ``codex login``
  (https://developers.openai.com/codex/auth).
- Gemini CLI: https://geminicli.com/docs/get-started/installation/ — ``npm install -g
  @google/gemini-cli`` (Node.js 20.0.0+). The Homebrew ``gemini-cli`` formula is deprecated
  (disable date 2026-12-18, https://formulae.brew.sh/formula/gemini-cli), so it is not used.
- Ollama: https://ollama.com/download — ``curl -fsSL https://ollama.com/install.sh | sh``
  (Linux and macOS; it runs ``sudo`` on Linux and may ask for a password on macOS for the
  ``/usr/local/bin`` link: ``terminal`` mode) and ``irm https://ollama.com/install.ps1 | iex``
  (Windows; a silent per-user install, no administrator rights per
  https://docs.ollama.com/windows). Ollama documents neither Homebrew nor WinGet.
- Node.js (the Gemini CLI's prerequisite): ``brew install node``
  (https://formulae.brew.sh/formula/node) and ``winget install OpenJS.NodeJS.LTS`` (the
  ``OpenJS.NodeJS.LTS`` package of https://github.com/microsoft/winget-pkgs). On Linux the
  distributions' Node.js is often older than 20, so the plan points to
  https://nodejs.org/en/download instead.
"""

from __future__ import annotations

import shlex
import subprocess
from collections.abc import Mapping, Sequence
from functools import partial
from typing import Literal

from pydantic import BaseModel, ConfigDict

CHECKED_ON = "2026-12-05"
"""When every command below was last checked against the vendor's documentation."""

OsName = Literal["linux", "macos", "windows"]
InstallMethod = Literal["script", "winget", "brew", "npm"]
RunMode = Literal["background", "terminal"]

NODE = "node"
"""The pseudo engine id of the Node.js prerequisite recipes."""


class InstallRecipe(BaseModel):
    """One documented way to install one tool on one OS."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    """Stable id, e.g. ``claude-subscription.macos.script`` (sent back by the client)."""
    engine_id: str
    """The engine it sets up, or :data:`NODE` for the Node.js prerequisite."""
    tool: str
    """The command it installs (``claude``, ``codex``, ``gemini``, ``ollama``, ``node``)."""
    vendor: str
    """Who publishes the installer (shown in the consent dialog)."""
    os: OsName
    method: InstallMethod
    argv: tuple[str, ...]
    """What runs. ``argv[0]`` is looked up like any tool (``PATH``, standard folders)."""
    documented_command: str
    """The command as the vendor's documentation shows it (the manual fallback)."""
    requires: tuple[str, ...] = ()
    """Commands that must exist first (``curl``, ``npm``, ``brew``, ``winget``, ...)."""
    mode: RunMode = "background"
    """``background``: run here, output streamed; ``terminal``: opens a terminal window."""
    source_url: str
    """The vendor page that documents the command."""
    note: str | None = None
    """Something the user should know before running it."""

    @property
    def command(self) -> str:
        """``argv`` as one line of text, quoted for the recipe's OS."""
        return command_text(self.argv, windows=self.os == "windows")


def command_text(argv: tuple[str, ...] | list[str], *, windows: bool) -> str:
    """An argument list as a command line: ``cmd`` quoting on Windows, POSIX shell quoting
    elsewhere (for display and copy-paste only; nothing runs through a shell)."""
    if windows:
        return subprocess.list2cmdline(list(argv))
    return shlex.join(argv)


def stdin_form(argv: Sequence[str]) -> tuple[list[str], str | None]:
    """How to run ``argv``: a PowerShell one-liner (``powershell … -Command <script>``) moves
    to standard input (``-Command -``) and the text to write there is returned with it; any
    other command is returned unchanged, with ``None``.

    Use it on a recipe's ``argv`` before ``argv[0]`` is resolved to a path."""
    if len(argv) >= 3 and argv[0] == "powershell" and argv[-2] == "-Command":
        return [*argv[:-1], "-"], argv[-1] + "\n"
    return list(argv), None


def installer_env(command: Sequence[str], env: Mapping[str, str]) -> dict[str, str]:
    """The environment to run ``command`` (a recipe's ``argv``, before ``argv[0]`` is
    resolved) in: ``env``, without ``PSModulePath`` for Windows PowerShell.

    PowerShell 7 puts its own module folders first in ``PSModulePath``, and every program
    started from it inherits them. Windows PowerShell 5.1 then loads PowerShell 7's
    ``Microsoft.PowerShell.Security`` and fails ("the module could not be loaded" for
    ``Get-AuthenticodeSignature``, which Ollama's installer calls). Without the variable it
    uses its own default folders."""
    result = dict(env)
    if command and command[0] == "powershell":
        for key in [key for key in result if key.upper() == "PSMODULEPATH"]:
            del result[key]
    return result


def _bash(one_liner: str) -> tuple[str, ...]:
    return ("bash", "-c", one_liner)


def _powershell(one_liner: str, *, bypass: bool = False) -> tuple[str, ...]:
    policy = ("-ExecutionPolicy", "ByPass") if bypass else ()
    return ("powershell", "-NoProfile", *policy, "-Command", one_liner)


CLAUDE_DOCS = "https://code.claude.com/docs/en/setup"
CODEX_DOCS = "https://github.com/openai/codex"
GEMINI_DOCS = "https://geminicli.com/docs/get-started/installation/"
OLLAMA_DOCS = "https://ollama.com/download"
NODE_DOCS = "https://nodejs.org/en/download"

ENGINE_DOCS: dict[str, str] = {
    "claude-subscription": CLAUDE_DOCS,
    "codex-cli": CODEX_DOCS,
    "gemini-cli": GEMINI_DOCS,
    "ollama": OLLAMA_DOCS,
    NODE: NODE_DOCS,
}
"""Where to read how to install each tool by hand (the plan's ``manual`` answer)."""

_CLAUDE_SH = "curl -fsSL https://claude.ai/install.sh | bash"
_CLAUDE_PS1 = "irm https://claude.ai/install.ps1 | iex"
_CODEX_SH = "curl -fsSL https://chatgpt.com/codex/install.sh | sh"
_CODEX_PS1 = "irm https://chatgpt.com/codex/install.ps1 | iex"
_OLLAMA_SH = "curl -fsSL https://ollama.com/install.sh | sh"
_OLLAMA_PS1 = "irm https://ollama.com/install.ps1 | iex"
_NPM_GEMINI = ("npm", "install", "-g", "@google/gemini-cli")
_NPM_CODEX = ("npm", "install", "-g", "@openai/codex")
_GEMINI_NOTE = "Needs Node.js 20 or later."
_SUDO_NOTE = "Opens a terminal: the installer may ask for your password (sudo)."
_WINGET_NOTE = "Opens a terminal: winget may ask you to accept its source agreements."


def _claude() -> list[InstallRecipe]:
    recipe = partial(
        InstallRecipe, engine_id="claude-subscription", tool="claude", vendor="Anthropic"
    )
    return [
        recipe(
            id="claude-subscription.macos.script",
            os="macos",
            method="script",
            argv=_bash(_CLAUDE_SH),
            documented_command=_CLAUDE_SH,
            requires=("bash", "curl"),
            source_url=CLAUDE_DOCS,
        ),
        recipe(
            id="claude-subscription.macos.brew",
            os="macos",
            method="brew",
            argv=("brew", "install", "--cask", "claude-code"),
            documented_command="brew install --cask claude-code",
            requires=("brew",),
            source_url=CLAUDE_DOCS,
        ),
        recipe(
            id="claude-subscription.linux.script",
            os="linux",
            method="script",
            argv=_bash(_CLAUDE_SH),
            documented_command=_CLAUDE_SH,
            requires=("bash", "curl"),
            source_url=CLAUDE_DOCS,
        ),
        recipe(
            id="claude-subscription.windows.script",
            os="windows",
            method="script",
            argv=_powershell(_CLAUDE_PS1),
            documented_command=_CLAUDE_PS1,
            requires=("powershell",),
            source_url=CLAUDE_DOCS,
        ),
        recipe(
            id="claude-subscription.windows.winget",
            os="windows",
            method="winget",
            argv=("winget", "install", "Anthropic.ClaudeCode"),
            documented_command="winget install Anthropic.ClaudeCode",
            requires=("winget",),
            mode="terminal",
            source_url=CLAUDE_DOCS,
            note=_WINGET_NOTE,
        ),
    ]


def _codex() -> list[InstallRecipe]:
    recipe = partial(InstallRecipe, engine_id="codex-cli", tool="codex", vendor="OpenAI")
    recipes: list[InstallRecipe] = []
    for os_name in ("macos", "linux"):
        recipes.append(
            recipe(
                id=f"codex-cli.{os_name}.script",
                os=os_name,
                method="script",
                argv=_bash(_CODEX_SH),
                documented_command=_CODEX_SH,
                requires=("bash", "curl"),
                source_url=CODEX_DOCS,
            )
        )
        if os_name == "macos":
            recipes.append(
                recipe(
                    id="codex-cli.macos.brew",
                    os="macos",
                    method="brew",
                    argv=("brew", "install", "--cask", "codex"),
                    documented_command="brew install --cask codex",
                    requires=("brew",),
                    source_url=CODEX_DOCS,
                )
            )
        recipes.append(
            recipe(
                id=f"codex-cli.{os_name}.npm",
                os=os_name,
                method="npm",
                argv=_NPM_CODEX,
                documented_command=shlex.join(_NPM_CODEX),
                requires=("npm",),
                source_url=CODEX_DOCS,
            )
        )
    recipes += [
        recipe(
            id="codex-cli.windows.script",
            os="windows",
            method="script",
            argv=_powershell(_CODEX_PS1, bypass=True),
            documented_command=f'powershell -ExecutionPolicy ByPass -c "{_CODEX_PS1}"',
            requires=("powershell",),
            source_url=CODEX_DOCS,
        ),
        recipe(
            id="codex-cli.windows.npm",
            os="windows",
            method="npm",
            argv=_NPM_CODEX,
            documented_command=shlex.join(_NPM_CODEX),
            requires=("npm",),
            source_url=CODEX_DOCS,
        ),
    ]
    return recipes


def _gemini() -> list[InstallRecipe]:
    return [
        InstallRecipe(
            id=f"gemini-cli.{os_name}.npm",
            engine_id="gemini-cli",
            tool="gemini",
            vendor="Google",
            os=os_name,
            method="npm",
            argv=_NPM_GEMINI,
            documented_command=shlex.join(_NPM_GEMINI),
            requires=("npm",),
            source_url=GEMINI_DOCS,
            note=_GEMINI_NOTE,
        )
        for os_name in ("macos", "linux", "windows")
    ]


def _ollama() -> list[InstallRecipe]:
    recipe = partial(InstallRecipe, engine_id="ollama", tool="ollama", vendor="Ollama")
    return [
        recipe(
            id="ollama.macos.script",
            os="macos",
            method="script",
            argv=_bash(_OLLAMA_SH),
            documented_command=_OLLAMA_SH,
            requires=("bash", "curl"),
            mode="terminal",
            source_url=OLLAMA_DOCS,
            note=_SUDO_NOTE,
        ),
        recipe(
            id="ollama.linux.script",
            os="linux",
            method="script",
            argv=_bash(_OLLAMA_SH),
            documented_command=_OLLAMA_SH,
            requires=("bash", "curl"),
            mode="terminal",
            source_url=OLLAMA_DOCS,
            note=_SUDO_NOTE,
        ),
        recipe(
            id="ollama.windows.script",
            os="windows",
            method="script",
            argv=_powershell(_OLLAMA_PS1),
            documented_command=_OLLAMA_PS1,
            requires=("powershell",),
            source_url=OLLAMA_DOCS,
        ),
    ]


def _node() -> list[InstallRecipe]:
    recipe = partial(InstallRecipe, engine_id=NODE, tool=NODE, vendor="OpenJS Foundation (Node.js)")
    return [
        recipe(
            id="node.macos.brew",
            os="macos",
            method="brew",
            argv=("brew", "install", "node"),
            documented_command="brew install node",
            requires=("brew",),
            source_url="https://formulae.brew.sh/formula/node",
        ),
        recipe(
            id="node.windows.winget",
            os="windows",
            method="winget",
            argv=("winget", "install", "OpenJS.NodeJS.LTS"),
            documented_command="winget install OpenJS.NodeJS.LTS",
            requires=("winget",),
            mode="terminal",
            source_url=(
                "https://github.com/microsoft/winget-pkgs/tree/master/manifests/o/OpenJS/NodeJS/LTS"
            ),
            note=_WINGET_NOTE,
        ),
    ]


RECIPES: dict[str, tuple[InstallRecipe, ...]] = {
    "claude-subscription": tuple(_claude()),
    "codex-cli": tuple(_codex()),
    "gemini-cli": tuple(_gemini()),
    "ollama": tuple(_ollama()),
    NODE: tuple(_node()),
}
"""Recipes by engine id (and :data:`NODE`), most preferred first. Engines without an entry
(``anthropic-api``, ``fake``) have nothing to install."""

PREREQUISITES: dict[str, str] = {"npm": NODE}
"""A missing requirement that has recipes of its own: ``npm`` comes with Node.js."""

PREREQUISITE_NAMES: dict[str, str] = {NODE: "Node.js"}


def all_recipes() -> list[InstallRecipe]:
    """Every recipe (for the hygiene tests and lookups by id)."""
    return [recipe for recipes in RECIPES.values() for recipe in recipes]
