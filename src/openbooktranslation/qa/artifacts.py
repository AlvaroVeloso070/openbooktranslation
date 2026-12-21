"""Leftover artifacts: JSON, code fences or markup that leaked into a translation.

A model sometimes copies a piece of the output contract (``{"id": ...}``), wraps its answer
in a code fence, or writes HTML tags instead of placeholders. Each pattern is only flagged when
the source does not contain it too (a book about JSON may well quote some).

A markup tag is an HTML element name with ``name="value"`` attributes only: editions and
manuscripts put prose between angle brackets (``<Aqui estavam os seus cabelos>``, an editor's
note), which is not markup in any language. Markdown emphasis (``*word*``) is only flagged when
the original has no such text itself.
"""

from __future__ import annotations

import re

from openbooktranslation.qa.base import Finding, QAContext, QAInput, join_words, plain_text

MAX_MATCH_CHARS = 80
"""The matched text kept in the finding's data is cut to this length."""

_ELEMENTS = (
    "a abbr address article aside b bdi bdo big blockquote body br caption center cite code col "
    "colgroup dd del dfn div dl dt em figcaption figure font footer h1 h2 h3 h4 h5 h6 head "
    "header hr html i img ins kbd li main mark nav ol p pre q rp rt ruby s samp section small "
    "span strike strong sub sup table tbody td tfoot th thead title tr tt u ul var wbr"
)
"""Elements a model writes when it leaks markup (EPUB XHTML is HTML)."""

_TAG = re.compile(
    r"</?(?:" + "|".join(sorted(_ELEMENTS.split(), key=len, reverse=True)) + r")"
    r"(?:\s+[A-Za-z_:][-\w:.]*\s*=\s*(?:\"[^\"<>]*\"|'[^'<>]*'))*\s*/?>",
    re.IGNORECASE,
)

MARKDOWN_EMPHASIS = re.compile(
    r"(?<![\w*])(\*{1,2})(?![\s*])[^*\n]+?(?<!\s)\1(?![\w*])"
    r"|(?<![\w_])(_{1,2})(?![\s_])[^_\n]+?(?<!\s)\2(?![\w_])"
)
"""``*word*``, ``**word**``, ``_word_``: literal markdown emphasis (underscores only at word
boundaries, so ``snake_case`` is not one)."""

JSON_DEBRIS = re.compile(r'"(?:id|text|translations?)"\s*:|\{\s*"[A-Za-z_]+"\s*:|"\s*\}\s*,\s*\{')
"""Pieces of the JSON answer left in a translation (``"text":``, ``{"id":``, ``"}, {``)."""

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("JSON", JSON_DEBRIS),
    ("a code fence", re.compile(r"```|~~~")),
    ("markup tags", _TAG),
    ("markdown emphasis", MARKDOWN_EMPHASIS),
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
