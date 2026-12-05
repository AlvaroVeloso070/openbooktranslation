"""SQLite connections and forward-only schema migrations.

Migrations are SQL files named ``NNNN_description.sql`` in :mod:`.migrations`, numbered from
``0001`` without gaps. The database records the last applied one in ``PRAGMA user_version``.
Each migration runs in its own transaction together with the ``user_version`` bump, so a failing
migration leaves the database at its previous version.

Connections use autocommit mode (``isolation_level=None``): every transaction is explicit
(``BEGIN IMMEDIATE`` ... ``COMMIT``), which keeps transaction boundaries visible in the code.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 10_000
_MIGRATION_NAME_RE = re.compile(r"(\d{4})_[a-z0-9_]+\.sql")


class MigrationError(Exception):
    """The schema could not be brought up to date."""


class DatabaseTooNewError(MigrationError):
    """The database was written by a newer version of the app."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


def _builtin_migrations() -> Traversable:
    return resources.files("openbooktranslation.storage") / "migrations"


def load_migrations(directory: Traversable | Path | None = None) -> list[Migration]:
    """Load the migrations in ``directory`` (default: the built-in ones), in order."""
    source = _builtin_migrations() if directory is None else directory
    migrations: list[Migration] = []
    for entry in source.iterdir():
        if not entry.name.endswith(".sql"):
            continue
        match = _MIGRATION_NAME_RE.fullmatch(entry.name)
        if match is None:
            raise MigrationError(f"badly named migration {entry.name!r} (want NNNN_name.sql)")
        migrations.append(Migration(int(match[1]), entry.name, entry.read_text(encoding="utf-8")))
    migrations.sort(key=lambda m: (m.version, m.name))
    for expected, migration in enumerate(migrations, start=1):
        if migration.version != expected:
            raise MigrationError(
                f"migrations must be numbered 1, 2, 3, ... without gaps or duplicates;"
                f" found {migration.name!r} where version {expected} was expected"
            )
    return migrations


def latest_version(migrations: list[Migration] | None = None) -> int:
    """The schema version a fully migrated database has."""
    return len(load_migrations() if migrations is None else migrations)


def text_hash(text: str | None) -> str | None:
    """SHA-256 (hex) of a text; SQL queries call it as ``obt_text_hash(text)``."""
    return None if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()


def connect(path: Path) -> sqlite3.Connection:
    """Open a connection in autocommit mode with foreign keys on and a busy timeout.

    The connection has the SQL function ``obt_text_hash(text)`` (:func:`text_hash`). The
    database must already exist and be migrated; use :func:`open_db` for that.
    """
    conn = sqlite3.connect(path, isolation_level=None, timeout=BUSY_TIMEOUT_MS / 1000)
    try:
        conn.create_function("obt_text_hash", 1, text_hash, deterministic=True)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    except BaseException:
        conn.close()
        raise
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    row: tuple[int] = conn.execute("PRAGMA user_version").fetchone()
    return row[0]


def migrate(conn: sqlite3.Connection, migrations: list[Migration]) -> int:
    """Apply the pending ``migrations`` in order; return how many were applied."""
    current = schema_version(conn)
    latest = latest_version(migrations)
    if current > latest:
        raise DatabaseTooNewError(
            f"database schema version {current} is newer than this app supports ({latest});"
            " upgrade OpenBookTranslation"
        )
    applied = 0
    for migration in migrations[current:]:
        # executescript() runs the whole script; BEGIN/COMMIT make it one transaction, and
        # the user_version bump is part of it.
        script = (
            f"BEGIN IMMEDIATE;\n{migration.sql}\n;\n"
            f"PRAGMA user_version = {migration.version};\nCOMMIT;"
        )
        try:
            conn.executescript(script)
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise MigrationError(f"migration {migration.name} failed: {exc}") from exc
        logger.debug("applied migration %s", migration.name)
        applied += 1
    return applied


def open_db(path: Path, *, migrations_dir: Traversable | Path | None = None) -> sqlite3.Connection:
    """Open (or create) a project database: WAL, foreign keys, pending migrations applied.

    ``migrations_dir`` replaces the built-in migrations (for tests).
    """
    migrations = load_migrations(migrations_dir)
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        migrate(conn, migrations)
    except BaseException:
        conn.close()
        raise
    return conn
