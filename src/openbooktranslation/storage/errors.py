"""Errors raised by the storage layer."""

from __future__ import annotations

from collections.abc import Mapping


class StorageError(Exception):
    """Base class for storage errors."""


class InvalidTransition(StorageError):
    """A translation state transition that the state machine (architecture §3) forbids.

    ``offending`` maps each block id that could not make the transition to its current status.
    Batch operations are atomic: when this is raised, nothing was written.
    """

    def __init__(self, operation: str, offending: Mapping[str, str]) -> None:
        self.operation = operation
        self.offending = dict(offending)
        listed = ", ".join(f"{block_id} ({status})" for block_id, status in offending.items())
        super().__init__(f"{operation}: illegal transition for {listed}")


class UnknownBlockError(StorageError, LookupError):
    """A block id that does not exist in the project."""

    def __init__(self, block_ids: list[str]) -> None:
        self.block_ids = block_ids
        super().__init__(f"unknown block id(s): {', '.join(block_ids)}")


class UnknownJobError(StorageError, LookupError):
    """A job id that does not exist in the project."""

    def __init__(self, job_id: int) -> None:
        self.job_id = job_id
        super().__init__(f"unknown job id: {job_id}")


class ProjectNotFoundError(StorageError, LookupError):
    """No project with this slug exists in the data directory."""

    def __init__(self, slug: str) -> None:
        self.slug = slug
        super().__init__(f"project not found: {slug}")


class ProjectLockedError(StorageError):
    """Another process (or another job manager) is working on this project right now."""

    def __init__(self, slug: str, pid: int | None = None) -> None:
        self.slug = slug
        self.pid = pid
        holder = "another process" if pid is None else f"another process (pid {pid})"
        super().__init__(f"project {slug} is in use by {holder}; try again when it is done")
