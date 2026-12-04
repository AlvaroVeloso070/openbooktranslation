"""Typed, async-safe access to a project database.

Every public method of :class:`Repository` is a coroutine. Each call runs its blocking
``sqlite3`` work in a worker thread (:func:`asyncio.to_thread`) on a short-lived connection of
its own, so concurrent calls never share a connection. With WAL, readers never block the writer
and see the last committed state; writers take the write lock up front (``BEGIN IMMEDIATE``) and
wait for each other through SQLite's busy timeout. Every write is one transaction: a batch
either applies completely or not at all.

A call whose awaiting task is cancelled still finishes in its thread; a write that started is
committed or rolled back as a whole.

Translation state machine (architecture §3):

=============  ================  =================  ===========  ======  ===========  =======
from           mark_in_progress  save_translations  mark_failed  edit    reset_stale  requeue
=============  ================  =================  ===========  ======  ===========  =======
pending        in_progress       illegal            illegal      edited  —            —
in_progress    illegal           done               failed       edited  pending      illegal
done           illegal           illegal            illegal      edited  —            pending
failed         in_progress       illegal            illegal      edited  —            pending
edited         illegal           skipped            skipped      edited  —            pending
=============  ================  =================  ===========  ======  ===========  =======

"Skipped" means the block is left untouched and left out of the returned ids: a user edit made
while a chunk is in flight always wins over the pipeline's result. ``requeue`` is the
user-driven way back to ``pending`` (the retranslate action); it is the only operation besides
``edit`` that moves a block out of ``edited``.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, TypeAdapter, computed_field

from openbooktranslation.engines.base import Usage
from openbooktranslation.formats.base import FormatOptions
from openbooktranslation.model import Block, BlockKind, Book, BookFormat, Document, InlineSpan
from openbooktranslation.storage.db import connect
from openbooktranslation.storage.errors import (
    InvalidTransition,
    StorageError,
    UnknownBlockError,
    UnknownJobError,
)

Clock = Callable[[], datetime]


class TranslationStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    FAILED = "failed"
    EDITED = "edited"


class JobStatus(StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"
    """The process died while the job was running (set at startup by E04)."""


TERMINAL_JOB_STATUSES = frozenset(
    {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.INTERRUPTED}
)

S = TranslationStatus
_TO_IN_PROGRESS = frozenset({S.PENDING, S.FAILED})
_PIPELINE_RESULT_FROM = frozenset({S.IN_PROGRESS})
_REQUEUE_FROM = frozenset({S.DONE, S.FAILED, S.EDITED})
_PENDING = frozenset({S.PENDING})


# ---------------------------------------------------------------- models


class ProjectInfo(BaseModel):
    """The project row: import-time metadata plus the current languages."""

    model_config = ConfigDict(frozen=True)

    slug: str
    title: str
    authors: list[str]
    source_format: BookFormat
    source_file: str
    """Name of the source file inside the project folder, e.g. ``source.epub``."""
    original_filename: str
    book_language: str | None
    """Language declared in the book's metadata (may be wrong)."""
    source_language: str | None
    target_language: str
    format_options: FormatOptions
    """The reader options used at import; export must use the same ones."""
    source_sha256: str | None = None
    """SHA-256 of the source file (hex); ``None`` for projects imported before E04."""
    created_at: datetime
    updated_at: datetime


class DocumentInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    idx: int
    href: str
    title: str | None
    blocks: int
    """Number of blocks in the document."""


class TranslationRecord(BaseModel):
    """The translation state of one block."""

    model_config = ConfigDict(frozen=True)

    block_id: str
    status: TranslationStatus
    text: str | None
    engine: str | None
    model: str | None
    job_id: int | None
    attempts: int
    """How many times the block was sent to an engine."""
    error: str | None
    updated_at: datetime | None


class BlockRecord(Block):
    """A block together with its document index and translation state."""

    document_idx: int
    status: TranslationStatus
    translation: str | None = None
    engine: str | None = None
    model: str | None = None
    job_id: int | None = None
    attempts: int = 0
    error: str | None = None
    updated_at: datetime | None = None


class StatusCounts(BaseModel):
    """Number of blocks in each translation status."""

    model_config = ConfigDict(frozen=True)

    pending: int = 0
    in_progress: int = 0
    done: int = 0
    failed: int = 0
    edited: int = 0

    @computed_field
    @property
    def total(self) -> int:
        return self.pending + self.in_progress + self.done + self.failed + self.edited

    def count(self, status: TranslationStatus) -> int:
        value: int = getattr(self, status.value)
        return value


class DocumentProgress(BaseModel):
    model_config = ConfigDict(frozen=True)

    idx: int
    counts: StatusCounts


class Progress(BaseModel):
    model_config = ConfigDict(frozen=True)

    overall: StatusCounts
    documents: list[DocumentProgress]
    """Per document, in document order (documents without blocks included)."""


class JobRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    status: JobStatus
    config: dict[str, Any]
    """JSON snapshot of the pipeline configuration the job ran with."""
    reason: str | None
    resume_after: datetime | None
    started_at: datetime
    finished_at: datetime | None


class UsageSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float | None = None
    """Sum of the reported costs; ``None`` if no call reported one."""


_SPANS = TypeAdapter(list[InlineSpan])
_STRINGS = TypeAdapter(list[str])
_CONFIG = TypeAdapter(dict[str, Any])


# ---------------------------------------------------------------- helpers


def _now() -> datetime:
    return datetime.now(UTC)


def _ts(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def _parse_ts(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _placeholders(count: int) -> str:
    return ", ".join("?" * count)


_BLOCK_COLUMNS = (
    "b.id, b.document_idx, d.href, b.seq, b.locator, b.kind, b.source, b.spans, b.tokens,"
    " t.status, t.text, t.engine, t.model, t.job_id, t.attempts, t.error, t.updated_at"
)
_BLOCK_FROM = (
    " FROM blocks b JOIN documents d ON d.idx = b.document_idx"
    " JOIN translations t ON t.block_id = b.id"
)


def _block_record(row: Sequence[Any]) -> BlockRecord:
    return BlockRecord(
        id=row[0],
        document_idx=row[1],
        document_href=row[2],
        seq=row[3],
        locator=row[4],
        kind=row[5],
        source=row[6],
        spans=_SPANS.validate_json(row[7]),
        tokens=row[8],
        status=TranslationStatus(row[9]),
        translation=row[10],
        engine=row[11],
        model=row[12],
        job_id=row[13],
        attempts=row[14],
        error=row[15],
        updated_at=_parse_ts(row[16]),
    )


def _translation_record(row: Sequence[Any]) -> TranslationRecord:
    return TranslationRecord(
        block_id=row[0],
        status=TranslationStatus(row[1]),
        text=row[2],
        engine=row[3],
        model=row[4],
        job_id=row[5],
        attempts=row[6],
        error=row[7],
        updated_at=_parse_ts(row[8]),
    )


def _job_record(row: Sequence[Any]) -> JobRecord:
    return JobRecord(
        id=row[0],
        status=JobStatus(row[1]),
        config=_CONFIG.validate_json(row[2]),
        reason=row[3],
        resume_after=_parse_ts(row[4]),
        started_at=datetime.fromisoformat(row[5]),
        finished_at=_parse_ts(row[6]),
    )


def _statuses(conn: sqlite3.Connection, ids: Sequence[str]) -> dict[str, TranslationStatus]:
    """Current status of each id, in the order given; raises for unknown ids."""
    found: dict[str, TranslationStatus] = {}
    # Stay well below SQLite's limit on bound parameters.
    for start in range(0, len(ids), 500):
        part = ids[start : start + 500]
        where = f"block_id IN ({_placeholders(len(part))})"
        sql = f"SELECT block_id, status FROM translations WHERE {where}"  # noqa: S608
        rows = conn.execute(sql, part).fetchall()
        found.update((row[0], TranslationStatus(row[1])) for row in rows)
    missing = [block_id for block_id in ids if block_id not in found]
    if missing:
        raise UnknownBlockError(missing)
    return {block_id: found[block_id] for block_id in ids}


def _check(
    operation: str,
    statuses: Mapping[str, TranslationStatus],
    allowed: frozenset[TranslationStatus],
    skipped: frozenset[TranslationStatus] = frozenset(),
) -> list[str]:
    """Ids that make the transition; raises :class:`InvalidTransition` for illegal ones."""
    offending = {
        block_id: status
        for block_id, status in statuses.items()
        if status not in allowed and status not in skipped
    }
    if offending:
        raise InvalidTransition(operation, offending)
    return [block_id for block_id, status in statuses.items() if status in allowed]


def populate_project(
    conn: sqlite3.Connection,
    *,
    slug: str,
    title: str,
    book: Book,
    source_file: str,
    original_filename: str,
    source_language: str | None,
    target_language: str,
    format_options: FormatOptions,
    now: datetime,
    source_sha256: str | None = None,
) -> None:
    """Fill a freshly migrated database with the project row, documents, blocks and ``pending``
    translations, in one transaction."""
    stamp = _ts(now)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "INSERT INTO project (id, slug, title, authors, source_format, source_file,"
            " original_filename, book_language, source_language, target_language,"
            " format_options, created_at, updated_at, source_sha256)"
            " VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                slug,
                title,
                json.dumps(book.authors, ensure_ascii=False),
                book.format,
                source_file,
                original_filename,
                book.language,
                source_language,
                target_language,
                format_options.model_dump_json(),
                stamp,
                stamp,
                source_sha256,
            ),
        )
        conn.executemany(
            "INSERT INTO documents (idx, href, title) VALUES (?, ?, ?)",
            [(doc.index, doc.href, doc.title) for doc in book.documents],
        )
        for doc in book.documents:
            conn.executemany(
                "INSERT INTO blocks (id, document_idx, seq, locator, kind, source, spans, tokens)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        block.id,
                        doc.index,
                        block.seq,
                        block.locator,
                        block.kind,
                        block.source,
                        _SPANS.dump_json(block.spans).decode("utf-8"),
                        block.tokens,
                    )
                    for block in doc.blocks
                ],
            )
        conn.execute("INSERT INTO translations (block_id, status) SELECT id, 'pending' FROM blocks")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


# ---------------------------------------------------------------- repository


class Repository:
    """Typed queries and state transitions for one project database (already migrated)."""

    def __init__(self, db_path: Path, *, clock: Clock | None = None) -> None:
        self.path = db_path
        self.clock: Clock = clock or _now

    # ------------------------------------------------------------ plumbing

    def _run[T](self, fn: Callable[[sqlite3.Connection], T], *, write: bool) -> T:
        with closing(connect(self.path)) as conn:
            # Reads use a deferred transaction for a consistent snapshot across statements.
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                result = fn(conn)
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
            return result

    async def _read[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        return await asyncio.to_thread(self._run, fn, write=False)

    async def _write[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        return await asyncio.to_thread(self._run, fn, write=True)

    def _touch(self, conn: sqlite3.Connection, stamp: str) -> None:
        conn.execute("UPDATE project SET updated_at = ? WHERE id = 1", (stamp,))

    # ------------------------------------------------------------ project

    async def project_info(self) -> ProjectInfo:
        def query(conn: sqlite3.Connection) -> ProjectInfo:
            row = conn.execute(
                "SELECT slug, title, authors, source_format, source_file, original_filename,"
                " book_language, source_language, target_language, format_options,"
                " created_at, updated_at, source_sha256 FROM project WHERE id = 1"
            ).fetchone()
            if row is None:
                raise StorageError(f"{self.path}: the project row is missing")
            return ProjectInfo(
                slug=row[0],
                title=row[1],
                authors=_STRINGS.validate_json(row[2]),
                source_format=row[3],
                source_file=row[4],
                original_filename=row[5],
                book_language=row[6],
                source_language=row[7],
                target_language=row[8],
                format_options=FormatOptions.model_validate_json(row[9]),
                created_at=datetime.fromisoformat(row[10]),
                updated_at=datetime.fromisoformat(row[11]),
                source_sha256=row[12],
            )

        return await self._read(query)

    async def set_languages(self, source_language: str | None, target_language: str) -> None:
        """Record the project's languages (kept in sync with ``pipeline.yaml``)."""
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE project SET source_language = ?, target_language = ?, updated_at = ?"
                " WHERE id = 1",
                (source_language, target_language, stamp),
            )

        await self._write(update)

    async def set_source_sha256(self, digest: str) -> None:
        """Record the SHA-256 of the source file (backfill for projects imported before E04)."""

        def update(conn: sqlite3.Connection) -> None:
            conn.execute("UPDATE project SET source_sha256 = ? WHERE id = 1", (digest,))

        await self._write(update)

    async def book(self) -> Book:
        """Rebuild the :class:`~openbooktranslation.model.Book` stored at import."""

        def query(conn: sqlite3.Connection) -> Book:
            project = conn.execute(
                "SELECT source_format, title, authors, book_language FROM project WHERE id = 1"
            ).fetchone()
            documents = {
                row[0]: Document(index=row[0], href=row[1], title=row[2])
                for row in conn.execute("SELECT idx, href, title FROM documents ORDER BY idx")
            }
            for row in conn.execute(
                f"SELECT {_BLOCK_COLUMNS}{_BLOCK_FROM} ORDER BY b.document_idx, b.seq"
            ):
                record = _block_record(row)
                kind: BlockKind = record.kind
                documents[record.document_idx].blocks.append(
                    Block(
                        id=record.id,
                        document_href=record.document_href,
                        seq=record.seq,
                        locator=record.locator,
                        kind=kind,
                        source=record.source,
                        spans=record.spans,
                        tokens=record.tokens,
                    )
                )
            return Book(
                format=project[0],
                title=project[1],
                authors=_STRINGS.validate_json(project[2]),
                language=project[3],
                documents=list(documents.values()),
            )

        return await self._read(query)

    # ------------------------------------------------------------ queries

    async def documents(self) -> list[DocumentInfo]:
        def query(conn: sqlite3.Connection) -> list[DocumentInfo]:
            rows = conn.execute(
                "SELECT d.idx, d.href, d.title, count(b.id) FROM documents d"
                " LEFT JOIN blocks b ON b.document_idx = d.idx GROUP BY d.idx ORDER BY d.idx"
            ).fetchall()
            return [DocumentInfo(idx=r[0], href=r[1], title=r[2], blocks=r[3]) for r in rows]

        return await self._read(query)

    async def blocks(
        self,
        document_idx: int,
        status: TranslationStatus | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> list[BlockRecord]:
        """The blocks of one document in reading order, optionally filtered and paginated."""
        if offset < 0:
            raise ValueError(f"offset must be >= 0, got {offset}")
        if limit is not None and limit < 0:
            raise ValueError(f"limit must be >= 0, got {limit}")
        sql = f"SELECT {_BLOCK_COLUMNS}{_BLOCK_FROM} WHERE b.document_idx = ?"
        params: list[Any] = [document_idx]
        if status is not None:
            sql += " AND t.status = ?"
            params.append(status.value)
        sql += " ORDER BY b.seq LIMIT ? OFFSET ?"
        params += [-1 if limit is None else limit, offset]

        def query(conn: sqlite3.Connection) -> list[BlockRecord]:
            return [_block_record(row) for row in conn.execute(sql, params)]

        return await self._read(query)

    async def get_block(self, block_id: str) -> BlockRecord:
        """One block with its translation state; raises :class:`UnknownBlockError`."""
        sql = f"SELECT {_BLOCK_COLUMNS}{_BLOCK_FROM} WHERE b.id = ?"

        def query(conn: sqlite3.Connection) -> BlockRecord:
            row = conn.execute(sql, (block_id,)).fetchone()
            if row is None:
                raise UnknownBlockError([block_id])
            return _block_record(row)

        return await self._read(query)

    async def pending_blocks(self, scope: Iterable[int] | None = None) -> list[BlockRecord]:
        """Blocks a job should translate (``pending`` or ``failed``), in reading order.

        ``scope`` limits the result to the given document indexes.
        """
        sql = f"SELECT {_BLOCK_COLUMNS}{_BLOCK_FROM} WHERE t.status IN ('pending', 'failed')"
        params: list[Any] = []
        if scope is not None:
            indexes = sorted(set(scope))
            sql += f" AND b.document_idx IN ({_placeholders(len(indexes))})"
            params += indexes
        sql += " ORDER BY b.document_idx, b.seq"

        def query(conn: sqlite3.Connection) -> list[BlockRecord]:
            return [_block_record(row) for row in conn.execute(sql, params)]

        return await self._read(query)

    async def translated_before(self, document_idx: int, seq: int, limit: int) -> list[BlockRecord]:
        """The last ``limit`` ``done`` or ``edited`` blocks of a document before ``seq``, in
        reading order (the continuity context of a chunk)."""
        if limit <= 0:
            return []
        sql = (
            f"SELECT {_BLOCK_COLUMNS}{_BLOCK_FROM} WHERE b.document_idx = ? AND b.seq < ?"
            " AND t.status IN ('done', 'edited') AND t.text IS NOT NULL"
            " ORDER BY b.seq DESC LIMIT ?"
        )

        def query(conn: sqlite3.Connection) -> list[BlockRecord]:
            rows = conn.execute(sql, (document_idx, seq, limit)).fetchall()
            return [_block_record(row) for row in reversed(rows)]

        return await self._read(query)

    async def translation_records(self) -> list[TranslationRecord]:
        """The translation state of every block, in reading order."""

        def query(conn: sqlite3.Connection) -> list[TranslationRecord]:
            rows = conn.execute(
                "SELECT t.block_id, t.status, t.text, t.engine, t.model, t.job_id, t.attempts,"
                " t.error, t.updated_at FROM translations t JOIN blocks b ON b.id = t.block_id"
                " ORDER BY b.document_idx, b.seq"
            )
            return [_translation_record(row) for row in rows]

        return await self._read(query)

    async def get_translation(self, block_id: str) -> TranslationRecord:
        def query(conn: sqlite3.Connection) -> TranslationRecord:
            row = conn.execute(
                "SELECT block_id, status, text, engine, model, job_id, attempts, error,"
                " updated_at FROM translations WHERE block_id = ?",
                (block_id,),
            ).fetchone()
            if row is None:
                raise UnknownBlockError([block_id])
            return _translation_record(row)

        return await self._read(query)

    async def progress(self) -> Progress:
        """Block counts by status, overall and per document."""

        def query(conn: sqlite3.Connection) -> Progress:
            per_doc: dict[int, dict[str, int]] = {
                row[0]: {} for row in conn.execute("SELECT idx FROM documents ORDER BY idx")
            }
            rows = conn.execute(
                "SELECT b.document_idx, t.status, count(*) FROM blocks b"
                " JOIN translations t ON t.block_id = b.id GROUP BY b.document_idx, t.status"
            )
            overall: dict[str, int] = {}
            for idx, status, count in rows:
                per_doc[idx][status] = count
                overall[status] = overall.get(status, 0) + count
            return Progress(
                overall=StatusCounts.model_validate(overall),
                documents=[
                    DocumentProgress(idx=idx, counts=StatusCounts.model_validate(counts))
                    for idx, counts in per_doc.items()
                ],
            )

        return await self._read(query)

    # ------------------------------------------------------------ state transitions

    async def mark_in_progress(self, ids: Iterable[str], job_id: int) -> None:
        """``pending``/``failed`` → ``in_progress`` for job ``job_id``; counts an attempt."""
        unique = list(dict.fromkeys(ids))
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> None:
            moving = _check("mark_in_progress", _statuses(conn, unique), _TO_IN_PROGRESS)
            conn.executemany(
                "UPDATE translations SET status = 'in_progress', job_id = ?,"
                " attempts = attempts + 1, updated_at = ? WHERE block_id = ?",
                [(job_id, stamp, block_id) for block_id in moving],
            )
            if moving:
                self._touch(conn, stamp)

        await self._write(update)

    async def save_translations(
        self,
        translations: Mapping[str, str],
        engine: str,
        model: str | None,
        job_id: int | None,
    ) -> list[str]:
        """``in_progress`` → ``done`` with the given texts; returns the ids that were saved.

        ``edited`` blocks are skipped (a user edit always wins); any other status raises
        :class:`InvalidTransition` and nothing is written.
        """
        ids = list(translations)
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> list[str]:
            saving = _check(
                "save_translations",
                _statuses(conn, ids),
                _PIPELINE_RESULT_FROM,
                skipped=frozenset({S.EDITED}),
            )
            conn.executemany(
                "UPDATE translations SET status = 'done', text = ?, engine = ?, model = ?,"
                " job_id = ?, error = NULL, updated_at = ? WHERE block_id = ?",
                [
                    (translations[block_id], engine, model, job_id, stamp, block_id)
                    for block_id in saving
                ],
            )
            if saving:
                self._touch(conn, stamp)
            return saving

        return await self._write(update)

    async def mark_failed(self, ids: Iterable[str], error: str) -> list[str]:
        """``in_progress`` → ``failed`` with ``error``; returns the ids that were marked.

        ``edited`` blocks are skipped; any other status raises :class:`InvalidTransition`.
        """
        unique = list(dict.fromkeys(ids))
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> list[str]:
            failing = _check(
                "mark_failed",
                _statuses(conn, unique),
                _PIPELINE_RESULT_FROM,
                skipped=frozenset({S.EDITED}),
            )
            conn.executemany(
                "UPDATE translations SET status = 'failed', error = ?, updated_at = ?"
                " WHERE block_id = ?",
                [(error, stamp, block_id) for block_id in failing],
            )
            if failing:
                self._touch(conn, stamp)
            return failing

        return await self._write(update)

    async def edit_translation(self, block_id: str, text: str) -> None:
        """A manual edit: any status → ``edited`` with ``text``. The pipeline never overwrites
        an edited block. Placeholder validation is the caller's job (E05)."""
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> None:
            _statuses(conn, [block_id])
            conn.execute(
                "UPDATE translations SET status = 'edited', text = ?, error = NULL,"
                " updated_at = ? WHERE block_id = ?",
                (text, stamp, block_id),
            )
            self._touch(conn, stamp)

        await self._write(update)

    async def requeue(self, ids: Iterable[str]) -> list[str]:
        """A user-driven retranslation request: ``done``/``failed``/``edited`` → ``pending``.

        ``pending`` blocks stay as they are; ``in_progress`` raises :class:`InvalidTransition`
        (a job owns them). The previous text and the attempt count are kept (the text is only
        replaced when a new translation is saved); ``error`` is cleared. Returns the ids that
        moved.
        """
        unique = list(dict.fromkeys(ids))
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> list[str]:
            moving = _check("requeue", _statuses(conn, unique), _REQUEUE_FROM, skipped=_PENDING)
            conn.executemany(
                "UPDATE translations SET status = 'pending', error = NULL, updated_at = ?"
                " WHERE block_id = ?",
                [(stamp, block_id) for block_id in moving],
            )
            if moving:
                self._touch(conn, stamp)
            return moving

        return await self._write(update)

    async def reset_stale_in_progress(self) -> int:
        """``in_progress`` → ``pending`` for every block (crash recovery); returns the count."""
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> int:
            cursor = conn.execute(
                "UPDATE translations SET status = 'pending', updated_at = ?"
                " WHERE status = 'in_progress'",
                (stamp,),
            )
            return cursor.rowcount

        return await self._write(update)

    # ------------------------------------------------------------ jobs

    _JOB_COLUMNS = "id, status, config, reason, resume_after, started_at, finished_at"

    def _get_job(self, conn: sqlite3.Connection, job_id: int) -> JobRecord:
        row = conn.execute(
            f"SELECT {self._JOB_COLUMNS} FROM jobs WHERE id = ?",  # noqa: S608 - constant
            (job_id,),
        ).fetchone()
        if row is None:
            raise UnknownJobError(job_id)
        return _job_record(row)

    async def create_job(
        self,
        config: BaseModel | Mapping[str, Any],
        status: JobStatus = JobStatus.RUNNING,
    ) -> JobRecord:
        """Create a job with a JSON snapshot of the pipeline ``config``."""
        snapshot = config.model_dump(mode="json") if isinstance(config, BaseModel) else dict(config)
        payload = json.dumps(snapshot, ensure_ascii=False)
        stamp = _ts(self.clock())

        def insert(conn: sqlite3.Connection) -> JobRecord:
            cursor = conn.execute(
                "INSERT INTO jobs (status, config, started_at) VALUES (?, ?, ?)",
                (status.value, payload, stamp),
            )
            return self._get_job(conn, cursor.lastrowid or 0)

        return await self._write(insert)

    async def update_job_status(
        self,
        job_id: int,
        status: JobStatus,
        *,
        reason: str | None = None,
        resume_after: datetime | None = None,
    ) -> JobRecord:
        """Set a job's status. ``reason`` and ``resume_after`` are replaced (``None`` clears
        them); a terminal status records ``finished_at``."""
        stamp = _ts(self.clock())
        finished_at = stamp if status in TERMINAL_JOB_STATUSES else None
        resume = None if resume_after is None else _ts(resume_after)

        def update(conn: sqlite3.Connection) -> JobRecord:
            cursor = conn.execute(
                "UPDATE jobs SET status = ?, reason = ?, resume_after = ?, finished_at = ?"
                " WHERE id = ?",
                (status.value, reason, resume, finished_at, job_id),
            )
            if cursor.rowcount == 0:
                raise UnknownJobError(job_id)
            return self._get_job(conn, job_id)

        return await self._write(update)

    async def interrupt_running_jobs(self) -> list[int]:
        """Mark every ``running`` job ``interrupted`` (crash recovery at startup); returns
        their ids."""
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> list[int]:
            ids = [row[0] for row in conn.execute("SELECT id FROM jobs WHERE status = 'running'")]
            conn.execute(
                "UPDATE jobs SET status = 'interrupted', reason = NULL, resume_after = NULL,"
                " finished_at = ? WHERE status = 'running'",
                (stamp,),
            )
            return ids

        return await self._write(update)

    async def get_job(self, job_id: int) -> JobRecord:
        return await self._read(lambda conn: self._get_job(conn, job_id))

    async def jobs(self) -> list[JobRecord]:
        """Every job, newest first."""

        def query(conn: sqlite3.Connection) -> list[JobRecord]:
            rows = conn.execute(f"SELECT {self._JOB_COLUMNS} FROM jobs ORDER BY id DESC")  # noqa: S608 - constant
            return [_job_record(row) for row in rows]

        return await self._read(query)

    async def latest_job(self) -> JobRecord | None:
        def query(conn: sqlite3.Connection) -> JobRecord | None:
            row = conn.execute(
                f"SELECT {self._JOB_COLUMNS} FROM jobs ORDER BY id DESC LIMIT 1"  # noqa: S608 - constant
            ).fetchone()
            return None if row is None else _job_record(row)

        return await self._read(query)

    # ------------------------------------------------------------ usage

    async def record_usage(
        self, job_id: int | None, engine: str, model: str | None, usage: Usage
    ) -> None:
        """Record the token usage of one engine call."""
        stamp = _ts(self.clock())

        def insert(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO usage (job_id, engine, model, input_tokens, output_tokens,"
                " cache_read_tokens, cache_write_tokens, cost_usd, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job_id,
                    engine,
                    model,
                    usage.input_tokens,
                    usage.output_tokens,
                    usage.cache_read_tokens,
                    usage.cache_write_tokens,
                    usage.cost_usd,
                    stamp,
                ),
            )

        await self._write(insert)

    async def usage_summary(self, job_id: int | None = None) -> UsageSummary:
        """Usage totals for one job, or for the whole project when ``job_id`` is ``None``."""
        sql = (
            "SELECT count(*), total(input_tokens), total(output_tokens),"
            " total(cache_read_tokens), total(cache_write_tokens), sum(cost_usd) FROM usage"
        )
        params: tuple[Any, ...] = ()
        if job_id is not None:
            sql += " WHERE job_id = ?"
            params = (job_id,)

        def query(conn: sqlite3.Connection) -> UsageSummary:
            row = conn.execute(sql, params).fetchone()
            return UsageSummary(
                calls=row[0],
                input_tokens=int(row[1]),
                output_tokens=int(row[2]),
                cache_read_tokens=int(row[3]),
                cache_write_tokens=int(row[4]),
                cost_usd=row[5],
            )

        return await self._read(query)


__all__ = [
    "TERMINAL_JOB_STATUSES",
    "BlockRecord",
    "DocumentInfo",
    "DocumentProgress",
    "JobRecord",
    "JobStatus",
    "Progress",
    "ProjectInfo",
    "Repository",
    "StatusCounts",
    "TranslationRecord",
    "TranslationStatus",
    "UsageSummary",
    "populate_project",
]
