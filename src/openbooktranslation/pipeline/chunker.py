"""Group blocks into chunks and gather their continuity context (architecture §4).

:func:`make_chunks` is deterministic and pure:

- blocks keep their order, and every block lands in exactly one chunk;
- a block is never split;
- a chunk never crosses a document boundary;
- a chunk holds blocks up to ``chunk_tokens`` estimated tokens, except a single block that is
  larger than the budget, which forms a chunk of its own.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from openbooktranslation.model import Block
from openbooktranslation.storage.repository import BlockRecord, Repository


@dataclass(frozen=True)
class Chunk[B: Block]:
    """Consecutive (pending) blocks of one document, sent to the engine in one request."""

    blocks: tuple[B, ...]

    def __post_init__(self) -> None:
        if not self.blocks:
            raise ValueError("a chunk needs at least one block")

    @property
    def document_href(self) -> str:
        return self.blocks[0].document_href

    @property
    def ids(self) -> list[str]:
        return [block.id for block in self.blocks]

    @property
    def tokens(self) -> int:
        return sum(block.tokens for block in self.blocks)


def make_chunks[B: Block](blocks: Sequence[B], chunk_tokens: int) -> list[Chunk[B]]:
    """Pack ``blocks`` (in reading order) into chunks of at most ``chunk_tokens`` tokens."""
    if chunk_tokens < 1:
        raise ValueError(f"chunk_tokens must be >= 1, got {chunk_tokens}")
    chunks: list[Chunk[B]] = []
    current: list[B] = []
    used = 0
    for block in blocks:
        crosses_document = bool(current) and block.document_href != current[0].document_href
        if current and (crosses_document or used + block.tokens > chunk_tokens):
            chunks.append(Chunk(tuple(current)))
            current, used = [], 0
        current.append(block)
        used += block.tokens
    if current:
        chunks.append(Chunk(tuple(current)))
    return chunks


async def build_context(
    chunk: Chunk[BlockRecord], repo: Repository, previous_blocks: int
) -> list[tuple[str, str]]:
    """The ``(source, translation)`` pairs of the last ``previous_blocks`` ``done`` or
    ``edited`` blocks that precede ``chunk`` in its document (failed and untranslated blocks
    are skipped)."""
    first = chunk.blocks[0]
    records = await repo.translated_before(first.document_idx, first.seq, previous_blocks)
    return [(record.source, record.translation or "") for record in records]
