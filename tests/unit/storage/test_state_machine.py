"""The translation state machine (architecture §3), one transition at a time.

Legal transitions (``requeue`` is the user's retranslate action):

| from        | mark_in_progress | save_translations | mark_failed | edit   | reset   | requeue |
|-------------|------------------|-------------------|-------------|--------|---------|---------|
| pending     | in_progress      | raise             | raise       | edited | -       | -       |
| in_progress | raise            | done              | failed      | edited | pending | raise   |
| done        | raise            | raise             | raise       | edited | -       | pending |
| failed      | in_progress      | raise             | raise       | edited | -       | pending |
| edited      | raise            | skipped           | skipped     | edited | -       | pending |

(``reset`` is ``reset_stale_in_progress``; ``-``: left unchanged.)
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest

from openbooktranslation.storage.errors import InvalidTransition, UnknownBlockError
from openbooktranslation.storage.repository import Repository, TranslationStatus

from .conftest import SAMPLE_IDS

S = TranslationStatus
BLOCK = SAMPLE_IDS[1]
OTHER = SAMPLE_IDS[2]


async def _job(repo: Repository) -> int:
    return (await repo.create_job({"engine": "fake"})).id


async def bring_to(repo: Repository, block_id: str, status: TranslationStatus) -> None:
    """Drive ``block_id`` from ``pending`` to ``status`` through legal transitions."""
    job = await _job(repo)
    if status is S.PENDING:
        return
    if status is S.EDITED:
        await repo.edit_translation(block_id, "edited text")
        return
    await repo.mark_in_progress([block_id], job)
    if status is S.DONE:
        await repo.save_translations({block_id: "translated"}, "fake", "m", job)
    elif status is S.FAILED:
        await repo.mark_failed([block_id], "boom")


async def status_of(repo: Repository, block_id: str) -> TranslationStatus:
    return (await repo.get_translation(block_id)).status


async def test_import_starts_every_block_pending(repo: Repository) -> None:
    for block_id in SAMPLE_IDS:
        record = await repo.get_translation(block_id)
        assert record.status is S.PENDING
        assert record.text is None
        assert record.attempts == 0


# ---------------------------------------------------------------- mark_in_progress


@pytest.mark.parametrize("start", [S.PENDING, S.FAILED])
async def test_mark_in_progress_is_legal_from_pending_and_failed(
    repo: Repository, start: TranslationStatus
) -> None:
    await bring_to(repo, BLOCK, start)
    attempts = (await repo.get_translation(BLOCK)).attempts
    job = await _job(repo)

    await repo.mark_in_progress([BLOCK], job)

    record = await repo.get_translation(BLOCK)
    assert record.status is S.IN_PROGRESS
    assert record.job_id == job
    assert record.attempts == attempts + 1


@pytest.mark.parametrize("start", [S.IN_PROGRESS, S.DONE, S.EDITED])
async def test_mark_in_progress_is_illegal_from_other_states(
    repo: Repository, start: TranslationStatus
) -> None:
    await bring_to(repo, BLOCK, start)
    with pytest.raises(InvalidTransition) as excinfo:
        await repo.mark_in_progress([OTHER, BLOCK], await _job(repo))
    assert excinfo.value.offending == {BLOCK: start}
    # The batch is atomic: the legal block was not touched either.
    assert await status_of(repo, OTHER) is S.PENDING
    assert await status_of(repo, BLOCK) is start


# ---------------------------------------------------------------- save_translations


async def test_save_translations_moves_in_progress_to_done(repo: Repository) -> None:
    job = await _job(repo)
    await repo.mark_in_progress([BLOCK, OTHER], job)

    saved = await repo.save_translations(
        {BLOCK: "Alfa.", OTHER: "Beta ⟦1⟧negrito⟦/1⟧."}, "fake", "fake-model", job
    )

    assert saved == [BLOCK, OTHER]
    record = await repo.get_translation(OTHER)
    assert record.status is S.DONE
    assert record.text == "Beta ⟦1⟧negrito⟦/1⟧."
    assert record.engine == "fake"
    assert record.model == "fake-model"
    assert record.job_id == job
    assert record.error is None
    assert record.updated_at is not None


@pytest.mark.parametrize("start", [S.PENDING, S.DONE, S.FAILED])
async def test_save_translations_is_illegal_unless_in_progress(
    repo: Repository, start: TranslationStatus
) -> None:
    await bring_to(repo, BLOCK, start)
    job = await _job(repo)
    await repo.mark_in_progress([OTHER], job)
    before = await repo.get_translation(BLOCK)

    with pytest.raises(InvalidTransition) as excinfo:
        await repo.save_translations({OTHER: "x", BLOCK: "y"}, "fake", None, job)

    assert excinfo.value.offending == {BLOCK: start}
    assert await repo.get_translation(BLOCK) == before
    assert await status_of(repo, OTHER) is S.IN_PROGRESS


async def test_edited_survives_save_translations(repo: Repository) -> None:
    job = await _job(repo)
    await repo.mark_in_progress([BLOCK, OTHER], job)
    # The user edits a block while its chunk is in flight.
    await repo.edit_translation(BLOCK, "my wording")

    saved = await repo.save_translations({BLOCK: "machine", OTHER: "machine"}, "fake", "m", job)

    assert saved == [OTHER]
    record = await repo.get_translation(BLOCK)
    assert record.status is S.EDITED
    assert record.text == "my wording"
    assert await status_of(repo, OTHER) is S.DONE


async def test_edited_from_done_survives_save_translations(repo: Repository) -> None:
    await bring_to(repo, BLOCK, S.EDITED)
    saved = await repo.save_translations({BLOCK: "machine"}, "fake", "m", await _job(repo))
    assert saved == []
    assert (await repo.get_translation(BLOCK)).text == "edited text"


# ---------------------------------------------------------------- mark_failed


async def test_mark_failed_moves_in_progress_to_failed(repo: Repository) -> None:
    job = await _job(repo)
    await repo.mark_in_progress([BLOCK], job)

    failed = await repo.mark_failed([BLOCK], "invalid output: placeholders")

    assert failed == [BLOCK]
    record = await repo.get_translation(BLOCK)
    assert record.status is S.FAILED
    assert record.error == "invalid output: placeholders"


@pytest.mark.parametrize("start", [S.PENDING, S.DONE, S.FAILED])
async def test_mark_failed_is_illegal_unless_in_progress(
    repo: Repository, start: TranslationStatus
) -> None:
    await bring_to(repo, BLOCK, start)
    with pytest.raises(InvalidTransition):
        await repo.mark_failed([BLOCK], "boom")
    assert await status_of(repo, BLOCK) is start


async def test_mark_failed_skips_edited_blocks(repo: Repository) -> None:
    job = await _job(repo)
    await repo.mark_in_progress([BLOCK, OTHER], job)
    await repo.edit_translation(BLOCK, "mine")

    assert await repo.mark_failed([BLOCK, OTHER], "boom") == [OTHER]

    record = await repo.get_translation(BLOCK)
    assert (record.status, record.text, record.error) == (S.EDITED, "mine", None)


async def test_failed_then_retried_clears_the_error(repo: Repository) -> None:
    await bring_to(repo, BLOCK, S.FAILED)
    job = await _job(repo)
    await repo.mark_in_progress([BLOCK], job)
    await repo.save_translations({BLOCK: "ok"}, "fake", "m", job)
    record = await repo.get_translation(BLOCK)
    assert (record.status, record.error, record.attempts) == (S.DONE, None, 2)


# ---------------------------------------------------------------- edit_translation


@pytest.mark.parametrize("start", list(TranslationStatus))
async def test_edit_is_legal_from_every_state(repo: Repository, start: TranslationStatus) -> None:
    await bring_to(repo, BLOCK, start)
    await repo.edit_translation(BLOCK, "hand-written")
    record = await repo.get_translation(BLOCK)
    assert (record.status, record.text) == (S.EDITED, "hand-written")


# ---------------------------------------------------------------- reset_stale_in_progress


async def test_reset_stale_in_progress_goes_back_to_pending(repo: Repository) -> None:
    for status, block_id in zip(list(TranslationStatus), SAMPLE_IDS, strict=False):
        await bring_to(repo, block_id, status)
    await repo.mark_in_progress([SAMPLE_IDS[-1]], await _job(repo))

    assert await repo.reset_stale_in_progress() == 2

    statuses = [await status_of(repo, block_id) for block_id in SAMPLE_IDS]
    assert statuses == [S.PENDING, S.PENDING, S.DONE, S.FAILED, S.EDITED, S.PENDING]
    assert await repo.reset_stale_in_progress() == 0


# ---------------------------------------------------------------- requeue (user retranslate)


@pytest.mark.parametrize("start", [S.DONE, S.FAILED, S.EDITED])
async def test_requeue_moves_finished_blocks_back_to_pending(
    repo: Repository, start: TranslationStatus
) -> None:
    await bring_to(repo, BLOCK, start)
    before = await repo.get_translation(BLOCK)

    assert await repo.requeue([BLOCK, BLOCK]) == [BLOCK]

    record = await repo.get_translation(BLOCK)
    assert record.status is S.PENDING
    assert record.error is None
    # The previous text and the attempt count stay until a new translation is saved.
    assert (record.text, record.attempts) == (before.text, before.attempts)


async def test_requeue_leaves_pending_blocks_alone(repo: Repository) -> None:
    await bring_to(repo, BLOCK, S.DONE)
    before = await repo.get_translation(OTHER)

    assert await repo.requeue([OTHER, BLOCK]) == [BLOCK]
    assert await repo.get_translation(OTHER) == before
    assert await repo.requeue([]) == []


async def test_requeue_is_illegal_for_blocks_in_progress(repo: Repository) -> None:
    await bring_to(repo, OTHER, S.DONE)
    await repo.mark_in_progress([BLOCK], await _job(repo))

    with pytest.raises(InvalidTransition) as excinfo:
        await repo.requeue([OTHER, BLOCK])

    assert excinfo.value.offending == {BLOCK: S.IN_PROGRESS}
    assert await status_of(repo, OTHER) is S.DONE  # atomic


async def test_get_block_returns_the_block_with_its_state(repo: Repository) -> None:
    await bring_to(repo, OTHER, S.DONE)

    block = await repo.get_block(OTHER)

    assert (block.id, block.document_idx, block.status) == (OTHER, 0, S.DONE)
    assert block.translation == "translated"
    assert block.spans
    assert block.source == "Beta ⟦1⟧bold⟦/1⟧."


# ---------------------------------------------------------------- unknown ids and no-ops


Operation = Callable[[Repository, int], Awaitable[object]]
OPERATIONS: dict[str, Operation] = {
    "mark_in_progress": lambda repo, job: repo.mark_in_progress(["nope"], job),
    "save_translations": lambda repo, job: repo.save_translations({"nope": "x"}, "f", None, job),
    "mark_failed": lambda repo, _job: repo.mark_failed(["nope"], "boom"),
    "edit_translation": lambda repo, _job: repo.edit_translation("nope", "x"),
    "get_translation": lambda repo, _job: repo.get_translation("nope"),
    "get_block": lambda repo, _job: repo.get_block("nope"),
    "requeue": lambda repo, _job: repo.requeue(["nope"]),
}


@pytest.mark.parametrize("operation", OPERATIONS)
async def test_unknown_block_ids_raise(repo: Repository, operation: str) -> None:
    with pytest.raises(UnknownBlockError):
        await OPERATIONS[operation](repo, await _job(repo))


async def test_empty_batches_are_no_ops(repo: Repository) -> None:
    job = await _job(repo)
    await repo.mark_in_progress([], job)
    assert await repo.save_translations({}, "fake", None, job) == []
    assert await repo.mark_failed([], "boom") == []
    assert (await repo.progress()).overall.pending == len(SAMPLE_IDS)


async def test_duplicate_ids_are_marked_once(repo: Repository) -> None:
    job = await _job(repo)
    await repo.mark_in_progress([BLOCK, BLOCK], job)
    assert (await repo.get_translation(BLOCK)).attempts == 1


def test_invalid_transition_message_names_the_blocks() -> None:
    error = InvalidTransition("save_translations", {"0000-00001": S.PENDING})
    assert "save_translations" in str(error)
    assert "0000-00001 (pending)" in str(error)
