"""Random sequences of state-machine operations never break the invariants.

The machine keeps a model of every block's ``(status, text)`` and applies the transition table
from ``test_state_machine.py``. After every step it checks that the database matches the model,
that an ``edited`` block's text only ever changes through ``edit_translation`` (and only leaves
``edited`` through the user's ``requeue``), and that the status counts always sum to the number
of blocks.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule

from openbooktranslation.storage.errors import InvalidTransition
from openbooktranslation.storage.project import ProjectStore
from openbooktranslation.storage.repository import Repository, TranslationStatus

from .conftest import SAMPLE_IDS, write_sample

S = TranslationStatus
ids_strategy = st.lists(st.sampled_from(SAMPLE_IDS), min_size=1, max_size=4, unique=True)
texts = st.text(alphabet="abcxyz ⟦⟧/1", max_size=8)


class TranslationStateMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.tmp = Path(tempfile.mkdtemp(prefix="obt-stateful-"))
        self.runner = asyncio.Runner()
        store = ProjectStore(self.tmp / "data")
        project = self.run(store.create_project(write_sample(self.tmp / "in"), "fr"))
        self.repo: Repository = project.repo
        self.model: dict[str, tuple[TranslationStatus, str | None]] = dict.fromkeys(
            SAMPLE_IDS, (S.PENDING, None)
        )
        self.edited: dict[str, str] = {}
        self.job = 0

    def run[T](self, coro: Coroutine[Any, Any, T]) -> T:
        return self.runner.run(coro)

    def teardown(self) -> None:
        self.runner.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    @initialize()
    def start_job(self) -> None:
        self.job = self.run(self.repo.create_job({"engine": "fake"})).id

    def _expect_illegal(self, ids: list[str], legal: set[TranslationStatus]) -> bool:
        return any(self.model[i][0] not in legal for i in ids)

    @rule(ids=ids_strategy)
    def mark_in_progress(self, ids: list[str]) -> None:
        if self._expect_illegal(ids, {S.PENDING, S.FAILED}):
            try:
                self.run(self.repo.mark_in_progress(ids, self.job))
            except InvalidTransition:
                return
            raise AssertionError("expected InvalidTransition")
        self.run(self.repo.mark_in_progress(ids, self.job))
        for i in ids:
            self.model[i] = (S.IN_PROGRESS, self.model[i][1])

    @rule(ids=ids_strategy, text=texts)
    def save_translations(self, ids: list[str], text: str) -> None:
        batch = {i: f"{text}:{i}" for i in ids}
        if self._expect_illegal(ids, {S.IN_PROGRESS, S.EDITED}):
            try:
                self.run(self.repo.save_translations(batch, "fake", "m", self.job))
            except InvalidTransition:
                return
            raise AssertionError("expected InvalidTransition")
        saved = self.run(self.repo.save_translations(batch, "fake", "m", self.job))
        assert saved == [i for i in ids if self.model[i][0] is S.IN_PROGRESS]
        for i in saved:
            self.model[i] = (S.DONE, batch[i])

    @rule(ids=ids_strategy)
    def mark_failed(self, ids: list[str]) -> None:
        if self._expect_illegal(ids, {S.IN_PROGRESS, S.EDITED}):
            try:
                self.run(self.repo.mark_failed(ids, "boom"))
            except InvalidTransition:
                return
            raise AssertionError("expected InvalidTransition")
        failed = self.run(self.repo.mark_failed(ids, "boom"))
        assert failed == [i for i in ids if self.model[i][0] is S.IN_PROGRESS]
        for i in failed:
            self.model[i] = (S.FAILED, self.model[i][1])

    @rule(block_id=st.sampled_from(SAMPLE_IDS), text=texts)
    def edit(self, block_id: str, text: str) -> None:
        self.run(self.repo.edit_translation(block_id, text))
        self.model[block_id] = (S.EDITED, text)
        self.edited[block_id] = text

    @rule(ids=ids_strategy)
    def requeue(self, ids: list[str]) -> None:
        if self._expect_illegal(ids, {S.PENDING, S.DONE, S.FAILED, S.EDITED}):
            try:
                self.run(self.repo.requeue(ids))
            except InvalidTransition:
                return
            raise AssertionError("expected InvalidTransition")
        moved = self.run(self.repo.requeue(ids))
        assert moved == [i for i in ids if self.model[i][0] is not S.PENDING]
        for i in moved:
            self.model[i] = (S.PENDING, self.model[i][1])
            # A user-driven requeue (retranslate) is the only way out of `edited` besides an
            # edit; the pipeline still never overwrites an edit by itself.
            self.edited.pop(i, None)

    @rule()
    def reset_stale(self) -> None:
        stale = [i for i, (status, _) in self.model.items() if status is S.IN_PROGRESS]
        assert self.run(self.repo.reset_stale_in_progress()) == len(stale)
        for i in stale:
            self.model[i] = (S.PENDING, self.model[i][1])

    @rule()
    def new_job(self) -> None:
        self.job = self.run(self.repo.create_job({"engine": "fake"})).id

    @invariant()
    def database_matches_the_model(self) -> None:
        for block_id, (status, text) in self.model.items():
            record = self.run(self.repo.get_translation(block_id))
            assert (record.status, record.text) == (status, text), block_id

    @invariant()
    def edited_blocks_are_never_overwritten(self) -> None:
        for block_id, text in self.edited.items():
            record = self.run(self.repo.get_translation(block_id))
            assert record.status is S.EDITED
            assert record.text == text

    @invariant()
    def counts_sum_to_the_total(self) -> None:
        progress = self.run(self.repo.progress())
        assert progress.overall.total == len(SAMPLE_IDS)
        assert sum(progress.overall.model_dump(exclude={"total"}).values()) == len(SAMPLE_IDS)
        assert sum(d.counts.total for d in progress.documents) == len(SAMPLE_IDS)
        for status in TranslationStatus:
            expected = sum(1 for s, _ in self.model.values() if s is status)
            assert progress.overall.count(status) == expected


TranslationStateMachine.TestCase.settings = settings(
    max_examples=60, stateful_step_count=25, deadline=None
)
test_translation_state_machine = TranslationStateMachine.TestCase
