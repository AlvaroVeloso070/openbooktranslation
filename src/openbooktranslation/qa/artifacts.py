"""Leftover artifacts: JSON, code fences or markup that leaked into a translation.

A model sometimes copies a piece of the output contract (``{"id": ...}``), wraps its answer
in a code fence, or writes HTML tags instead of placeholders. Each pattern is only flagged when
the source does not contain it too (a book about JSON may well quote some).
"""

from __future__ import annotations

import re

from openbooktranslation.qa.base import Finding, QAContext, QAInput, join_words, plain_text

MAX_MATCH_CHARS = 80
"""The matched text kept in the finding's data is cut to this length."""

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("JSON", re.compile(r'"(?:id|text|translations?)"\s*:|\{\s*"[A-Za-z_]+"\s*:')),
    ("a code fence", re.compile(r"```|~~~")),
    ("markup tags", re.compile(r"</?[A-Za-z][A-Za-z0-9:-]*(?:\s[^<>]*)?/?>")),
    ("a block id", re.compile(r"\b\d{4}-\d{5}\b")),
)


def check_artifacts(item: QAInput, context: QAContext) -> list[Finding]:
    source = plain_text(item.source)
    translation = plain_text(item.translation)
    found: list[tuple[str, str]] = []
    for label, pattern in _PATTERNS:
        match = pattern.search(translation)
        if match is not None and not pattern.search(source):
            found.append((label, match.group(0)))
    if not found:
        return []
    labels = join_words([label for label, _ in found])
    return [
        Finding(
            block_id=item.block_id,
            check="artifacts",
            severity="error",
            message=f"The translation contains {labels}, which the original does not have.",
            data={"match": found[0][1][:MAX_MATCH_CHARS]},
        )
    ]
