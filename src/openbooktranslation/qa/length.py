"""Length ratio: ``len(translation) / len(source)`` within the bounds of the language pair.

Lengths are counted in characters of the plain text (placeholders removed, whitespace
collapsed). Short sources are skipped: a ratio over a few characters means nothing.
"""

from __future__ import annotations

from openbooktranslation.pipeline.config import LengthRatioConfig, RatioBounds
from openbooktranslation.qa.base import Finding, QAContext, QAInput, plain_text, primary_subtag

MIN_SOURCE_CHARS = 20
"""Sources shorter than this (plain characters) are not checked."""

DENSE_LANGUAGES = frozenset({"zh", "ja", "ko"})
"""Languages written with far fewer characters than alphabetic scripts for the same text."""

TO_DENSE = RatioBounds(min=0.1, max=1.2)
"""Built-in bounds from an alphabetic language into a dense one (``en:ja``)."""
FROM_DENSE = RatioBounds(min=0.8, max=8.0)
"""Built-in bounds from a dense language into an alphabetic one (``ja:en``)."""


def resolve_bounds(
    config: LengthRatioConfig, source_language: str | None, target_language: str
) -> RatioBounds:
    """The bounds for a language pair: a configured pair (exact tags first, then primary
    subtags), else a built-in pair for dense scripts, else the configured default."""
    pairs = {key.lower(): bounds for key, bounds in config.pairs.items()}
    target = target_language.lower()
    target_primary = primary_subtag(target)
    source_dense = False
    if source_language is not None:
        source = source_language.lower()
        source_primary = primary_subtag(source)
        for key in (
            f"{source}:{target}",
            f"{source_primary}:{target}",
            f"{source}:{target_primary}",
            f"{source_primary}:{target_primary}",
        ):
            if key in pairs:
                return pairs[key]
        source_dense = source_primary in DENSE_LANGUAGES
    target_dense = target_primary in DENSE_LANGUAGES
    if target_dense and not source_dense:
        return TO_DENSE
    if source_dense and not target_dense:
        return FROM_DENSE
    return RatioBounds(min=config.min, max=config.max)


def check_length_ratio(item: QAInput, context: QAContext) -> list[Finding]:
    source = plain_text(item.source)
    if len(source) < MIN_SOURCE_CHARS:
        return []
    ratio = len(plain_text(item.translation)) / len(source)
    bounds = resolve_bounds(context.length_ratio, context.known_source, context.target_language)
    if bounds.min <= ratio <= bounds.max:
        return []
    pair = f"{context.known_source or 'source'} → {context.target_language}"
    expected = f"expected {bounds.min:g} to {bounds.max:g} for {pair}"
    adjective = "shorter" if ratio < bounds.min else "longer"
    message = (
        f"the translation is much {adjective} than the original (ratio {ratio:.2f}; {expected})"
    )
    return [
        Finding(block_id=item.block_id, check="length_ratio", severity="warning", message=message)
    ]
