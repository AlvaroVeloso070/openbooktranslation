"""A per-project lock file, so two processes never run jobs on the same project at once.

``obt serve`` and ``obt translate`` both drive projects through a
:class:`~openbooktranslation.pipeline.jobs.JobManager`. Each manager treats a job left
``running`` as the leftover of a crash and recovers it, so without a lock one process would
"recover" (interrupt) the other's live job. The job manager holds this lock while a job runs and
while it recovers or changes a project's job state.

The lock is an OS advisory lock on ``<project>/.lock`` (``flock`` on POSIX, ``msvcrt.locking``
on Windows). The OS releases it when the process dies, so a crash never leaves a stale lock.
Locks are per open file: two :class:`ProjectLock` objects for the same file conflict even in
one process.

The file holds the pid of the holder, for the error message other processes show. Windows locks
are mandatory byte-range locks (a locked byte cannot be read by anyone else), so there the lock
is taken on a byte far past the pid, beyond the end of the file.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import TracebackType

from openbooktranslation.storage.errors import ProjectLockedError

_WINDOWS_LOCK_OFFSET = 1 << 30
"""The byte locked on Windows (``msvcrt.locking`` locks from the current position)."""

if sys.platform == "win32":  # pragma: no cover - Windows only (the Windows CI job runs it)
    import msvcrt

    def _try_lock(fd: int) -> bool:
        os.lseek(fd, _WINDOWS_LOCK_OFFSET, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        finally:
            os.lseek(fd, 0, os.SEEK_SET)
        return True

    def _unlock(fd: int) -> None:
        os.lseek(fd, _WINDOWS_LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


class ProjectLock:
    """An exclusive, non-blocking lock on one project folder."""

    def __init__(self, path: Path, slug: str = "") -> None:
        self.path = path
        self.slug = slug or path.parent.name
        self._fd: int | None = None

    @property
    def held(self) -> bool:
        return self._fd is not None

    def acquire(self) -> ProjectLock:
        """Take the lock or raise :class:`ProjectLockedError` at once (never waits)."""
        if self._fd is not None:
            return self
        # O_BINARY: no newline translation on Windows (0 elsewhere).
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
        fd = os.open(self.path, flags, 0o644)
        if not _try_lock(fd):
            holder = _read_pid(fd)
            os.close(fd)
            raise ProjectLockedError(self.slug, holder)
        # Record who holds it, for the error message other processes show.
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, str(os.getpid()).encode("ascii"))
        self._fd = fd
        return self

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            _unlock(fd)
        finally:
            os.close(fd)

    def __enter__(self) -> ProjectLock:
        return self.acquire()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()


def _read_pid(fd: int) -> int | None:
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        text = os.read(fd, 32).decode("ascii", "replace").strip()
    except OSError:  # pragma: no cover - defensive: the pid bytes are never locked
        return None
    return int(text) if text.isdigit() else None
