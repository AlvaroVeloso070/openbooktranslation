"""Hand chunks to parallel workers so that each chunk still gets its continuity context.

A chunk's context is the last translated blocks before it in its document
(:func:`~openbooktranslation.pipeline.chunker.build_context`). If two neighbouring chunks of
a document were sent at once, the second one would miss the end of the first. So the
scheduler hands out **lanes**: runs of consecutive chunks of one document, which a single
worker translates in order.

- At first there is one lane per document, handed out in reading order.
- A worker that finishes its lane takes the next document's lane.
- When no document is left and another worker is idle, the longest lane still running is
  split in two, if it has at least ``split_min`` chunks left: its worker keeps the first
  half, the idle worker takes the second. Only the first chunk of the new lane goes without
  the text just before it, instead of every chunk of a document translated in parallel. This
  keeps a book of a few long chapters (or a single one) fast.
- When no lane can be split, the idle worker stops: the chunks left belong to running lanes.

With one worker, chunks go in reading order, as before. Everything here is synchronous:
asyncio workers call it between awaits, so no lock is needed.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from itertools import groupby

from openbooktranslation.model import Block
from openbooktranslation.pipeline.chunker import Chunk

SPLIT_MIN_CHUNKS = 4
"""A running lane is split for an idle worker only when it has at least this many chunks
left. Each split costs one chunk its immediate context; a short tail is not worth it."""


class Lane[B: Block]:
    """Consecutive chunks of one document, translated in order by one worker."""

    def __init__(self, chunks: Sequence[Chunk[B]]) -> None:
        self._chunks: deque[Chunk[B]] = deque(chunks)

    def __len__(self) -> int:
        """The chunks left (the one in flight, already taken, is not counted)."""
        return len(self._chunks)

    def take(self) -> Chunk[B]:
        """The next chunk (:class:`IndexError` when the lane is done)."""
        return self._chunks.popleft()

    def split(self) -> Lane[B]:
        """Move the second half of the chunks left to a new lane (this one keeps the
        larger half when the count is odd)."""
        keep = (len(self._chunks) + 1) // 2
        rest = list(self._chunks)[keep:]
        for _ in rest:
            self._chunks.pop()
        return Lane(rest)


class ChunkScheduler[B: Block]:
    """Hands out lanes of ``chunks`` (planned in reading order) to workers."""

    def __init__(self, chunks: Sequence[Chunk[B]], *, split_min: int = SPLIT_MIN_CHUNKS) -> None:
        if split_min < 2:
            raise ValueError(f"split_min must be >= 2, got {split_min}")
        self.split_min = split_min
        self._waiting: deque[Lane[B]] = deque(
            Lane(list(group)) for _, group in groupby(chunks, key=lambda c: c.document_href)
        )
        self._running: list[Lane[B]] = []
        self.splits = 0
        """How many lanes were split (each one cost a chunk its immediate context)."""

    def lane(self) -> Lane[B] | None:
        """A lane for an idle worker, with at least one chunk: the next document's, else half
        of the longest running lane; ``None`` when there is nothing left to hand out."""
        self._running = [lane for lane in self._running if len(lane)]
        if self._waiting:
            lane = self._waiting.popleft()
        else:
            longest = max(self._running, key=len, default=None)
            if longest is None or len(longest) < self.split_min:
                return None
            lane = longest.split()
            self.splits += 1
        self._running.append(lane)
        return lane
