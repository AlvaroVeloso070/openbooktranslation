"""Placeholder integrity: the translation keeps every placeholder of the source, nested.

The pipeline already validates translations before saving them; this re-validation catches
texts stored another way (older versions, imports) and keeps the report complete.
"""

from __future__ import annotations

from openbooktranslation.placeholders import validate
from openbooktranslation.qa.base import Finding, QAContext, QAInput


def check_placeholders(item: QAInput, context: QAContext) -> list[Finding]:
    problems = validate(item.translation, item.spans)
    if not problems:
        return []
    message = "; ".join(problem.message for problem in problems)
    return [
        Finding(
            block_id=item.block_id,
            check="placeholders",
            severity="error",
            message=f"broken formatting markers: {message}",
        )
    ]
