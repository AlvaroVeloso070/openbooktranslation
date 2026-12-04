"""Deterministic quality checks on translations (architecture §4, review stage; E07).

Every check is a pure function ``check(item, context) -> list[Finding]``:

- :mod:`.placeholders`: the translation keeps the source's placeholders, properly nested;
- :mod:`.length`: the length ratio is inside the bounds configured for the language pair;
- :mod:`.untranslated`: the translation is identical to the source, or is detected (with
  ``lingua``) to be in the source language;
- :mod:`.glossary`: a glossary term occurs in the source but its rendering is missing;
- :mod:`.artifacts`: leftover JSON, code fences or markup in the translation.

:func:`run_checks` runs them all. Storing findings is the review stage's job.
"""

from openbooktranslation.qa.base import (
    CHECK_NAMES,
    CheckName,
    Finding,
    QAContext,
    QAInput,
    Severity,
    plain_text,
)
from openbooktranslation.qa.runner import CHECKS, run_checks

__all__ = [
    "CHECKS",
    "CHECK_NAMES",
    "CheckName",
    "Finding",
    "QAContext",
    "QAInput",
    "Severity",
    "plain_text",
    "run_checks",
]
