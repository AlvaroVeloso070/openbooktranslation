"""Run every QA check over translated blocks."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from openbooktranslation.qa.artifacts import check_artifacts
from openbooktranslation.qa.base import CheckName, Finding, QAContext, QAInput
from openbooktranslation.qa.dialogue import check_dialogue
from openbooktranslation.qa.glossary import check_glossary
from openbooktranslation.qa.length import check_length_ratio
from openbooktranslation.qa.placeholders import check_placeholders
from openbooktranslation.qa.untranslated import check_untranslated

Check = Callable[[QAInput, QAContext], list[Finding]]

CHECKS: dict[CheckName, Check] = {
    "placeholders": check_placeholders,
    "length_ratio": check_length_ratio,
    "untranslated": check_untranslated,
    "glossary": check_glossary,
    "artifacts": check_artifacts,
    "dialogue": check_dialogue,
}
"""Every check, in the order findings are reported."""


def run_checks(items: Iterable[QAInput], context: QAContext) -> list[Finding]:
    """The findings of every check over ``items``, block by block in the given order."""
    return [
        finding for item in items for check in CHECKS.values() for finding in check(item, context)
    ]
