"""The chunk scheduler (pure): lanes per document, split only for idle workers."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from openbooktranslation.model import Block, make_block_id
from openbooktranslation.pipeline.chunker import Chunk
from openbooktranslation.pipeline.scheduler import SPLIT_MIN_CHUNKS, ChunkScheduler, Lane


def chunk(doc: int, seq: int) -> Chunk[Block]:
    return Chunk(
        (
            Block(
                id=make_block_id(doc, seq),
                document_href=f"doc{doc}.xhtml",
                seq=seq,
                locator=f"/p[{seq + 1}]",
                kind="paragraph",
                source=f"text {doc}/{seq}",
                tokens=10,
            ),
        )
    )


def book(*chunks_per_doc: int) -> list[Chunk[Block]]:
    return [chunk(doc, seq) for doc, count in enumerate(chunks_per_doc) for seq in range(count)]


def drain(lane: Lane[Block]) -> list[str]:
    ids: list[str] = []
    while lane:
        ids.extend(lane.take().ids)
    return ids


def test_one_lane_per_document_in_reading_order() -> None:
    scheduler = ChunkScheduler(book(2, 3, 1))
    lanes = [scheduler.lane() for _ in range(3)]
    assert [drain(lane) for lane in lanes if lane is not None] == [
        ["0000-00000", "0000-00001"],
        ["0001-00000", "0001-00001", "0001-00002"],
        ["0002-00000"],
    ]
    assert scheduler.lane() is None
    assert scheduler.splits == 0


def test_a_single_worker_gets_every_chunk_in_reading_order() -> None:
    chunks = book(3, 5, 2)
    scheduler = ChunkScheduler(chunks)
    sent: list[str] = []
    while (lane := scheduler.lane()) is not None:
        sent.extend(drain(lane))
    assert sent == [block_id for c in chunks for block_id in c.ids]
    assert scheduler.splits == 0


def test_an_idle_worker_splits_the_longest_running_lane() -> None:
    scheduler = ChunkScheduler(book(9, 5))
    first = scheduler.lane()
    second = scheduler.lane()
    assert first is not None
    assert second is not None
    first.take()  # in flight: 8 left
    second.take()  # in flight: 4 left

    third = scheduler.lane()  # no document left: half of the first lane
    assert third is not None
    assert scheduler.splits == 1
    assert len(first) == 4
    assert [c.ids[0] for c in [third.take(), third.take(), third.take(), third.take()]] == [
        "0000-00005",
        "0000-00006",
        "0000-00007",
        "0000-00008",
    ]
    assert drain(first) == ["0000-00001", "0000-00002", "0000-00003", "0000-00004"]


def test_an_odd_lane_keeps_the_larger_half() -> None:
    lane = Lane(book(5))
    rest = lane.split()
    assert (len(lane), len(rest)) == (3, 2)
    assert drain(lane) + drain(rest) == [c.ids[0] for c in book(5)]


def test_short_lanes_are_not_split() -> None:
    scheduler = ChunkScheduler(book(SPLIT_MIN_CHUNKS))
    first = scheduler.lane()
    assert first is not None
    first.take()  # SPLIT_MIN_CHUNKS - 1 left
    assert scheduler.lane() is None
    assert scheduler.splits == 0


def test_finished_lanes_are_never_handed_out_again() -> None:
    scheduler = ChunkScheduler(book(1, 8), split_min=2)
    done = scheduler.lane()
    assert done is not None
    drain(done)
    busy = scheduler.lane()
    assert busy is not None
    busy.take()
    extra = scheduler.lane()
    assert extra is not None
    assert extra.take().ids == ["0001-00005"]  # from the busy lane, not the finished one


def test_no_chunks_no_lanes() -> None:
    assert ChunkScheduler([]).lane() is None


def test_split_min_must_leave_something_to_split() -> None:
    with pytest.raises(ValueError, match="split_min"):
        ChunkScheduler(book(3), split_min=1)


@given(
    docs=st.lists(st.integers(min_value=1, max_value=12), min_size=1, max_size=6),
    workers=st.integers(min_value=1, max_value=6),
    order=st.lists(st.integers(min_value=0, max_value=5), max_size=200),
)
def test_every_chunk_goes_out_once_and_each_lane_is_consecutive(
    docs: list[int], workers: int, order: list[int]
) -> None:
    """Simulated workers, taking their next chunk in an arbitrary order."""
    chunks = book(*docs)
    scheduler = ChunkScheduler(chunks)
    lanes: list[Lane[Block] | None] = [None] * workers
    taken: dict[Lane[Block], list[Block]] = {}  # per lane, in the order its chunks went out
    active = list(range(workers))
    steps = iter(order)
    while active:
        worker = active[next(steps, 0) % len(active)]
        lane = lanes[worker]
        if not lane:
            lane = lanes[worker] = scheduler.lane()
            if lane is None:
                active.remove(worker)
                continue
        taken.setdefault(lane, []).append(lane.take().blocks[0])

    sent = sorted(block.id for blocks in taken.values() for block in blocks)
    assert sent == sorted(c.ids[0] for c in chunks)
    for blocks in taken.values():
        assert len({block.document_href for block in blocks}) == 1
        assert [block.seq for block in blocks] == list(
            range(blocks[0].seq, blocks[0].seq + len(blocks))
        )
    # Every lane but one per document starts with a split.
    assert len(taken) == len(docs) + scheduler.splits
