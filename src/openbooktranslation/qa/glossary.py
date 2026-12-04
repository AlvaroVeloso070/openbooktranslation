"""Glossary violations: the source contains a glossary term, the translation lacks its rendering.

Terms are matched in the source like the translate prompt matches them (case-insensitive,
whole words for spaced scripts, placeholders ignored). The rendering is searched in the
translation case-insensitively as a substring, so inflected forms that keep the stem (plural,
possessive) do not count as violations; other inflections may, hence the ``warning``.
"""

from __future__ import annotations

from openbooktranslation.pipeline.prompts import filter_glossary
from openbooktranslation.qa.base import Finding, QAContext, QAInput, plain_text


def check_glossary(item: QAInput, context: QAContext) -> list[Finding]:
    if not context.glossary:
        return []
    translation = plain_text(item.translation).casefold()
    findings: list[Finding] = []
    for entry in filter_glossary(context.glossary, [item.source]):
        rendering = entry.translation.strip()
        if not rendering or rendering.casefold() in translation:
            continue
        findings.append(
            Finding(
                block_id=item.block_id,
                check="glossary",
                severity="warning",
                message=f"glossary: {entry.term!r} should be translated as {rendering!r}",
            )
        )
    return findings
