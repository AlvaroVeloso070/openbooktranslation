"""The translate stage and runner, driven through the job manager with fake engines."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from openbooktranslation.engines.base import TranslationRequest, TranslationResult
from openbooktranslation.engines.errors import (
    ContentRefused,
    EngineError,
    EngineUnavailable,
    InvalidOutput,
    InvalidOutputReason,
)
from openbooktranslation.engines.fake import FakeEngine, ScriptItem
from openbooktranslation.formats.base import read_book
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.jobs import JobAlreadyRunning
from openbooktranslation.pipeline.runner import PipelineRunner
from openbooktranslation.pipeline.stages.metadata import BookMetadataResult
from openbooktranslation.pipeline.stages.rebuild import export
from openbooktranslation.storage.project import Project, ProjectStore
from openbooktranslation.storage.repository import JobStatus, StatusCounts, TranslationStatus
from tests.helpers.books import BOOKS, build_epub, read_entry
from tests.helpers.engines import HookEngine

from .conftest import ManagerFactory, configure, drain

S = TranslationStatus


def invalid(details: str = "bad") -> InvalidOutput:
    return InvalidOutput(InvalidOutputReason.NOT_JSON, details)


def scripted(*items: ScriptItem) -> FakeEngine:
    """A scripted engine for a job: its first call is the title suggestion (E16), answered
    with no suggestion; the translate requests get ``items``."""
    return FakeEngine("scripted", script=[BookMetadataResult(), *items])


async def run_job(make_manager: ManagerFactory, project: Project, engine: object, **kw: object):
    manager = make_manager(engine, **kw)
    with manager.bus.subscribe() as sub:
        await manager.start(project)
        record = await manager.wait(project)
        events = drain(sub)
    assert record is not None
    return record, events


# ---------------------------------------------------------------- happy path


async def test_full_book_with_prefix_engine(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    engine = HookEngine(prefix="[xx] ")
    record, events = await run_job(make_manager, epub_project, engine)

    assert record.status is JobStatus.COMPLETED
    progress = await epub_project.repo.progress()
    assert progress.overall == StatusCounts(done=25)
    assert len(engine.log) > 6  # several chunks per document
    original = await epub_project.repo.book()
    assert sorted(engine.sent_ids()) == sorted(b.id for b in original.iter_blocks())

    types = [e.type for e in events]
    assert types[0] == "job.started"
    assert types[-1] == "job.completed"
    assert types.count("chunk.completed") == len(engine.log)
    assert events[0].data["total"] == 25
    assert events[-1].data == {"done": 25, "failed": 0, "pending": 0, "total": 25}
    progress_done = [e.data["done"] for e in events if e.type == "job.progress"]
    assert progress_done == sorted(progress_done)
    assert progress_done[-1] == 25

    chunk_tokens = [e.data["tokens"] for e in events if e.type == "chunk.completed"]
    assert all(tokens > 0 for tokens in chunk_tokens)
    assert sum(chunk_tokens) == sum(block.tokens for block in original.iter_blocks())

    usage = await epub_project.repo.usage_summary(record.id)
    assert usage.calls == len(engine.log)
    assert usage.input_tokens > 0

    report = await export(epub_project)
    assert report.translated == 25
    assert report.path.name == "Three Fables of Aesop - Aesop.epub"
    exported = read_book(report.path)
    source_blocks = {b.id: b.source for b in original.iter_blocks()}
    assert {b.id: b.source for b in exported.iter_blocks()} == {
        block_id: "[xx] " + source for block_id, source in source_blocks.items()
    }


async def test_requests_carry_prompt_glossary_context_and_settings(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    configure(md_project, chunk_tokens=8, style_prompt="Be terse.")
    md_project.save_glossary(
        [
            GlossaryEntry(term="Beta", translation="Béta"),
            GlossaryEntry(term="Delta", translation="Delta"),
        ]
    )
    engine = HookEngine()
    record, _ = await run_job(make_manager, md_project, engine)
    assert record.status is JobStatus.COMPLETED

    by_first_id = {req.blocks[0].id: req for req in engine.log}
    beta = next(req for req in engine.log if any("Beta" in b.text for b in req.blocks))
    assert "Be terse." in beta.system
    assert "Beta → Béta" in beta.system
    assert "Delta →" not in beta.system
    assert beta.model == "claude-opus-5-5"
    assert beta.effort == "low"
    # Context: previous translated pairs of the same document only, at most 3.
    first_of_doc1 = by_first_id["0001-00000"]
    assert first_of_doc1.context == []
    last = engine.log[-1]
    assert 0 < len(last.context) <= 3
    assert all(translation.startswith("[xx] ") for _, translation in last.context)
    assert all(not source.startswith("Alpha") for source, _ in last.context)


# ---------------------------------------------------------------- retries and fallbacks


async def test_invalid_output_twice_then_success(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    blocks = await md_project.repo.blocks(0)
    doc0 = [b.id for b in blocks]
    good = {b.id: f"ok {b.source}" for b in blocks}
    engine = scripted(invalid(), invalid(), good)
    manager = make_manager(engine)
    await manager.start(md_project, scope=[0])
    record = await manager.wait(md_project)

    assert record is not None
    assert record.status is JobStatus.COMPLETED
    assert len(engine.requests) == 3
    for block_id in doc0:
        translation = await md_project.repo.get_translation(block_id)
        assert (translation.status, translation.text) == (S.DONE, good[block_id])
        assert translation.attempts == 1  # one claim; retries happen within it
    assert (await md_project.repo.progress()).documents[1].counts == StatusCounts(pending=3)


async def test_persistent_invalid_output_splits_then_fails_then_retries_next_run(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    doc0 = [b.id for b in await md_project.repo.blocks(0)]
    engine = scripted(*[invalid()] * 5)
    manager = make_manager(engine)
    with manager.bus.subscribe() as sub:
        await manager.start(md_project, scope=[0])
        record = await manager.wait(md_project)
        events = drain(sub)

    assert record is not None
    assert record.status is JobStatus.COMPLETED
    # 1 + max_retries (2) attempts on the whole chunk, then one attempt per half.
    assert [[b.id for b in req.blocks] for req in engine.requests] == [
        doc0,
        doc0,
        doc0,
        doc0[:2],
        doc0[2:],
    ]
    for block_id in doc0:
        translation = await md_project.repo.get_translation(block_id)
        assert translation.status is S.FAILED
        assert translation.error is not None
        assert "not_json" in translation.error
    failed_events = [e for e in events if e.type == "chunk.failed"]
    assert [e.data["block_ids"] for e in failed_events] == [doc0[:2], doc0[2:]]
    assert failed_events[0].data["kind"] == "InvalidOutput"
    assert events[-1].data["failed"] == 4

    # The next run retries the failed blocks.
    retry = HookEngine()
    second = make_manager(retry)
    await second.start(md_project, scope=[0])
    await second.wait(md_project)
    assert retry.sent_ids() == doc0
    statuses = {(await md_project.repo.get_translation(i)).status for i in doc0}
    assert statuses == {S.DONE}


async def test_split_fallback_keeps_the_good_half(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    configure(md_project, max_retries=0)
    blocks = await md_project.repo.blocks(0)
    doc0 = [b.id for b in blocks]
    first_half = {b.id: f"fine {b.source}" for b in blocks[:2]}
    engine = scripted(invalid(), first_half, invalid())
    manager = make_manager(engine)
    await manager.start(md_project, scope=[0])
    await manager.wait(md_project)
    statuses = [(await md_project.repo.get_translation(i)).status for i in doc0]
    assert statuses == [S.DONE, S.DONE, S.FAILED, S.FAILED]


async def test_single_block_chunk_fails_without_split(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    configure(md_project, max_retries=1, chunk_tokens=1)
    engine = scripted(invalid(), invalid())
    manager = make_manager(engine)
    await manager.start(md_project, scope=[1])
    # Only the first chunk gets the scripted failures; the script then runs out (EngineError).
    await manager.wait(md_project)
    first = (await md_project.repo.blocks(1))[0].id
    assert len([r for r in engine.requests if r.blocks[0].id == first]) == 2
    assert (await md_project.repo.get_translation(first)).status is S.FAILED


async def test_broken_placeholders_from_the_engine_are_rejected_before_saving(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    configure(md_project, chunk_tokens=1)  # one block per chunk
    alpha = (await md_project.repo.blocks(0))[1]
    assert alpha.source == "Alpha ⟦1⟧bold⟦/1⟧ word."
    broken = TranslationResult(translations={alpha.id: "Alfa negrito palavra."})
    fixed = TranslationResult(translations={alpha.id: "Alfa ⟦1⟧negrito⟦/1⟧ palavra."})

    engine = scripted({"0000-00000": "Um"}, broken, fixed)
    manager = make_manager(engine)
    await manager.start(md_project, scope=[0])
    await manager.wait(md_project)
    translation = await md_project.repo.get_translation(alpha.id)
    assert (translation.status, translation.text) == (S.DONE, "Alfa ⟦1⟧negrito⟦/1⟧ palavra.")
    assert [r.blocks[0].id for r in engine.requests[:3]] == ["0000-00000", alpha.id, alpha.id]


async def test_valid_blocks_are_saved_and_only_the_broken_one_is_retried(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    blocks = await md_project.repo.blocks(0)
    doc0 = [b.id for b in blocks]
    alpha = blocks[1].id
    good = {b.id: f"ok {b.source}" for b in blocks}
    engine = scripted(good | {alpha: "Alfa negrito palavra."}, {alpha: good[alpha]})
    _, events = await run_job(make_manager, md_project, engine)

    # (The second document then finds the script exhausted.)
    assert [[b.id for b in req.blocks] for req in engine.requests][:2] == [doc0, [alpha]]
    first, retry, *_ = engine.requests
    assert first.feedback is None
    assert retry.feedback is not None
    assert retry.feedback.startswith("placeholders: block 0000-00001: missing placeholder ⟦")
    for block_id in doc0:
        translation = await md_project.repo.get_translation(block_id)
        assert (translation.status, translation.text) == (S.DONE, good[block_id])
    completed = [e.data["block_ids"] for e in events if e.type == "chunk.completed"]
    assert completed[:2] == [[b for b in doc0 if b != alpha], [alpha]]


async def test_a_block_that_keeps_failing_fails_alone(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    configure(md_project, max_retries=1)
    blocks = await md_project.repo.blocks(0)
    doc0 = [b.id for b in blocks]
    alpha = blocks[1].id
    # The stage's own span check (a result that skipped the engine's validation).
    broken = TranslationResult(
        translations={b.id: f"ok {b.source}" for b in blocks} | {alpha: "Alfa sem marca."}
    )
    engine = scripted(broken, TranslationResult(translations={alpha: "Ainda sem marca."}))
    manager = make_manager(engine)
    await manager.start(md_project, scope=[0])
    await manager.wait(md_project)

    # No split: only one block was left.
    assert [[b.id for b in req.blocks] for req in engine.requests] == [doc0, [alpha]]
    statuses = [(await md_project.repo.get_translation(i)).status for i in doc0]
    assert statuses == [S.DONE, S.FAILED, S.DONE, S.DONE]
    error = (await md_project.repo.get_translation(alpha)).error
    assert error is not None
    assert "missing placeholder ⟦1⟧" in error


async def test_missing_answers_are_retried_and_the_rest_kept(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    blocks = await md_project.repo.blocks(0)
    doc0 = [b.id for b in blocks]
    good = {b.id: f"ok {b.source}" for b in blocks}
    partial = TranslationResult(translations={k: v for k, v in good.items() if k != doc0[3]})
    engine = scripted(partial, {doc0[3]: good[doc0[3]]})
    manager = make_manager(engine)
    await manager.start(md_project, scope=[0])
    await manager.wait(md_project)

    assert [[b.id for b in req.blocks] for req in engine.requests] == [doc0, [doc0[3]]]
    feedback = engine.requests[1].feedback
    assert feedback == f"missing_ids: missing id: {doc0[3]}"
    statuses = {(await md_project.repo.get_translation(i)).status for i in doc0}
    assert statuses == {S.DONE}


async def test_split_halves_save_their_valid_blocks_too(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    configure(md_project, max_retries=0)
    blocks = await md_project.repo.blocks(0)
    doc0 = [b.id for b in blocks]
    engine = scripted(
        invalid("garbled"),
        {doc0[0]: "Um", doc0[1]: "Alfa sem marca."},  # first half: one valid block
        {doc0[2]: "Beta.", doc0[3]: "Gama."},
    )
    manager = make_manager(engine)
    await manager.start(md_project, scope=[0])
    await manager.wait(md_project)

    assert [[b.id for b in req.blocks] for req in engine.requests] == [
        doc0,
        doc0[:2],
        doc0[2:],
    ]
    assert engine.requests[1].feedback == "not_json: garbled"
    statuses = [(await md_project.repo.get_translation(i)).status for i in doc0]
    assert statuses == [S.DONE, S.FAILED, S.DONE, S.DONE]


def truncated() -> InvalidOutput:
    return InvalidOutput(InvalidOutputReason.TRUNCATED, "the answer hit the length limit")


async def test_a_truncated_half_is_split_again_down_to_single_blocks(
    md_project: Project, make_manager: ManagerFactory
) -> None:
    configure(md_project, max_retries=0)
    blocks = await md_project.repo.blocks(0)
    doc0 = [b.id for b in blocks]
    engine = scripted(
        truncated(),  # the whole chunk
        {doc0[0]: "Um", doc0[1]: "Alfa ⟦1⟧negrito⟦/1⟧ palavra."},  # first half
        truncated(),  # second half: split again
        {doc0[2]: "Beta."},
        truncated(),  # a single block is not split: it fails
    )
    manager = make_manager(engine)
    await manager.start(md_project, scope=[0])
    await manager.wait(md_project)

    assert [[b.id for b in req.blocks] for req in engine.requests] == [
        doc0,
        doc0[:2],
        doc0[2:],
        [doc0[2]],
        [doc0[3]],
    ]
    statuses = [(await md_project.repo.get_translation(i)).status for i in doc0]
    assert statuses == [S.DONE, S.DONE, S.DONE, S.FAILED]


NESTED_MD = "# One\n\nIt ***was*** rough.\n\nAfter it.\n"


async def test_nested_placeholders_are_sent_folded_and_saved_unfolded(
    store: ProjectStore, tmp_path: Path, make_manager: ManagerFactory
) -> None:
    source = tmp_path / "in" / "nested.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(NESTED_MD, encoding="utf-8")
    project = await store.create_project(source, "pt-BR")
    configure(project, chunk_tokens=1)  # one block per chunk: the last one gets context
    _, nested, after = await project.repo.blocks(0)
    assert nested.source == "It ⟦1⟧⟦2⟧was⟦/2⟧⟦/1⟧ rough."
    engine = HookEngine()  # answers "[xx] " + the text it was sent

    await run_job(make_manager, project, engine)

    sent = {block.id: block.text for req in engine.log for block in req.blocks}
    assert sent[nested.id] == "It ⟦1⟧was⟦/1⟧ rough."
    [last] = [req for req in engine.log if req.blocks[0].id == after.id]
    assert ("It ⟦1⟧was⟦/1⟧ rough.", "[xx] It ⟦1⟧was⟦/1⟧ rough.") in last.context
    translation = await project.repo.get_translation(nested.id)
    assert translation.text == "[xx] It ⟦1⟧⟦2⟧was⟦/2⟧⟦/1⟧ rough."


PAGE_MARKER = '<a id="Page_13" class="pageno" title="13"/>'


async def test_invisible_placeholders_are_not_sent_and_come_back_in_the_book(
    store: ProjectStore, tmp_path: Path, make_manager: ManagerFactory
) -> None:
    fable = (BOOKS / "public-domain-short" / "OEBPS" / "fable1.xhtml").read_text(encoding="utf-8")
    fable = fable.replace("high above the garden", f"high above {PAGE_MARKER}the garden")
    epub = build_epub(
        "public-domain-short", tmp_path / "in" / "pages.epub", {"OEBPS/fable1.xhtml": fable}
    )
    project = await store.create_project(epub, "pt-BR")
    configure(project, chunk_tokens=60)
    blocks = (await project.repo.book()).iter_blocks()
    [marked] = [b for b in blocks if "high above" in b.source]
    assert "high above ⟦1/⟧the garden" in marked.source
    engine = HookEngine(prefix="[xx] ")  # answers with the text it was sent: no marker

    record, _ = await run_job(make_manager, project, engine)

    assert record.status is JobStatus.COMPLETED
    sent = {block.id: block.text for req in engine.log for block in req.blocks}
    assert "⟦" not in sent[marked.id]
    assert "high above the garden" in sent[marked.id]
    translation = await project.repo.get_translation(marked.id)
    assert translation.status is S.DONE
    assert translation.text is not None
    assert "⟦1/⟧the garden" in translation.text
    report = await export(project)
    assert PAGE_MARKER.replace("/>", "") in read_entry(report.path, "OEBPS/fable1.xhtml").decode()


@pytest.mark.parametrize(
    "error",
    [
        EngineUnavailable("claude crashed"),
        ContentRefused(category="cyber"),
        EngineError("something else"),
    ],
)
async def test_other_engine_errors_fail_the_chunk_and_the_job_goes_on(
    md_project: Project, make_manager: ManagerFactory, error: EngineError
) -> None:
    async def hook(call: int, req: TranslationRequest) -> None:
        if call == 1:
            raise error

    engine = HookEngine(hook)
    record, events = await run_job(make_manager, md_project, engine)

    assert record.status is JobStatus.COMPLETED
    assert len(engine.log) == 2  # no retry for these errors
    counts = (await md_project.repo.progress()).overall
    assert counts == StatusCounts(failed=4, done=3)
    failed = next(e for e in events if e.type == "chunk.failed")
    assert failed.data["error"] == error.message
    assert failed.data["kind"] == type(error).__name__
    assert record.reason is None


# ---------------------------------------------------------------- edited blocks


async def test_edited_blocks_are_never_sent_or_overwritten(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    repo = epub_project.repo
    blocks = (await repo.book()).iter_blocks()
    edited_before = [blocks[1].id, blocks[10].id]
    for block_id in edited_before:
        await repo.edit_translation(block_id, f"my edit of {block_id}")
    pending = await repo.pending_blocks()
    later_block = pending[-1].id  # its chunk comes last
    manager_box: list[object] = []

    async def hook(call: int, req: TranslationRequest) -> None:
        if call == 1:
            # The user edits a block of this in-flight chunk and a block of a later chunk.
            await repo.edit_translation(req.blocks[0].id, "edited while in flight")
            await repo.edit_translation(later_block, "edited before its chunk")
            manager_box.append(req.blocks[0].id)

    engine = HookEngine(hook)
    record, _ = await run_job(make_manager, epub_project, engine)

    assert record.status is JobStatus.COMPLETED
    sent = engine.sent_ids()
    assert not set(edited_before) & set(sent)
    assert later_block not in sent
    for block_id in edited_before:
        translation = await repo.get_translation(block_id)
        assert (translation.status, translation.text) == (S.EDITED, f"my edit of {block_id}")
    in_flight = await repo.get_translation(str(manager_box[0]))
    assert (in_flight.status, in_flight.text) == (S.EDITED, "edited while in flight")
    later = await repo.get_translation(later_block)
    assert (later.status, later.text) == (S.EDITED, "edited before its chunk")
    assert (await repo.progress()).overall == StatusCounts(done=21, edited=4)


async def test_a_chunk_whose_blocks_were_all_edited_is_skipped(md_project: Project) -> None:
    repo = md_project.repo
    config = md_project.load_pipeline()
    job = await repo.create_job({})
    engine = HookEngine()
    runner = PipelineRunner(
        repo=repo, engine=engine, config=config, glossary=[], job_id=job.id, emit=lambda *_: None
    )
    # Plan the chunks, then edit every block of document 0 before the runner claims them.
    real_pending = repo.pending_blocks

    async def pending_then_edit(scope: object = None) -> list:
        blocks = await real_pending(scope)  # type: ignore[arg-type]
        for block in blocks:
            if block.document_idx == 0:
                await repo.edit_translation(block.id, "mine")
        return blocks

    repo.pending_blocks = pending_then_edit  # type: ignore[method-assign]
    assert await runner.run() == "completed"
    assert all(not block_id.startswith("0000-") for block_id in engine.sent_ids())
    assert (await repo.progress()).overall == StatusCounts(edited=4, done=3)


# ---------------------------------------------------------------- concurrency


async def test_concurrency_limits_in_flight_calls(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    configure(epub_project, chunk_tokens=60, concurrency=2)
    both_in_flight = asyncio.Event()

    async def hook(call: int, req: TranslationRequest) -> None:
        if engine.in_flight >= 2:
            both_in_flight.set()
        if call == 1:
            await asyncio.wait_for(both_in_flight.wait(), 10)
        for _ in range(3):
            await asyncio.sleep(0)

    engine = HookEngine(hook)
    manager = make_manager(engine)
    await manager.start(epub_project)
    with pytest.raises(JobAlreadyRunning):
        await manager.start(epub_project)
    with pytest.raises(JobAlreadyRunning):
        await manager.resume(epub_project)
    record = await manager.wait(epub_project)

    assert record is not None
    assert record.status is JobStatus.COMPLETED
    assert engine.peak == 2
    assert (await epub_project.repo.progress()).overall == StatusCounts(done=25)


async def test_concurrency_one_is_sequential(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    async def hook(call: int, req: TranslationRequest) -> None:
        for _ in range(3):
            await asyncio.sleep(0)

    engine = HookEngine(hook)
    await run_job(make_manager, epub_project, engine)
    assert engine.peak == 1
    # Sequential: chunks are sent in reading order.
    sent = engine.sent_ids()
    assert sent == sorted(sent)


def previous_block_context(engine: HookEngine, order: list[str]) -> dict[str, bool]:
    """For every request but a document's first: whether its context ends with the block just
    before it (as it was sent)."""
    sent = {block.id: block.text for req in engine.log for block in req.blocks}
    result: dict[str, bool] = {}
    for req in engine.log:
        first = req.blocks[0].id
        position = order.index(first)
        if position == 0 or order[position - 1][:4] != first[:4]:
            continue  # a document's first chunk has no context
        result[first] = bool(req.context) and req.context[-1][0] == sent[order[position - 1]]
    return result


async def test_parallel_workers_translate_different_chapters(
    epub_project: Project, make_manager: ManagerFactory
) -> None:
    configure(epub_project, chunk_tokens=60, concurrency=3)
    in_flight: list[str] = []
    overlaps: list[str] = []
    all_busy = asyncio.Event()

    async def hook(call: int, req: TranslationRequest) -> None:
        document = req.blocks[0].id[:4]
        if document in in_flight:
            overlaps.append(document)
        in_flight.append(document)
        if engine.in_flight >= 3:
            all_busy.set()
        if call <= 2:  # hold the first calls until three are in flight
            await asyncio.wait_for(all_busy.wait(), 10)
        for _ in range(3):
            await asyncio.sleep(0)
        in_flight.remove(document)

    engine = HookEngine(hook)
    record, _ = await run_job(make_manager, epub_project, engine)

    assert record.status is JobStatus.COMPLETED
    assert engine.peak == 3
    assert overlaps == []  # never two chunks of one chapter at once
    order = [b.id for b in (await epub_project.repo.book()).iter_blocks()]
    with_context = previous_block_context(engine, order)
    assert with_context  # several chunks per chapter
    assert all(with_context.values())
    assert (await epub_project.repo.progress()).overall == StatusCounts(done=25)


async def test_a_single_long_chapter_is_split_between_idle_workers(
    store: ProjectStore, tmp_path: Path, make_manager: ManagerFactory
) -> None:
    source = tmp_path / "in" / "long.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    paragraphs = "\n\n".join(f"Paragraph number {n}." for n in range(12))
    source.write_text(f"# Only\n\n{paragraphs}\n", encoding="utf-8")
    project = await store.create_project(source, "pt-BR")
    configure(project, chunk_tokens=1, concurrency=2)  # 13 one-block chunks, one document
    order = [b.id for b in await project.repo.blocks(0)]
    both_busy = asyncio.Event()
    sent = {block_id: asyncio.Event() for block_id in order}

    async def hook(call: int, req: TranslationRequest) -> None:
        position = order.index(req.blocks[0].id)
        sent[req.blocks[0].id].set()
        if engine.in_flight >= 2:
            both_busy.set()
        if call == 1:
            await asyncio.wait_for(both_busy.wait(), 10)
        # Keep the two halves in step (1..6 against 7..12): unchecked, one worker could finish
        # its half while the other still had four chunks left, and that rest would rightly be
        # split again (the race made this test flaky in CI).
        partner = position + 6 if 1 < position < 7 else position - 7 if position > 7 else None
        if partner is not None:
            await asyncio.wait_for(sent[order[partner]].wait(), 10)

    engine = HookEngine(hook)
    record, _ = await run_job(make_manager, project, engine)

    assert record.status is JobStatus.COMPLETED
    assert engine.peak == 2
    with_context = previous_block_context(engine, order)
    # The second worker starts halfway through: only that chunk misses the text before it.
    assert [block_id for block_id, ok in with_context.items() if not ok] == [order[7]]
    assert (await project.repo.progress()).overall == StatusCounts(done=13)


async def run_runner(project: Project, engine: HookEngine, clock: list[float]) -> list[dict]:
    """Run the translate stage alone with a fake clock; the ``chunk.completed`` data."""
    job = await project.repo.create_job({})
    events: list[tuple[str, dict]] = []
    runner = PipelineRunner(
        repo=project.repo,
        engine=engine,
        config=project.load_pipeline(),
        glossary=[],
        job_id=job.id,
        emit=lambda type, data: events.append((type, data)),
        clock=lambda: clock[0],
    )
    assert await runner.run() == "completed"
    return [data for type, data in events if type == "chunk.completed"]


async def test_chunks_report_their_workers_time_for_the_speed(md_project: Project) -> None:
    configure(md_project, chunk_tokens=1)  # 7 one-block chunks, one worker
    clock = [100.0]

    async def hook(call: int, req: TranslationRequest) -> None:
        clock[0] += 5  # every call takes 5 s
        if call == 2:
            raise EngineUnavailable("down")  # its time goes to the next chunk done

    completed = await run_runner(md_project, HookEngine(hook), clock)

    assert [data["elapsed_ms"] for data in completed] == [5000, 10_000, 5000, 5000, 5000, 5000]
    assert {data["workers"] for data in completed} == {1}


async def test_parallel_chunks_report_how_many_workers_run(md_project: Project) -> None:
    configure(md_project, concurrency=2)  # one chunk per document, two workers
    clock = [0.0]
    both = asyncio.Event()

    async def hook(call: int, req: TranslationRequest) -> None:
        if engine.in_flight == 2:
            both.set()
        await asyncio.wait_for(both.wait(), 10)
        clock[0] += 30

    engine = HookEngine(hook)
    completed = await run_runner(md_project, engine, clock)

    # Both workers were busy for the first answer; the speed is 2 * tokens / elapsed.
    assert completed[0]["workers"] == 2
    assert completed[0]["elapsed_ms"] in {30_000, 60_000}
    assert all(data["workers"] in {1, 2} for data in completed)
