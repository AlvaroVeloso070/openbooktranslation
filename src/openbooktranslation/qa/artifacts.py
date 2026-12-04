"""Leftover artifacts: JSON, code fences or markup that leaked into a translation.

A model sometimes copies a piece of the output contract (``{"id": ...}``), wraps its answer
in a code fence, or writes HTML tags instead of placeholders. Each pattern is only flagged when
the source does not contain it too (a book about JSON may well quote some).
"""

from __future__ import annotations

import re

from openbooktranslation.qa.base import Finding, QAContext, QAInput, plain_text

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("JSON", re.compile(r'"(?:id|text|translations?)"\s*:|\{\s*"[A-Za-z_]+"\s*:')),
    ("a code fence", re.compile(r"```|~~~")),
    ("markup tags", re.compile(r"</?[A-Za-z][A-Za-z0-9:-]*(?:\s[^<>]*)?/?>")),
    ("a block id", re.compile(r"\b\d{4}-\d{5}\b")),
)


def check_artifacts(item: QAInput, context: QAContext) -> list[Finding]:
    source = plain_text(item.source)
    translation = plain_text(item.translation)
    found = [
        label
        for label, pattern in _PATTERNS
        if pattern.search(translation) and not pattern.search(source)
    ]
    if not found:
        return []
    return [
        Finding(
            block_id=item.block_id,
            check="artifacts",
            severity="error",
            message=f"the translation contains {', '.join(found)} that the original does not",
        )
    ]
