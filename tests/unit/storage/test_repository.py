from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from openbooktranslation.engines.base import Usage
from openbooktranslation.storage.db import connect
from openbooktranslation.storage.errors import UnknownJobError
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import (
    JobStatus,
    Repository,
    StatusCounts,
    TranslationStatus,
)

from .conftest import SAMPLE_IDS

S = TranslationStatus


async def _job(repo: Repository) -> int:
    return (await repo.create_job({"engine": "fake"})).id


# ---------------------------------------------------------------- queries


async def test_documents(repo: Repository) -> None:
    documents = await repo.documents()
    assert [(d.idx, d.href, d.title, d.blocks) for d in documents] == [
        (0, "main-0000", "One", 3),
        (1, "main-0001", "Two", 3),
    ]


async def test_blocks_returns_a_document_in_order(repo: Repository) -> None:
    blocks = await repo.blocks(0)
    assert [b.id for b in blocks] == list(SAMPLE_IDS[:3])
    beta = blocks[2]
    assert beta.document_idx == 0
    assert beta.document_href == "main-0000"
    assert beta.kind == "paragraph"
    assert beta.source == "Beta ⟦1⟧bold⟦/1⟧."
    assert [s.tag for s in beta.spans] == ["em"]
    assert beta.tokens > 0
    assert (beta.status, beta.translation, beta.attempts) == (S.PENDING, None, 0)


async def test_blocks_filters_and_paginates(repo: Repository) -> None:
    job = await _job(repo)
    await repo.mark_in_progress([SAMPLE_IDS[1]], job)
    await repo.save_translations({SAMPLE_IDS[1]: "Alfa."}, "fake", "m", job)

    done = await repo.blocks(0, status=S.DONE)
    assert [(b.id, b.translation, b.engine, b.model) for b in done] == [
        (SAMPLE_IDS[1], "Alfa.", "fake", "m")
    ]
    assert [b.id for b in await repo.blocks(0, status=S.PENDING)] == [
        SAMPLE_IDS[0],
        SAMPLE_IDS[2],
    ]
    assert [b.id for b in await repo.blocks(1, offset=1, limit=1)] == [SAMPLE_IDS[4]]
    assert [b.id for b in await repo.blocks(1, offset=2)] == [SAMPLE_IDS[5]]
    assert await repo.blocks(7) == []


async def test_blocks_rejects_negative_paging(repo: Repository) -> None:
    with pytest.raises(ValueError, match="offset"):
        await repo.blocks(0, offset=-1)
    with pytest.raises(ValueError, match="limit"):
        await repo.blocks(0, limit=-1)


async def test_pending_blocks_includes_failed_and_respects_scope(repo: Repository) -> None:
    job = await _job(repo)
    await repo.mark_in_progress([SAMPLE_IDS[0], SAMPLE_IDS[1], SAMPLE_IDS[3]], job)
    await repo.save_translations({SAMPLE_IDS[0]: "Um"}, "fake", "m", job)
    await repo.mark_failed([SAMPLE_IDS[1]], "boom")
    await repo.edit_translation(SAMPLE_IDS[4], "mine")

    pending = await repo.pending_blocks()
    assert [b.id for b in pending] == [SAMPLE_IDS[1], SAMPLE_IDS[2], SAMPLE_IDS[5]]
    assert pending[0].status is S.FAILED
    assert [b.id for b in await repo.pending_blocks(scope=[1])] == [SAMPLE_IDS[5]]
    assert [b.id for b in await repo.pending_blocks(scope=[])] == []


async def test_progress_counts_overall_and_per_document(repo: Repository) -> None:
    job = await _job(repo)
    await repo.mark_in_progress(list(SAMPLE_IDS[:4]), job)
    await repo.save_translations({SAMPLE_IDS[0]: "a", SAMPLE_IDS[1]: "b"}, "fake", "m", job)
    await repo.mark_failed([SAMPLE_IDS[2]], "boom")
    await repo.edit_translation(SAMPLE_IDS[5], "mine")

    progress = await repo.progress()

    assert progress.overall == StatusCounts(pending=1, in_progress=1, done=2, failed=1, edited=1)
    assert progress.overall.total == 6
    assert [(d.idx, d.counts) for d in progress.documents] == [
        (0, StatusCounts(done=2, failed=1)),
        (1, StatusCounts(pending=1, in_progress=1, edited=1)),
    ]
    assert progress.overall.count(S.DONE) == 2


async def test_project_info(project: Project) -> None:
    info = await project.repo.project_info()
    assert info.slug == project.slug == "one"
    assert info.title == "One"
    assert info.source_format == "md"
    assert info.source_file == "source.md"
    assert info.original_filename == "sample.md"
    assert info.target_language == "pt-BR"
    assert info.created_at == info.updated_at


async def test_writes_touch_the_project_timestamp(repo: Repository) -> None:
    before = (await repo.project_info()).updated_at
    repo.clock = lambda: before + timedelta(minutes=5)
    await repo.edit_translation(SAMPLE_IDS[0], "x")
    assert (await repo.project_info()).updated_at == before + timedelta(minutes=5)


# ---------------------------------------------------------------- jobs


async def test_jobs_lifecycle(repo: Repository) -> None:
    assert await repo.latest_job() is None

    job = await repo.create_job({"engine": {"id": "fake"}, "chunk_tokens": 2000})
    assert job.status is JobStatus.RUNNING
    assert job.config == {"engine": {"id": "fake"}, "chunk_tokens": 2000}
    assert job.finished_at is None

    resume_after = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
    paused = await repo.update_job_status(
        job.id, JobStatus.PAUSED, reason="rate_limited", resume_after=resume_after
    )
    assert (paused.status, paused.reason, paused.resume_after) == (
        JobStatus.PAUSED,
        "rate_limited",
        resume_after,
    )
    assert paused.finished_at is None

    running = await repo.update_job_status(job.id, JobStatus.RUNNING)
    assert (running.reason, running.resume_after) == (None, None)

    done = await repo.update_job_status(job.id, JobStatus.COMPLETED)
    assert done.finished_at is not None
    assert await repo.get_job(job.id) == done

    second = await repo.create_job({}, status=JobStatus.PAUSED)
    assert await repo.latest_job() == second
    assert [j.id for j in await repo.jobs()] == [second.id, job.id]


async def test_create_job_accepts_a_pydantic_snapshot(repo: Repository) -> None:
    job = await repo.create_job(StatusCounts(done=3))
    assert job.config["done"] == 3


async def test_unknown_job_raises(repo: Repository) -> None:
    with pytest.raises(UnknownJobError):
        await repo.get_job(99)
    with pytest.raises(UnknownJobError):
        await repo.update_job_status(99, JobStatus.FAILED)


# ---------------------------------------------------------------- usage


async def test_usage_summaries_per_job_and_overall(repo: Repository) -> None:
    first, second = await _job(repo), await _job(repo)
    await repo.record_usage(
        first,
        "anthropic-api",
        "claude-opus-5-5",
        Usage(input_tokens=100, output_tokens=50, cache_read_tokens=10, cost_usd=0.5),
    )
    await repo.record_usage(
        first, "anthropic-api", "claude-opus-5-5", Usage(input_tokens=1, cache_write_tokens=7)
    )
    await repo.record_usage(second, "fake", None, Usage(input_tokens=1000, output_tokens=900))

    one = await repo.usage_summary(first)
    assert (one.calls, one.input_tokens, one.output_tokens) == (2, 101, 50)
    assert (one.cache_read_tokens, one.cache_write_tokens, one.cost_usd) == (10, 7, 0.5)

    two = await repo.usage_summary(second)
    assert (two.calls, two.input_tokens, two.output_tokens, two.cost_usd) == (1, 1000, 900, None)

    overall = await repo.usage_summary()
    assert (overall.calls, overall.input_tokens, overall.output_tokens) == (3, 1101, 950)
    assert overall.cost_usd == 0.5


async def test_usage_summary_is_empty_without_records(repo: Repository) -> None:
    summary = await repo.usage_summary()
    assert (summary.calls, summary.input_tokens, summary.cost_usd) == (0, 0, None)
    assert (await repo.usage_summary(42)).calls == 0


async def test_usage_without_a_job(repo: Repository) -> None:
    await repo.record_usage(None, "fake", None, Usage(input_tokens=5))
    assert (await repo.usage_summary()).input_tokens == 5


# ---------------------------------------------------------------- concurrency (WAL)


async def test_reads_proceed_during_a_write_transaction(repo: Repository) -> None:
    with closing(connect(repo.path)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE translations SET status = 'done', text = 'x'")

        progresses, (blocks, pending, _, record) = await asyncio.gather(
            asyncio.gather(*(repo.progress() for _ in range(8))),
            asyncio.gather(
                repo.blocks(0),
                repo.pending_blocks(),
                repo.documents(),
                repo.get_translation(SAMPLE_IDS[0]),
            ),
        )

        # Readers see the last committed state, not the open transaction.
        assert all(p.overall.pending == 6 for p in progresses)
        assert len(blocks) == 3
        assert len(pending) == 6
        assert record.status is S.PENDING
        writer.execute("COMMIT")
    assert (await repo.progress()).overall.done == 6


async def test_concurrent_writes_and_reads_do_not_error(repo: Repository) -> None:
    job = await _job(repo)

    async def translate(block_id: str) -> None:
        await repo.mark_in_progress([block_id], job)
        await repo.save_translations({block_id: block_id}, "fake", None, job)

    await asyncio.gather(
        *(translate(block_id) for block_id in SAMPLE_IDS),
        *(repo.progress() for _ in range(12)),
        *(repo.record_usage(job, "fake", None, Usage(input_tokens=1)) for _ in range(6)),
    )

    assert (await repo.progress()).overall.done == 6
    assert (await repo.usage_summary(job)).input_tokens == 6


async def test_failed_write_rolls_back(repo: Repository) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        # Job 999 does not exist: the foreign key rejects the update.
        await repo.mark_in_progress([SAMPLE_IDS[0]], 999)
    assert (await repo.get_translation(SAMPLE_IDS[0])).status is S.PENDING


# ---------------------------------------------------------------- E04 helpers


async def test_translated_before_returns_done_and_edited_of_the_same_document(
    repo: Repository,
) -> None:
    job = await _job(repo)
    a0, a1, a2, b0, b1, _b2 = SAMPLE_IDS
    await repo.mark_in_progress([a0, a1, b0], job)
    await repo.save_translations({a0: "Um", b0: "Dois"}, "fake", "m", job)
    await repo.mark_failed([a1], "boom")
    await repo.edit_translation(a2, "Beta editado")
    await repo.edit_translation(b1, "Gama")

    before_b2 = await repo.translated_before(1, 2, limit=5)
    assert [(r.id, r.translation) for r in before_b2] == [(b0, "Dois"), (b1, "Gama")]
    # Document 0: the failed block is skipped; reading order kept; the limit keeps the latest.
    after_a2 = await repo.translated_before(0, 3, limit=5)
    assert [r.id for r in after_a2] == [a0, a2]
    assert [r.id for r in await repo.translated_before(0, 3, limit=1)] == [a2]
    assert await repo.translated_before(0, 3, limit=0) == []
    assert await repo.translated_before(0, 0, limit=3) == []


async def test_translation_records_in_reading_order(repo: Repository) -> None:
    await repo.edit_translation(SAMPLE_IDS[4], "x")
    records = await repo.translation_records()
    assert [r.block_id for r in records] == list(SAMPLE_IDS)
    assert records[4].status is S.EDITED
    assert records[4].text == "x"
    assert {r.status for r in records[:4]} == {S.PENDING}


async def test_interrupt_running_jobs(repo: Repository) -> None:
    running = await _job(repo)
    paused = await _job(repo)
    await repo.update_job_status(paused, JobStatus.PAUSED, reason="user")
    assert await repo.interrupt_running_jobs() == [running]
    job = await repo.get_job(running)
    assert job.status is JobStatus.INTERRUPTED
    assert job.finished_at is not None
    assert (await repo.get_job(paused)).status is JobStatus.PAUSED
    assert await repo.interrupt_running_jobs() == []


async def test_set_source_sha256(repo: Repository) -> None:
    await repo.set_source_sha256("ab" * 32)
    assert (await repo.project_info()).source_sha256 == "ab" * 32
