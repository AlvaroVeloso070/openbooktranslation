"""Normalized document model shared by every layer: ``Book → Document → Block``.

See ``docs/architecture.md`` §3. Readers in :mod:`openbooktranslation.formats` produce a
:class:`Book`; the pipeline translates each :class:`Block`'s ``source``; writers put the
translations back into a copy of the original file.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BlockKind = Literal[
    "heading", "paragraph", "list_item", "table_cell", "caption", "toc_label", "other"
]
BookFormat = Literal["epub", "txt", "md", "pdf", "docx"]


class InlineSpan(BaseModel):
    """An inline element (or other inline node) replaced by a placeholder in ``Block.source``.

    Paired spans are written ``⟦n⟧…⟦/n⟧`` and void spans ``⟦n/⟧``.
    """

    model_config = ConfigDict(extra="forbid")

    n: int = Field(ge=1)
    """Placeholder number, unique within the block, assigned in document order from 1."""
    tag: str
    """Qualified tag name in Clark notation, e.g. ``{http://www.w3.org/1999/xhtml}em``.

    Non-element nodes use ``#comment`` or ``#pi``; Markdown spans use the HTML tag they render
    to (``em``, ``strong``, ``a``, ...).
    """
    attrs: dict[str, str] = Field(default_factory=dict)
    """Attributes in document order (Clark notation for namespaced names)."""
    void: bool = False
    """``True`` for ``⟦n/⟧`` placeholders: empty elements and opaque content."""
    nsmap: dict[str, str] = Field(default_factory=dict)
    """Namespace declarations made on the element itself (prefix → URI; ``""`` = default)."""
    raw: str | None = None
    """Verbatim source of opaque content that must not be translated (skipped elements such as
    ``<code>``, comments, Markdown code spans). Restored unchanged; always ``void``."""


class Block(BaseModel):
    """One translatable unit: a paragraph, heading, list item, table cell, TOC label, ..."""

    model_config = ConfigDict(extra="forbid")

    id: str
    """Stable id: ``f"{doc_index:04d}-{seq:05d}"`` (see :func:`make_block_id`)."""
    document_href: str
    seq: int = Field(ge=0)
    locator: str
    """Where the block lives in the source: an element path (EPUB) or a line range (TXT/MD)."""
    kind: BlockKind
    source: str
    """Text with placeholders, whitespace-normalized."""
    spans: list[InlineSpan] = Field(default_factory=list[InlineSpan])
    tokens: int = Field(ge=0)
    """Estimated source tokens (:func:`estimate_tokens`)."""


class Document(BaseModel):
    """One spine item / chapter (or the navigation documents of an EPUB)."""

    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    href: str
    title: str | None = None
    blocks: list[Block] = Field(default_factory=list[Block])


class Book(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: BookFormat
    title: str
    authors: list[str] = Field(default_factory=list)
    language: str | None = None
    """Language declared in the metadata; it may be wrong."""
    documents: list[Document] = Field(default_factory=list[Document])

    def iter_blocks(self) -> list[Block]:
        """All blocks of the book, in reading order."""
        return [block for document in self.documents for block in document.blocks]


def make_block_id(doc_index: int, seq: int) -> str:
    """The stable block id for block ``seq`` of document ``doc_index``."""
    return f"{doc_index:04d}-{seq:05d}"


def _is_cjk(codepoint: int) -> bool:
    return (
        0x3000 <= codepoint <= 0x30FF  # CJK symbols, hiragana, katakana
        or 0x3400 <= codepoint <= 0x4DBF  # CJK extension A
        or 0x4E00 <= codepoint <= 0x9FFF  # CJK unified ideographs
        or 0xAC00 <= codepoint <= 0xD7AF  # Hangul syllables
        or 0xF900 <= codepoint <= 0xFAFF  # CJK compatibility ideographs
        or 0xFF00 <= codepoint <= 0xFFEF  # half-width and full-width forms
        or 0x20000 <= codepoint <= 0x2FA1F  # CJK extensions B and later
    )


def estimate_tokens(text: str) -> int:
    """Cheap token estimate: about 4 characters per token, 1 token per CJK character.

    This is only an *estimate*, used for chunking and progress. It is deliberately simple and
    tokenizer-independent; swap it for a real tokenizer if precision becomes important.
    The estimate never decreases when characters are appended.
    """
    cjk = sum(1 for char in text if _is_cjk(ord(char)))
    other = len(text) - cjk
    return math.ceil(other / 4 + cjk)
