"""The per-project lock file."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from openbooktranslation.storage.errors import ProjectLockedError
from openbooktranslation.storage.lock import ProjectLock


def test_a_second_lock_on_the_same_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "book" / ".lock"
    path.parent.mkdir()
    first = ProjectLock(path).acquire()

    with pytest.raises(ProjectLockedError) as excinfo:
        ProjectLock(path, "my-book").acquire()

    assert excinfo.value.slug == "my-book"
    assert excinfo.value.pid == os.getpid()
    assert f"pid {os.getpid()}" in str(excinfo.value)
    first.release()
    ProjectLock(path).acquire().release()


def test_the_lock_is_a_context_manager_and_release_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / ".lock"
    lock = ProjectLock(path, "x")

    with lock:
        assert lock.held
        assert lock.acquire() is lock  # already held: no second lock
    assert not lock.held
    lock.release()
    with ProjectLock(path):
        pass


def test_the_slug_defaults_to_the_folder_name(tmp_path: Path) -> None:
    folder = tmp_path / "alice"
    folder.mkdir()
    with ProjectLock(folder / ".lock"), pytest.raises(ProjectLockedError, match="alice"):
        ProjectLock(folder / ".lock").acquire()


def test_an_unreadable_holder_is_reported_without_a_pid(tmp_path: Path) -> None:
    path = tmp_path / ".lock"
    with ProjectLock(path):
        path.write_text("garbage", encoding="utf-8")
        with pytest.raises(ProjectLockedError) as excinfo:
            ProjectLock(path, "x").acquire()
    assert excinfo.value.pid is None
    assert "in use by another process;" in str(excinfo.value)
