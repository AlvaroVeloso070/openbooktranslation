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
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, computed_field

from openbooktranslation.engines.base import Usage
from openbooktranslation.formats.base import FormatOptions
from openbooktranslation.model import Block, BlockKind, Book, BookFormat, Document, InlineSpan
from openbooktranslation.storage.db import connect, text_hash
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

ANY_CHECK = "any"
"""The ``check`` filter value that matches blocks with any finding."""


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
    analyzed_at: datetime | None = None
    """When the analyze stage last ran (``None``: never)."""
    created_at: datetime
    updated_at: datetime


class DocumentInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    idx: int
    href: str
    title: str | None
    blocks: int
    """Number of blocks in the document."""
    tokens: int = 0
    """Estimated source tokens of its blocks (the chunker's estimate)."""
    tokens_done: int = 0
    """The same, over blocks that are ``done`` or ``edited``."""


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


TimedStage = Literal["analyze", "translate", "review"]
"""The stages whose running time is recorded (``stage_times``)."""


class StageDurations(BaseModel):
    """How long the stages of a book's jobs ran, summed over all its jobs. Pauses are not
    counted: a pause ends a stage's run and resuming starts another."""

    model_config = ConfigDict(frozen=True)

    analyze_ms: int = 0
    """The analysis and the metadata suggestion before translating."""
    translate_ms: int = 0
    review_ms: int = 0
    current_stage: TimedStage | None = None
    """The stage running now, if any (its time so far is not in the sums)."""
    current_started_at: datetime | None = None


DismissedBy = Literal["user", "review"]


class DismissalRecord(BaseModel):
    """A finding marked as fine: by the user, or by the LLM review pass as a false alarm."""

    model_config = ConfigDict(frozen=True)

    by: DismissedBy
    reason: str | None = None
    """The reviewer's explanation (``None`` for the user's dismissals)."""
    engine: str | None = None
    model: str | None = None
    job_id: int | None = None
    created_at: datetime


class FindingRecord(BaseModel):
    """A stored QA finding."""

    model_config = ConfigDict(frozen=True)

    id: int
    block_id: str
    document_idx: int
    check: str
    severity: str
    message: str
    created_at: datetime
    data: dict[str, Any] = Field(default_factory=dict[str, Any])
    """The facts behind the message (E12), e.g. ``{"term": ..., "rendering": ...}``."""
    dismissed: bool = False
    """The user (E12) or the LLM review pass marked it as fine for the block's current
    translation."""
    dismissal: DismissalRecord | None = None
    """Who marked it as fine, and why (``None`` while it is not dismissed)."""


class FindingSummary(BaseModel):
    """Finding counts (of a document or the whole book)."""

    model_config = ConfigDict(frozen=True)

    total: int
    blocks: int
    """Blocks with at least one finding."""
    by_check: dict[str, int]
    by_severity: dict[str, int]


class RevisionRecord(BaseModel):
    """A correction applied by the LLM review pass."""

    model_config = ConfigDict(frozen=True)

    id: int
    block_id: str
    job_id: int | None
    old_text: str
    new_text: str
    engine: str | None
    model: str | None
    created_at: datetime
    category: str | None = None
    """What was wrong (E18-3): the categories of the edits it applied, joined with ``, ``
    (``None`` for revisions written before)."""
    severity: str | None = None
    """The highest severity of those edits (``minor`` < ``major`` < ``critical``)."""
    reason: str | None = None
    """The reviewer's reasons, one per line."""


class RevisionNote(BaseModel):
    """Why the review made a change: one edit's category, severity and reason (E18-3)."""

    model_config = ConfigDict(frozen=True)

    category: str
    severity: str
    reason: str = ""


REVISION_SEVERITIES = ("minor", "major", "critical")
"""From the least to the most severe (an unknown severity ranks below ``minor``)."""


def merge_revision_notes(
    notes: Sequence[RevisionNote],
) -> tuple[str | None, str | None, str | None]:
    """``(category, severity, reason)`` of a revision that applied ``notes``: the categories
    joined with ``, ``, the highest severity, the reasons one per line (each once, in order;
    empty ones left out). All ``None`` without notes."""
    if not notes:
        return None, None, None
    categories = ", ".join(dict.fromkeys(n.category for n in notes if n.category)) or None

    def rank(severity: str) -> int:
        return REVISION_SEVERITIES.index(severity) if severity in REVISION_SEVERITIES else -1

    severity = max((n.severity for n in notes), key=rank) or None
    reasons = "\n".join(dict.fromkeys(n.reason for n in notes if n.reason)) or None
    return categories, severity, reasons


class FindingLike(Protocol):
    """What :meth:`Repository.replace_findings` stores (``qa.Finding`` fits)."""

    @property
    def block_id(self) -> str: ...
    @property
    def check(self) -> str: ...
    @property
    def severity(self) -> str: ...
    @property
    def message(self) -> str: ...
    @property
    def data(self) -> Mapping[str, Any]: ...


class UsageSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float | None = None
    """Sum of the reported costs; ``None`` if no call reported one."""


MetadataOrigin = Literal["engine", "user"]
"""Who wrote a :class:`BookMetadataRecord`: the engine's suggestion or the user's edit."""
MetadataSaveMode = Literal["insert", "keep_edit", "replace"]


class BookMetadataRecord(BaseModel):
    """The book's title and authors in one target language (E16)."""

    model_config = ConfigDict(frozen=True)

    language: str
    title: str
    authors: list[str]
    origin: MetadataOrigin
    engine: str | None = None
    """The engine that suggested it (``None`` for an edit)."""
    model: str | None = None
    updated_at: datetime


_SPANS = TypeAdapter(list[InlineSpan])
_STRINGS = TypeAdapter(list[str])
_CONFIG = TypeAdapter(dict[str, Any])
_DATA = TypeAdapter(dict[str, Any])


# ---------------------------------------------------------------- helpers


def _now() -> datetime:
    return datetime.now(UTC)


def _ts(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def _parse_ts(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _placeholders(count: int) -> str:
    return ", ".join("?" * count)


_INSERT_METADATA = (
    "INSERT INTO book_metadata (language, title, authors, origin, engine, model, updated_at)"
    " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (language) DO "
)
_SAVE_METADATA: dict[str, str] = {
    "insert": _INSERT_METADATA + "NOTHING",
    "keep_edit": _INSERT_METADATA + "UPDATE SET title = excluded.title,"
    " authors = excluded.authors, origin = excluded.origin, engine = excluded.engine,"
    " model = excluded.model, updated_at = excluded.updated_at"
    " WHERE book_metadata.origin <> 'user'",
    "replace": _INSERT_METADATA + "UPDATE SET title = excluded.title,"
    " authors = excluded.authors, origin = excluded.origin, engine = excluded.engine,"
    " model = excluded.model, updated_at = excluded.updated_at",
}
"""The upsert of each :data:`MetadataSaveMode`."""


def _book_metadata(conn: sqlite3.Connection, language: str) -> BookMetadataRecord | None:
    row = conn.execute(
        "SELECT language, title, authors, origin, engine, model, updated_at FROM book_metadata"
        " WHERE language = ?",
        (language,),
    ).fetchone()
    if row is None:
        return None
    return BookMetadataRecord(
        language=row[0],
        title=row[1],
        authors=_STRINGS.validate_json(row[2]),
        origin=row[3],
        engine=row[4],
        model=row[5],
        updated_at=datetime.fromisoformat(row[6]),
    )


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


_DISMISSED = (
    "EXISTS (SELECT 1 FROM qa_dismissals x JOIN translations xt ON xt.block_id = x.block_id"
    ' WHERE x.block_id = f.block_id AND x."check" = f."check"'
    " AND x.text_hash = obt_text_hash(xt.text))"
)
"""SQL: whether finding ``f`` is dismissed for its block's current translation."""
_FINDING_COLUMNS = (
    'f.id, f.block_id, b.document_idx, f."check", f.severity, f.message, f.created_at,'
    " f.data, d.dismissed_by, d.reason, d.engine, d.model, d.job_id, d.created_at"
)
_FINDING_FROM = " FROM qa_findings f JOIN blocks b ON b.id = f.block_id"
_FINDING_DISMISSAL = (
    " LEFT JOIN translations dt ON dt.block_id = f.block_id"
    ' LEFT JOIN qa_dismissals d ON d.block_id = f.block_id AND d."check" = f."check"'
    " AND d.text_hash = obt_text_hash(dt.text)"
)
"""Joins the dismissal that holds for the block's current translation (columns ``d.*``)."""
_REVISION_COLUMNS = (
    "id, block_id, job_id, old_text, new_text, engine, model, created_at, category, severity,"
    " reason"
)


def _finding_record(row: Sequence[Any]) -> FindingRecord:
    return FindingRecord(
        id=row[0],
        block_id=row[1],
        document_idx=row[2],
        check=row[3],
        severity=row[4],
        message=row[5],
        created_at=datetime.fromisoformat(row[6]),
        data=_DATA.validate_json(row[7]),
        dismissed=row[8] is not None,
        dismissal=None
        if row[8] is None
        else DismissalRecord(
            by=row[8],
            reason=row[9],
            engine=row[10],
            model=row[11],
            job_id=row[12],
            created_at=datetime.fromisoformat(row[13]),
        ),
    )


def _revision_record(row: Sequence[Any]) -> RevisionRecord:
    return RevisionRecord(
        id=row[0],
        block_id=row[1],
        job_id=row[2],
        old_text=row[3],
        new_text=row[4],
        engine=row[5],
        model=row[6],
        created_at=datetime.fromisoformat(row[7]),
        category=row[8],
        severity=row[9],
        reason=row[10],
    )


def _in_batches(ids: Sequence[str], size: int = 500) -> Iterable[Sequence[str]]:
    """Slices of ``ids`` small enough for SQLite's limit on bound parameters."""
    for start in range(0, len(ids), size):
        yield ids[start : start + size]


def _delete_findings(conn: sqlite3.Connection, ids: Sequence[str]) -> None:
    for part in _in_batches(ids):
        conn.execute(
            f"DELETE FROM qa_findings WHERE block_id IN ({_placeholders(len(part))})",  # noqa: S608
            part,
        )


def _text_changed(conn: sqlite3.Connection, ids: Sequence[str]) -> None:
    """The translations of ``ids`` changed: their findings and dismissals describe the old
    text, so both go (re-running QA alone keeps dismissals)."""
    _delete_findings(conn, ids)
    for part in _in_batches(ids):
        conn.execute(
            f"DELETE FROM qa_dismissals WHERE block_id IN ({_placeholders(len(part))})",  # noqa: S608
            part,
        )


def _block_filters(
    document_idx: int,
    status: TranslationStatus | None,
    check: str | None,
    revised: bool | None,
    include_dismissed: bool = False,
) -> tuple[str, list[Any]]:
    """The ``WHERE`` clause (and its parameters) of a filtered block listing."""
    where = " WHERE b.document_idx = ?"
    params: list[Any] = [document_idx]
    if status is not None:
        where += " AND t.status = ?"
        params.append(status.value)
    if check is not None:
        where += " AND EXISTS (SELECT 1 FROM qa_findings f WHERE f.block_id = b.id"
        if check != ANY_CHECK:
            where += ' AND f."check" = ?'
            params.append(check)
        if not include_dismissed:
            where += f" AND NOT {_DISMISSED}"
        where += ")"
    if revised is not None:
        exists = "EXISTS (SELECT 1 FROM revisions r WHERE r.block_id = b.id)"
        where += f" AND {exists}" if revised else f" AND NOT {exists}"
    return where, params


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
                " created_at, updated_at, source_sha256, analyzed_at FROM project WHERE id = 1"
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
                analyzed_at=_parse_ts(row[13]),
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

    async def set_analyzed_at(self, when: datetime | None) -> None:
        """Record when the analyze stage ran (``None`` forgets it, so a job runs it again)."""
        stamp = None if when is None else _ts(when)

        def update(conn: sqlite3.Connection) -> None:
            conn.execute("UPDATE project SET analyzed_at = ? WHERE id = 1", (stamp,))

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
                "SELECT d.idx, d.href, d.title, count(b.id), coalesce(sum(b.tokens), 0),"
                " coalesce(sum(CASE WHEN t.status IN ('done', 'edited') THEN b.tokens END), 0)"
                " FROM documents d LEFT JOIN blocks b ON b.document_idx = d.idx"
                " LEFT JOIN translations t ON t.block_id = b.id GROUP BY d.idx ORDER BY d.idx"
            ).fetchall()
            return [
                DocumentInfo(
                    idx=r[0], href=r[1], title=r[2], blocks=r[3], tokens=r[4], tokens_done=r[5]
                )
                for r in rows
            ]

        return await self._read(query)

    async def blocks(
        self,
        document_idx: int,
        status: TranslationStatus | None = None,
        offset: int = 0,
        limit: int | None = None,
        *,
        check: str | None = None,
        revised: bool | None = None,
        include_dismissed: bool = False,
    ) -> list[BlockRecord]:
        """The blocks of one document in reading order, optionally filtered and paginated.

        ``check`` keeps the blocks with a QA finding of that check (:data:`ANY_CHECK`: any
        finding), dismissed findings left out unless ``include_dismissed``; ``revised`` keeps
        the blocks with (``True``) or without (``False``) an LLM revision.
        """
        if offset < 0:
            raise ValueError(f"offset must be >= 0, got {offset}")
        if limit is not None and limit < 0:
            raise ValueError(f"limit must be >= 0, got {limit}")
        where, params = _block_filters(document_idx, status, check, revised, include_dismissed)
        sql = f"SELECT {_BLOCK_COLUMNS}{_BLOCK_FROM}{where} ORDER BY b.seq LIMIT ? OFFSET ?"
        params += [-1 if limit is None else limit, offset]

        def query(conn: sqlite3.Connection) -> list[BlockRecord]:
            return [_block_record(row) for row in conn.execute(sql, params)]

        return await self._read(query)

    async def count_blocks(
        self,
        document_idx: int,
        status: TranslationStatus | None = None,
        *,
        check: str | None = None,
        revised: bool | None = None,
        include_dismissed: bool = False,
    ) -> int:
        """How many blocks :meth:`blocks` returns with these filters (without pagination)."""
        where, params = _block_filters(document_idx, status, check, revised, include_dismissed)
        sql = f"SELECT count(*){_BLOCK_FROM}{where}"

        def query(conn: sqlite3.Connection) -> int:
            row: tuple[int] = conn.execute(sql, params).fetchone()
            return row[0]

        return await self._read(query)

    async def translated_blocks(
        self, scope: Iterable[int] | None = None, block_ids: Iterable[str] | None = None
    ) -> list[BlockRecord]:
        """Blocks with a translation (``done`` or ``edited``), in reading order, limited to the
        documents in ``scope`` and/or the given ``block_ids``."""
        sql = (
            f"SELECT {_BLOCK_COLUMNS}{_BLOCK_FROM}"
            " WHERE t.status IN ('done', 'edited') AND t.text IS NOT NULL"
        )
        params: list[Any] = []
        if scope is not None:
            indexes = sorted(set(scope))
            sql += f" AND b.document_idx IN ({_placeholders(len(indexes))})"
            params += indexes
        sql += " ORDER BY b.document_idx, b.seq"
        wanted = None if block_ids is None else set(block_ids)

        def query(conn: sqlite3.Connection) -> list[BlockRecord]:
            records = [_block_record(row) for row in conn.execute(sql, params)]
            return records if wanted is None else [r for r in records if r.id in wanted]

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
        :class:`InvalidTransition` and nothing is written. The QA findings (and dismissals) of
        the saved blocks are deleted (they describe the old text).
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
                _text_changed(conn, saving)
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
        an edited block. Placeholder validation is the caller's job (E05). The block's QA
        findings and dismissals are deleted (they describe the old text)."""
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> None:
            _statuses(conn, [block_id])
            conn.execute(
                "UPDATE translations SET status = 'edited', text = ?, error = NULL,"
                " updated_at = ? WHERE block_id = ?",
                (text, stamp, block_id),
            )
            _text_changed(conn, [block_id])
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

    # ------------------------------------------------------------ stage times

    async def start_stage(self, job_id: int, stage: TimedStage) -> int:
        """Record that ``stage`` of job ``job_id`` starts running now; returns the run's id."""
        stamp = _ts(self.clock())

        def insert(conn: sqlite3.Connection) -> int:
            cursor = conn.execute(
                "INSERT INTO stage_times (job_id, stage, started_at) VALUES (?, ?, ?)",
                (job_id, stage, stamp),
            )
            return cursor.lastrowid or 0

        return await self._write(insert)

    async def end_stage(self, run_id: int) -> None:
        """Record that the stage run ``run_id`` (from :meth:`start_stage`) ends now."""
        stamp = _ts(self.clock())
        await self._write(
            lambda conn: conn.execute(
                "UPDATE stage_times SET ended_at = ? WHERE id = ?", (stamp, run_id)
            )
        )

    async def close_open_stages(self) -> int:
        """End the stage runs a crash left open (crash recovery, before blocks are reset):
        at the job's last recorded activity (a translation saved or started, a revision, an
        engine call), or where the run started when there is none. Returns the count."""

        def update(conn: sqlite3.Connection) -> int:
            cursor = conn.execute(
                "UPDATE stage_times SET ended_at = MAX(started_at,"
                " COALESCE((SELECT MAX(updated_at) FROM translations t"
                "  WHERE t.job_id = stage_times.job_id), started_at),"
                " COALESCE((SELECT MAX(created_at) FROM revisions r"
                "  WHERE r.job_id = stage_times.job_id), started_at),"
                " COALESCE((SELECT MAX(created_at) FROM usage u"
                "  WHERE u.job_id = stage_times.job_id), started_at))"
                " WHERE ended_at IS NULL"
            )
            return cursor.rowcount

        return await self._write(update)

    async def stage_durations(self) -> StageDurations:
        """How long each stage ran, over all the book's jobs (see :class:`StageDurations`)."""

        def query(conn: sqlite3.Connection) -> StageDurations:
            totals: dict[str, float] = {"analyze": 0.0, "translate": 0.0, "review": 0.0}
            current: tuple[TimedStage, datetime] | None = None
            rows = conn.execute(
                "SELECT stage, started_at, ended_at FROM stage_times ORDER BY id"
            ).fetchall()
            for stage, started, ended in rows:
                start = datetime.fromisoformat(started)
                if ended is None:
                    current = (stage, start)
                    continue
                seconds = (datetime.fromisoformat(ended) - start).total_seconds()
                totals[stage] += max(0.0, seconds)
            return StageDurations(
                analyze_ms=round(totals["analyze"] * 1000),
                translate_ms=round(totals["translate"] * 1000),
                review_ms=round(totals["review"] * 1000),
                current_stage=None if current is None else current[0],
                current_started_at=None if current is None else current[1],
            )

        return await self._read(query)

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

    # ------------------------------------------------------------ QA findings

    async def replace_findings(
        self, block_ids: Iterable[str], findings: Sequence[FindingLike]
    ) -> None:
        """Replace the findings of ``block_ids`` (the blocks that were checked) with
        ``findings``, in one transaction. Every finding must belong to one of those blocks.
        Dismissals are kept: they hold while the translation is unchanged."""
        ids = list(dict.fromkeys(block_ids))
        stray = {f.block_id for f in findings} - set(ids)
        if stray:
            raise ValueError(f"findings for blocks that were not checked: {sorted(stray)}")
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> None:
            _statuses(conn, ids)
            _delete_findings(conn, ids)
            conn.executemany(
                'INSERT INTO qa_findings (block_id, "check", severity, message, data, created_at)'
                " VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        f.block_id,
                        f.check,
                        f.severity,
                        f.message,
                        json.dumps(dict(f.data), ensure_ascii=False),
                        stamp,
                    )
                    for f in findings
                ],
            )

        await self._write(update)

    async def findings(
        self,
        *,
        document_idx: int | None = None,
        check: str | None = None,
        severity: str | None = None,
        offset: int = 0,
        limit: int | None = None,
        include_dismissed: bool = False,
    ) -> tuple[list[FindingRecord], int]:
        """Findings in reading order (then check order), filtered and paginated, with the
        total number that match the filters. Dismissed findings are left out unless
        ``include_dismissed``."""
        where: list[str] = [] if include_dismissed else [f"NOT {_DISMISSED}"]
        params: list[Any] = []
        if document_idx is not None:
            where.append("b.document_idx = ?")
            params.append(document_idx)
        if check is not None:
            where.append('f."check" = ?')
            params.append(check)
        if severity is not None:
            where.append("f.severity = ?")
            params.append(severity)
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        select = (
            f"SELECT {_FINDING_COLUMNS}{_FINDING_FROM}{_FINDING_DISMISSAL}{clause}"
            " ORDER BY b.document_idx, b.seq, f.id LIMIT ? OFFSET ?"
        )
        count = f"SELECT count(*){_FINDING_FROM}{clause}"

        def query(conn: sqlite3.Connection) -> tuple[list[FindingRecord], int]:
            rows = conn.execute(select, [*params, -1 if limit is None else limit, offset])
            records = [_finding_record(row) for row in rows]
            total: tuple[int] = conn.execute(count, params).fetchone()
            return records, total[0]

        return await self._read(query)

    async def findings_for(self, block_ids: Sequence[str]) -> dict[str, list[FindingRecord]]:
        """The findings of each block, dismissed ones included (blocks without findings are
        left out)."""
        ids = list(dict.fromkeys(block_ids))

        def query(conn: sqlite3.Connection) -> dict[str, list[FindingRecord]]:
            result: dict[str, list[FindingRecord]] = {}
            for part in _in_batches(ids):
                rows = conn.execute(
                    f"SELECT {_FINDING_COLUMNS}{_FINDING_FROM}{_FINDING_DISMISSAL}"
                    f" WHERE f.block_id IN ({_placeholders(len(part))}) ORDER BY f.id",
                    part,
                )
                for row in rows:
                    record = _finding_record(row)
                    result.setdefault(record.block_id, []).append(record)
            return result

        return await self._read(query)

    async def finding_summary(
        self, document_idx: int | None = None, *, include_dismissed: bool = False
    ) -> FindingSummary:
        """Finding counts per check and per severity, for one document or the whole book
        (dismissed findings left out unless ``include_dismissed``)."""
        conditions: list[str] = [] if include_dismissed else [f"NOT {_DISMISSED}"]
        if document_idx is not None:
            conditions.append("b.document_idx = ?")
        clause = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        params: tuple[Any, ...] = () if document_idx is None else (document_idx,)
        sql = f'SELECT f.block_id, f."check", f.severity{_FINDING_FROM}{clause}'

        def query(conn: sqlite3.Connection) -> FindingSummary:
            by_check: dict[str, int] = {}
            by_severity: dict[str, int] = {}
            blocks: set[str] = set()
            total = 0
            for block_id, check, severity in conn.execute(sql, params):
                total += 1
                blocks.add(block_id)
                by_check[check] = by_check.get(check, 0) + 1
                by_severity[severity] = by_severity.get(severity, 0) + 1
            return FindingSummary(
                total=total, blocks=len(blocks), by_check=by_check, by_severity=by_severity
            )

        return await self._read(query)

    async def dismiss_finding(self, block_id: str, check: str) -> bool:
        """Mark the block's ``check`` finding as fine for its current translation (the user's
        call: it replaces a review dismissal). ``False`` (nothing written) when the block has
        no such finding. Raises :class:`UnknownBlockError`."""
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> bool:
            _statuses(conn, [block_id])
            found = conn.execute(
                'SELECT 1 FROM qa_findings WHERE block_id = ? AND "check" = ? LIMIT 1',
                (block_id, check),
            ).fetchone()
            row: tuple[str | None] = conn.execute(
                "SELECT text FROM translations WHERE block_id = ?", (block_id,)
            ).fetchone()
            digest = text_hash(row[0])
            if found is None or digest is None:
                return False
            conn.execute(
                'INSERT INTO qa_dismissals (block_id, "check", text_hash, created_at)'
                ' VALUES (?, ?, ?, ?) ON CONFLICT (block_id, "check")'
                " DO UPDATE SET text_hash = excluded.text_hash, created_at = excluded.created_at,"
                " dismissed_by = 'user', reason = NULL, engine = NULL, model = NULL,"
                " job_id = NULL",
                (block_id, check, digest, stamp),
            )
            return True

        return await self._write(update)

    async def review_dismissals(
        self,
        alarms: Mapping[str, tuple[str, Mapping[str, str]]],
        engine: str,
        model: str | None,
        job_id: int | None,
    ) -> list[str]:
        """Record the false alarms the LLM review pass found: ``block id → (the translation
        it judged, {check: reason})``.

        A block's findings are marked as fine only while it is ``done`` with exactly that
        translation (an ``edited`` block, or one changed meanwhile, is left alone), and only
        for checks it has a finding of. A dismissal that already holds for the text (say,
        the user's) is kept. Returns the ids of the blocks with a dismissal written.
        """
        ids = list(alarms)
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> list[str]:
            _statuses(conn, ids)
            written: list[str] = []
            for block_id in ids:
                text, reasons = alarms[block_id]
                row: tuple[str] | None = conn.execute(
                    "SELECT text FROM translations"
                    " WHERE block_id = ? AND status = 'done' AND text = ?",
                    (block_id, text),
                ).fetchone()
                if row is None:
                    continue
                digest = text_hash(row[0])
                wrote = False
                for check, reason in reasons.items():
                    found = conn.execute(
                        'SELECT 1 FROM qa_findings WHERE block_id = ? AND "check" = ? LIMIT 1',
                        (block_id, check),
                    ).fetchone()
                    if found is None:
                        continue
                    cursor = conn.execute(
                        'INSERT INTO qa_dismissals (block_id, "check", text_hash, created_at,'
                        " dismissed_by, reason, engine, model, job_id)"
                        " VALUES (?, ?, ?, ?, 'review', ?, ?, ?, ?)"
                        ' ON CONFLICT (block_id, "check") DO UPDATE SET'
                        " text_hash = excluded.text_hash, created_at = excluded.created_at,"
                        " dismissed_by = 'review', reason = excluded.reason,"
                        " engine = excluded.engine, model = excluded.model,"
                        " job_id = excluded.job_id"
                        " WHERE qa_dismissals.text_hash != excluded.text_hash",
                        (block_id, check, digest, stamp, reason, engine, model, job_id),
                    )
                    wrote = wrote or cursor.rowcount > 0
                if wrote:
                    written.append(block_id)
            return written

        return await self._write(update)

    async def undismiss_finding(self, block_id: str, check: str) -> bool:
        """Undo a dismissal; ``False`` when there was none. Raises :class:`UnknownBlockError`."""

        def update(conn: sqlite3.Connection) -> bool:
            _statuses(conn, [block_id])
            cursor = conn.execute(
                'DELETE FROM qa_dismissals WHERE block_id = ? AND "check" = ?', (block_id, check)
            )
            return cursor.rowcount > 0

        return await self._write(update)

    # ------------------------------------------------------------ revisions

    async def revise_translations(
        self,
        changes: Mapping[str, tuple[str, str]],
        engine: str,
        model: str | None,
        job_id: int | None,
        notes: Mapping[str, Sequence[RevisionNote]] | None = None,
    ) -> list[str]:
        """Apply LLM review corrections: ``block id → (old text, new text)``.

        A block is revised only while it is ``done`` with exactly ``old text`` (an ``edited``
        block, or one changed meanwhile, is left alone); each revision is recorded and the
        block's findings are deleted. Returns the revised ids.

        ``notes`` (block id → the edits' category, severity and reason) are stored with the
        revision, merged by :func:`merge_revision_notes` when there are several.
        """
        ids = list(changes)
        stamp = _ts(self.clock())
        merged = {block_id: merge_revision_notes(list(n)) for block_id, n in (notes or {}).items()}

        def update(conn: sqlite3.Connection) -> list[str]:
            _statuses(conn, ids)
            revised: list[str] = []
            for block_id in ids:
                old, new = changes[block_id]
                cursor = conn.execute(
                    "UPDATE translations SET text = ?, engine = ?, model = ?, updated_at = ?"
                    " WHERE block_id = ? AND status = 'done' AND text = ?",
                    (new, engine, model, stamp, block_id, old),
                )
                if cursor.rowcount == 0:
                    continue
                category, severity, reason = merged.get(block_id, (None, None, None))
                conn.execute(
                    "INSERT INTO revisions (block_id, job_id, old_text, new_text, engine, model,"
                    " created_at, category, severity, reason)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        block_id,
                        job_id,
                        old,
                        new,
                        engine,
                        model,
                        stamp,
                        category,
                        severity,
                        reason,
                    ),
                )
                revised.append(block_id)
            if revised:
                _text_changed(conn, revised)
                self._touch(conn, stamp)
            return revised

        return await self._write(update)

    async def revisions_for(self, block_ids: Sequence[str]) -> dict[str, list[RevisionRecord]]:
        """The revisions of each block, newest first (blocks without any are left out)."""
        ids = list(dict.fromkeys(block_ids))

        def query(conn: sqlite3.Connection) -> dict[str, list[RevisionRecord]]:
            result: dict[str, list[RevisionRecord]] = {}
            for part in _in_batches(ids):
                rows = conn.execute(
                    f"SELECT {_REVISION_COLUMNS} FROM revisions"  # noqa: S608 - constant parts
                    f" WHERE block_id IN ({_placeholders(len(part))}) ORDER BY id DESC",
                    part,
                )
                for row in rows:
                    record = _revision_record(row)
                    result.setdefault(record.block_id, []).append(record)
            return result

        return await self._read(query)

    async def revised_in_job(self, job_id: int) -> set[str]:
        """The blocks the review pass of ``job_id`` revised, or whose findings it marked as
        false alarms."""

        def query(conn: sqlite3.Connection) -> set[str]:
            rows = conn.execute(
                "SELECT block_id FROM revisions WHERE job_id = ?"
                " UNION SELECT block_id FROM qa_dismissals"
                " WHERE job_id = ? AND dismissed_by = 'review'",
                (job_id, job_id),
            )
            return {row[0] for row in rows}

        return await self._read(query)

    # ------------------------------------------------------------ embeddings (E17)

    async def embeddings(self, model: str, text_hashes: Iterable[str]) -> dict[str, bytes]:
        """The stored vectors of ``model`` for ``text_hashes`` (``hash → packed vector``);
        hashes without one are left out."""
        hashes = list(dict.fromkeys(text_hashes))

        def query(conn: sqlite3.Connection) -> dict[str, bytes]:
            found: dict[str, bytes] = {}
            for batch in _in_batches(hashes):
                marks = _placeholders(len(batch))
                sql = f"SELECT text_hash, vector FROM embeddings WHERE model = ? AND text_hash IN ({marks})"  # noqa: E501, S608
                rows = conn.execute(sql, (model, *batch))
                found.update({row[0]: bytes(row[1]) for row in rows})
            return found

        return await self._read(query)

    async def save_embeddings(self, model: str, vectors: Mapping[str, bytes]) -> None:
        """Store ``hash → packed vector`` for ``model`` (an existing row is replaced)."""

        def update(conn: sqlite3.Connection) -> None:
            conn.executemany(
                "INSERT OR REPLACE INTO embeddings (model, text_hash, vector) VALUES (?, ?, ?)",
                [(model, key, value) for key, value in vectors.items()],
            )

        await self._write(update)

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

    # ------------------------------------------------------------ book metadata (E16)

    async def book_metadata(self, language: str) -> BookMetadataRecord | None:
        """The title and authors stored for ``language``, or ``None``."""

        def query(conn: sqlite3.Connection) -> BookMetadataRecord | None:
            return _book_metadata(conn, language)

        return await self._read(query)

    async def save_book_metadata(
        self,
        language: str,
        title: str,
        authors: Sequence[str],
        *,
        origin: MetadataOrigin,
        engine: str | None = None,
        model: str | None = None,
        mode: MetadataSaveMode,
    ) -> BookMetadataRecord | None:
        """Store the title and authors for ``language``; returns the stored row, or ``None``
        when nothing was written.

        ``mode``: ``insert`` writes only when ``language`` has no row yet (the job's
        suggestion); ``keep_edit`` also replaces an engine row, but never a user's edit;
        ``replace`` always writes.
        """
        stamp = _ts(self.clock())
        values = (
            language,
            title,
            json.dumps(list(authors), ensure_ascii=False),
            origin,
            engine,
            model,
            stamp,
        )
        sql = _SAVE_METADATA[mode]

        def update(conn: sqlite3.Connection) -> BookMetadataRecord | None:
            cursor = conn.execute(sql, values)
            if cursor.rowcount == 0:
                return None
            self._touch(conn, stamp)
            return _book_metadata(conn, language)

        return await self._write(update)

    async def delete_book_metadata(self, language: str) -> bool:
        """Forget the title and authors of ``language``; ``False`` if there were none."""
        stamp = _ts(self.clock())

        def update(conn: sqlite3.Connection) -> bool:
            cursor = conn.execute("DELETE FROM book_metadata WHERE language = ?", (language,))
            if cursor.rowcount == 0:
                return False
            self._touch(conn, stamp)
            return True

        return await self._write(update)


__all__ = [
    "ANY_CHECK",
    "TERMINAL_JOB_STATUSES",
    "BlockRecord",
    "BookMetadataRecord",
    "DocumentInfo",
    "DocumentProgress",
    "FindingLike",
    "FindingRecord",
    "FindingSummary",
    "JobRecord",
    "JobStatus",
    "MetadataOrigin",
    "MetadataSaveMode",
    "Progress",
    "ProjectInfo",
    "Repository",
    "RevisionRecord",
    "StatusCounts",
    "TranslationRecord",
    "TranslationStatus",
    "UsageSummary",
    "populate_project",
]
