"""The vendors' own sign-in commands (E15-4, ADR 0012 decision 3).

"Sign in" opens a terminal window running one of these with the located tool. The user signs
in there, in the vendor's tool; the app only learns the result from the engine's ``health()``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SignIn:
    args: tuple[str, ...]
    """Arguments after the tool's path."""
    instructions: str
    """What to do in the window (shown next to the button)."""


SIGN_IN: dict[str, SignIn] = {
    "claude-subscription": SignIn(
        args=(),
        instructions=(
            "In the window that opens, type /login and sign in with your Claude plan in the "
            "browser. Then close the window."
        ),
    ),
    "codex-cli": SignIn(
        args=("login",),
        instructions=(
            "In the window that opens, sign in with your ChatGPT account in the browser. The "
            "window says when you are signed in."
        ),
    ),
    "gemini-cli": SignIn(
        args=(),
        instructions=(
            "In the window that opens, choose how to sign in (a Gemini API key or a Gemini Code "
            "Assist license) and follow the prompts. Then close the window."
        ),
    ),
}
"""Engines that sign in through their own tool (``claude``, ``codex login``, ``gemini``)."""


def sign_in_argv(engine_id: str, tool_path: str) -> list[str] | None:
    """The sign-in command for ``engine_id`` with the tool at ``tool_path``; ``None`` for an
    engine without one."""
    entry = SIGN_IN.get(engine_id)
    return None if entry is None else [tool_path, *entry.args]
