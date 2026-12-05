"""Placeholder integrity: the translation keeps every placeholder of the source, nested.

The pipeline already validates translations before saving them; this re-validation catches
texts stored another way (older versions, imports) and keeps the report complete.

The finding's data lists the placeholders (``⟦1⟧``, ``⟦/1⟧``, ``⟦2/⟧``) that are ``missing``
from the translation, and the ``extra`` ones: unknown to the source, or repeated (one entry
per extra occurrence).
"""

from __future__ import annotations

from collections import Counter

from openbooktranslation.placeholders import placeholder, tokenize, validate
from openbooktranslation.qa.base import Finding, QAContext, QAInput


def _marks(count: int) -> str:
    return "1 formatting mark" if count == 1 else f"{count} formatting marks"


def check_placeholders(item: QAInput, context: QAContext) -> list[Finding]:
    problems = validate(item.translation, item.spans)
    if not problems:
        return []
    expected: list[str] = []
    for span in item.spans:
        if span.void:
            expected.append(placeholder("void", span.n))
        else:
            expected += [placeholder("open", span.n), placeholder("close", span.n)]
    tokens, _ = tokenize(item.translation)
    found = Counter(placeholder(t.kind, t.n) for t in tokens if t.kind != "text")
    missing = [mark for mark in expected if found[mark] == 0]
    extra = [
        mark for mark, count in found.items() for _ in range(count - (1 if mark in expected else 0))
    ]
    sentences: list[str] = []
    if missing:
        sentences.append(
            f"The translation lost {_marks(len(missing))} of the original"
            " (italics, links, notes...)."
        )
    if extra:
        sentences.append(f"It has {_marks(len(extra))} that the original does not.")
    if not sentences:
        kinds = {problem.kind for problem in problems}
        if "stray_bracket" in kinds:
            sentences.append("The translation has a stray ⟦ or ⟧ bracket.")
        else:
            sentences.append("The formatting marks of the translation are out of order.")
    if sentences[0].startswith("It "):
        sentences[0] = "The translation" + sentences[0][2:]
    return [
        Finding(
            block_id=item.block_id,
            check="placeholders",
            severity="error",
            message=" ".join(sentences),
            data={"missing": list(missing), "extra": list(extra)},
        )
    ]
