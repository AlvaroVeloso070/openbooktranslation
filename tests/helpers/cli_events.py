"""JSONL events as the Codex CLI (``codex exec --json``) and the Gemini CLI
(``--output-format stream-json``) print them, for stub executables.

Shapes follow the vendors' docs (checked 2026-12-04); error cases are recorded fixtures under
``tests/fixtures/engines/``.
"""

from __future__ import annotations

import json
from typing import Any

CODEX_USAGE = {
    "input_tokens": 2412,
    "cached_input_tokens": 1024,
    "output_tokens": 187,
    "reasoning_output_tokens": 64,
}
GEMINI_MODEL = "gemini-3-flash"
GEMINI_STATS = {
    "total_tokens": 2592,
    "input_tokens": 2400,
    "output_tokens": 192,
    "cached": 1000,
    "input": 1400,
    "duration_ms": 3200,
    "tool_calls": 0,
    "models": {GEMINI_MODEL: {"total_tokens": 2592, "input_tokens": 2400, "output_tokens": 192}},
}
TIMESTAMP = "2026-12-04T12:00:00.000Z"


def _lines(events: list[dict[str, Any]]) -> list[str]:
    return [json.dumps(event, ensure_ascii=False) for event in events]


def codex_success(text: str, *, usage: dict[str, Any] | None = None) -> list[str]:
    return _lines(
        [
            {"type": "thread.started", "thread_id": "0199d4e1-5a0e-7b21-9c3d-4f8e2a1b6c09"},
            {"type": "turn.started"},
            {
                "type": "item.completed",
                "item": {"id": "item_0", "type": "reasoning", "text": "**Translating blocks**"},
            },
            {
                "type": "item.completed",
                "item": {"id": "item_1", "type": "agent_message", "text": text},
            },
            {"type": "turn.completed", "usage": CODEX_USAGE if usage is None else usage},
        ]
    )


def gemini_success(
    text: str, *, chunks: int = 2, stats: dict[str, Any] | None = None, model: str = GEMINI_MODEL
) -> list[str]:
    size = max(1, -(-len(text) // chunks))
    parts = [text[i : i + size] for i in range(0, len(text), size)] or [""]
    events: list[dict[str, Any]] = [
        {"type": "init", "timestamp": TIMESTAMP, "session_id": "session-1", "model": model},
        {"type": "message", "timestamp": TIMESTAMP, "role": "user", "content": "(the request)"},
    ]
    events += [
        {
            "type": "message",
            "timestamp": TIMESTAMP,
            "role": "assistant",
            "content": part,
            "delta": True,
        }
        for part in parts
    ]
    events.append(
        {
            "type": "result",
            "timestamp": TIMESTAMP,
            "status": "success",
            "stats": GEMINI_STATS if stats is None else stats,
        }
    )
    return _lines(events)


GEMINI_AUTH_STDERR = (
    "Please set an Auth method in your /home/user/.gemini/settings.json or specify one of the "
    "following environment variables before running: GEMINI_API_KEY, GOOGLE_GENAI_USE_VERTEXAI, "
    "GOOGLE_GENAI_USE_GCA\n"
)
CODEX_NOT_LOGGED_IN = "Not logged in\n"
CODEX_LOGGED_IN = "Logged in using ChatGPT\n"
