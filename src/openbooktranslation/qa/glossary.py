"""Glossary violations: the source contains a glossary term, the translation lacks its rendering.

Terms are matched in the source like the translate prompt matches them (case-insensitive,
whole words for spaced scripts, placeholders ignored). The rendering is searched in the
translation case-insensitively as a substring, so inflected forms that keep the stem (plural,
possessive) do not count as violations; other inflections may, hence the ``warning``. A
leading article of the rendering is not required: "O Outro" is found in "ao Outro" or "pelo
Outro" (:func:`~openbooktranslation.pipeline.glossary.without_article`).

Only names and places (``kind`` ``name`` or ``place``) and the user's own entries (any kind)
are enforced. The analysis's ``term`` entries stay in the prompt as a preference: a common
noun has legitimate renderings that vary with the sentence.
"""

from __future__ import annotations

from openbooktranslation.pipeline.glossary import without_article
from openbooktranslation.pipeline.prompts import filter_glossary
from openbooktranslation.qa.base import Finding, QAContext, QAInput, plain_text


def _quoted(text: str) -> str:
    return f"\u201c{text}\u201d"


def check_glossary(item: QAInput, context: QAContext) -> list[Finding]:
    if not context.glossary:
        return []
    translation = plain_text(item.translation).casefold()
    findings: list[Finding] = []
    for entry in filter_glossary(context.glossary, [item.source]):
        if entry.source != "user" and entry.kind not in ("name", "place"):
            continue
        rendering = entry.translation.strip()
        if not rendering:
            continue
        if without_article(rendering, context.target_language).casefold() in translation:
            continue
        findings.append(
            Finding(
                block_id=item.block_id,
                check="glossary",
                severity="warning",
                message=f"{_quoted(entry.term)} should be translated as {_quoted(rendering)}.",
                data={"term": entry.term, "rendering": rendering},
            )
        )
    return findings
