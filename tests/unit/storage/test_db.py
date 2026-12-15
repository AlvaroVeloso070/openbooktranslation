from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from openbooktranslation.qa import Finding
from openbooktranslation.storage.db import (
    DatabaseTooNewError,
    MigrationError,
    connect,
    latest_version,
    load_migrations,
    migrate,
    open_db,
    schema_version,
)
from openbooktranslation.storage.repository import Repository, RevisionNote

EXPECTED_TABLES = {
    "project",
    "documents",
    "blocks",
    "translations",
    "jobs",
    "usage",
    "qa_findings",
    "revisions",
    "qa_dismissals",
}


def _tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row[0] for row in rows}


def _write_migrations(directory: Path, files: dict[str, str]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for name, sql in files.items():
        (directory / name).write_text(sql, encoding="utf-8")
    return directory


def test_builtin_migrations_are_numbered_from_one() -> None:
    migrations = load_migrations()
    assert [m.version for m in migrations] == list(range(1, len(migrations) + 1))
    assert migrations[0].name == "0001_init.sql"
    assert latest_version() == len(migrations)


def test_fresh_database_reaches_the_latest_version(tmp_path: Path) -> None:
    with closing(open_db(tmp_path / "p.sqlite")) as conn:
        assert schema_version(conn) == latest_version()
        assert _tables(conn) >= EXPECTED_TABLES
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_reopening_is_a_no_op(tmp_path: Path) -> None:
    path = tmp_path / "p.sqlite"
    with closing(open_db(path)) as conn:
        conn.execute("INSERT INTO documents (idx, href, title) VALUES (0, 'a.xhtml', NULL)")
        schema = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    with closing(open_db(path)) as conn:
        assert schema_version(conn) == latest_version()
        assert conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == schema
        assert conn.execute("SELECT count(*) FROM documents").fetchone()[0] == 1


def test_connect_enables_foreign_keys(tmp_path: Path) -> None:
    path = tmp_path / "p.sqlite"
    open_db(path).close()
    with closing(connect(path)) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO blocks (id, document_idx, seq, locator, kind, source, spans, tokens)"
            " VALUES ('0009-00000', 9, 0, '/p', 'paragraph', 'x', '[]', 1)"
        )


def test_translation_status_is_constrained(tmp_path: Path) -> None:
    with closing(open_db(tmp_path / "p.sqlite")) as conn:
        conn.execute("INSERT INTO documents (idx, href) VALUES (0, 'a')")
        conn.execute(
            "INSERT INTO blocks (id, document_idx, seq, locator, kind, source, spans, tokens)"
            " VALUES ('0000-00000', 0, 0, '/p', 'paragraph', 'x', '[]', 1)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO translations (block_id, status) VALUES ('0000-00000', 'weird')"
            )


def test_migrations_apply_in_order_and_only_once(tmp_path: Path) -> None:
    migrations = _write_migrations(
        tmp_path / "migrations",
        {
            "0001_a.sql": "CREATE TABLE a (x INTEGER);",
            "0002_b.sql": "CREATE TABLE b (y INTEGER); INSERT INTO a VALUES (1);",
        },
    )
    path = tmp_path / "p.sqlite"
    with closing(open_db(path, migrations_dir=migrations)) as conn:
        assert schema_version(conn) == 2
    (migrations / "0003_c.sql").write_text("INSERT INTO a VALUES (3);", encoding="utf-8")
    with closing(open_db(path, migrations_dir=migrations)) as conn:
        assert schema_version(conn) == 3
        assert [r[0] for r in conn.execute("SELECT x FROM a ORDER BY x")] == [1, 3]


def test_broken_migration_rolls_back_to_the_previous_version(tmp_path: Path) -> None:
    migrations = _write_migrations(
        tmp_path / "migrations", {"0001_a.sql": "CREATE TABLE a (x INTEGER);"}
    )
    path = tmp_path / "p.sqlite"
    open_db(path, migrations_dir=migrations).close()
    (migrations / "0002_broken.sql").write_text(
        "CREATE TABLE b (y INTEGER);\nINSERT INTO a VALUES (1);\nTHIS IS NOT SQL;\n",
        encoding="utf-8",
    )

    with pytest.raises(MigrationError, match=r"0002_broken\.sql"):
        open_db(path, migrations_dir=migrations)

    with closing(connect(path)) as conn:
        assert schema_version(conn) == 1
        assert "b" not in _tables(conn)
        assert conn.execute("SELECT count(*) FROM a").fetchone()[0] == 0


def test_failure_in_a_later_migration_keeps_earlier_ones(tmp_path: Path) -> None:
    migrations = _write_migrations(
        tmp_path / "migrations",
        {
            "0001_a.sql": "CREATE TABLE a (x INTEGER);",
            "0002_broken.sql": "CREATE TABLE b (y INTEGER); INSERT INTO missing VALUES (1);",
        },
    )
    path = tmp_path / "p.sqlite"
    with pytest.raises(MigrationError):
        open_db(path, migrations_dir=migrations)
    with closing(connect(path)) as conn:
        assert schema_version(conn) == 1
        assert _tables(conn) == {"a"}


def test_database_newer_than_the_app_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "p.sqlite"
    open_db(path).close()
    with closing(connect(path)) as conn:
        conn.execute(f"PRAGMA user_version = {latest_version() + 1}")
    with pytest.raises(DatabaseTooNewError):
        open_db(path)


@pytest.mark.parametrize(
    "files",
    [
        {"0002_b.sql": "SELECT 1;"},
        {"0001_a.sql": "SELECT 1;", "0001_b.sql": "SELECT 1;"},
        {"init.sql": "SELECT 1;"},
    ],
    ids=["gap", "duplicate", "unnumbered"],
)
def test_badly_named_migrations_are_rejected(tmp_path: Path, files: dict[str, str]) -> None:
    migrations = _write_migrations(tmp_path / "migrations", files)
    with pytest.raises(MigrationError):
        load_migrations(migrations)


def test_non_sql_files_are_ignored(tmp_path: Path) -> None:
    migrations = _write_migrations(
        tmp_path / "migrations", {"0001_a.sql": "SELECT 1;", "README.md": "notes"}
    )
    assert [m.name for m in load_migrations(migrations)] == ["0001_a.sql"]


def test_migration_0002_adds_the_source_checksum_to_a_version_1_database(tmp_path: Path) -> None:
    builtin = load_migrations()
    assert builtin[1].name == "0002_source_checksum.sql"
    path = tmp_path / "p.sqlite"
    with closing(connect(path)) as conn:
        migrate(conn, builtin[:1])
        conn.execute(
            "INSERT INTO project (id, slug, title, authors, source_format, source_file,"
            " original_filename, target_language, format_options, created_at, updated_at)"
            " VALUES (1, 's', 't', '[]', 'md', 'source.md', 'a.md', 'de', '{}', 'x', 'x')"
        )
        assert schema_version(conn) == 1
    with closing(open_db(path)) as conn:
        assert schema_version(conn) == latest_version()
        columns = {row[1] for row in conn.execute("PRAGMA table_info(project)")}
        assert "source_sha256" in columns
        assert conn.execute("SELECT slug, source_sha256 FROM project").fetchone() == ("s", None)


def _v1_project_database(path: Path) -> None:
    """A project database as E02 wrote it (schema version 1), with one translated block."""
    with closing(connect(path)) as conn:
        migrate(conn, load_migrations()[:1])
        conn.executescript(
            """
            INSERT INTO project (id, slug, title, authors, source_format, source_file,
                original_filename, target_language, format_options, created_at, updated_at)
            VALUES (1, 's', 't', '[]', 'md', 'source.md', 'a.md', 'de', '{}',
                '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
            INSERT INTO documents (idx, href, title) VALUES (0, 'main-0000', 'One');
            INSERT INTO blocks (id, document_idx, seq, locator, kind, source, spans, tokens)
            VALUES ('0000-00000', 0, 0, 'l', 'paragraph', 'Hello there.', '[]', 3);
            INSERT INTO translations (block_id, status, text)
            VALUES ('0000-00000', 'done', 'Hallo.');
            """
        )
        assert schema_version(conn) == 1


async def test_migration_0003_adds_quality_tables_to_a_version_1_project(tmp_path: Path) -> None:
    builtin = load_migrations()
    assert builtin[2].name == "0003_quality.sql"
    path = tmp_path / "p.sqlite"
    _v1_project_database(path)

    with closing(open_db(path)) as conn:
        assert schema_version(conn) == latest_version()
        assert {"qa_findings", "revisions"} <= _tables(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(project)")}
        assert {"source_sha256", "analyzed_at"} <= columns

    repo = Repository(path)
    assert (await repo.project_info()).analyzed_at is None
    finding = Finding(block_id="0000-00000", check="length_ratio", severity="warning", message="m")
    await repo.replace_findings(["0000-00000"], [finding])
    assert (await repo.finding_summary()).by_check == {"length_ratio": 1}
    changes = {"0000-00000": ("Hallo.", "Hallo!")}
    assert await repo.revise_translations(changes, "fake", None, None) == ["0000-00000"]
    assert (await repo.get_block("0000-00000")).translation == "Hallo!"


async def test_migration_0004_upgrades_an_e11_era_project(tmp_path: Path) -> None:
    """A project written before E12 (schema 3, findings without data) keeps its findings,
    which get empty data, and can dismiss them."""
    assert load_migrations()[3].name == "0004_finding_data_dismissals.sql"
    path = tmp_path / "p.sqlite"
    _v1_project_database(path)
    with closing(connect(path)) as conn:
        migrate(conn, load_migrations()[:3])
        conn.execute(
            'INSERT INTO qa_findings (block_id, "check", severity, message, created_at)'
            " VALUES ('0000-00000', 'length_ratio', 'warning', 'the translation is much"
            " shorter than the original', '2026-06-01T00:00:00+00:00')"
        )
        assert schema_version(conn) == 3

    with closing(open_db(path)) as conn:
        assert schema_version(conn) == latest_version()
        assert "qa_dismissals" in _tables(conn)

    repo = Repository(path)
    [old] = (await repo.findings_for(["0000-00000"]))["0000-00000"]
    assert (old.data, old.dismissed) == ({}, False)
    assert old.message.startswith("the translation is much shorter")
    assert await repo.dismiss_finding("0000-00000", "length_ratio") is True
    assert (await repo.finding_summary()).total == 0


async def test_migration_0005_adds_book_metadata_to_an_e15_era_project(tmp_path: Path) -> None:
    """A project written before E16 (schema 4) keeps its rows and gets an empty
    ``book_metadata`` table: its exports use the original title until one is stored."""
    assert load_migrations()[4].name == "0005_book_metadata.sql"
    path = tmp_path / "p.sqlite"
    _v1_project_database(path)
    with closing(connect(path)) as conn:
        migrate(conn, load_migrations()[:4])
        assert schema_version(conn) == 4
        assert "book_metadata" not in _tables(conn)

    with closing(open_db(path)) as conn:
        assert schema_version(conn) == latest_version()
        assert "book_metadata" in _tables(conn)
        assert conn.execute("SELECT count(*) FROM book_metadata").fetchone() == (0,)

    repo = Repository(path)
    assert (await repo.get_block("0000-00000")).translation == "Hallo."
    assert await repo.book_metadata("de") is None
    saved = await repo.save_book_metadata("de", "Titel", ["Autorin"], origin="user", mode="insert")
    assert saved is not None
    assert (saved.title, saved.authors, saved.origin) == ("Titel", ["Autorin"], "user")


async def test_migration_0006_keeps_the_dismissals_of_an_e16_era_project(tmp_path: Path) -> None:
    """A project written before the review could mark findings as fine (schema 5) keeps its
    dismissals, now recorded as the user's."""
    assert load_migrations()[5].name == "0006_review_dismissals.sql"
    path = tmp_path / "p.sqlite"
    _v1_project_database(path)
    with closing(connect(path)) as conn:
        migrate(conn, load_migrations()[:5])
        conn.executescript(
            """
            INSERT INTO qa_findings (block_id, "check", severity, message, created_at)
            VALUES ('0000-00000', 'length_ratio', 'warning', 'm', '2026-06-01T00:00:00+00:00');
            INSERT INTO qa_dismissals (block_id, "check", text_hash, created_at)
            VALUES ('0000-00000', 'length_ratio', obt_text_hash('Hallo.'),
                '2026-06-02T00:00:00+00:00');
            """
        )
        assert schema_version(conn) == 5

    with closing(open_db(path)) as conn:
        assert schema_version(conn) == latest_version()

    repo = Repository(path)
    [old] = (await repo.findings_for(["0000-00000"]))["0000-00000"]
    assert old.dismissed is True
    assert old.dismissal is not None
    assert (old.dismissal.by, old.dismissal.reason, old.dismissal.model) == ("user", None, None)


async def test_migration_0009_keeps_the_revisions_of_an_e17_era_project(tmp_path: Path) -> None:
    """A project whose review rewrote whole paragraphs (schema 8) keeps its revisions, without
    a category, severity or reason; new revisions record them (E18-3)."""
    assert load_migrations()[8].name == "0009_revision_reasons.sql"
    path = tmp_path / "p.sqlite"
    _v1_project_database(path)
    with closing(connect(path)) as conn:
        migrate(conn, load_migrations()[:8])
        conn.execute(
            "INSERT INTO revisions (block_id, job_id, old_text, new_text, engine, model,"
            " created_at) VALUES ('0000-00000', NULL, 'Hallo', 'Hallo.', 'fake', 'm',"
            " '2026-06-01T00:00:00+00:00')"
        )
        assert schema_version(conn) == 8

    with closing(open_db(path)) as conn:
        assert schema_version(conn) == latest_version()
        columns = {row[1] for row in conn.execute("PRAGMA table_info(revisions)")}
        assert {"category", "severity", "reason"} <= columns

    repo = Repository(path)
    [old] = (await repo.revisions_for(["0000-00000"]))["0000-00000"]
    assert (old.new_text, old.category, old.severity, old.reason) == ("Hallo.", None, None, None)
    note = RevisionNote(category="grammar", severity="minor", reason="Punkt.")
    changes = {"0000-00000": ("Hallo.", "Hallo!")}
    assert await repo.revise_translations(changes, "fake", None, None, {"0000-00000": [note]})
    newest = (await repo.revisions_for(["0000-00000"]))["0000-00000"][0]
    assert (newest.category, newest.severity, newest.reason) == ("grammar", "minor", "Punkt.")


def test_a_fresh_database_has_the_revision_reasons(tmp_path: Path) -> None:
    with closing(open_db(tmp_path / "p.sqlite")) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(revisions)")}
    assert {"category", "severity", "reason"} <= columns


def test_dismissed_by_is_constrained(tmp_path: Path) -> None:
    path = tmp_path / "p.sqlite"
    _v1_project_database(path)
    with closing(open_db(path)) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            'INSERT INTO qa_dismissals (block_id, "check", text_hash, created_at, dismissed_by)'
            " VALUES ('0000-00000', 'glossary', 'h', 'now', 'robot')"
        )


def test_book_metadata_origin_is_constrained(tmp_path: Path) -> None:
    path = tmp_path / "p.sqlite"
    _v1_project_database(path)
    with closing(open_db(path)) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO book_metadata (language, title, authors, origin, updated_at)"
            " VALUES ('de', 't', '[]', 'robot', 'now')"
        )


def test_qa_findings_severity_is_constrained(tmp_path: Path) -> None:
    path = tmp_path / "p.sqlite"
    _v1_project_database(path)
    with closing(open_db(path)) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            'INSERT INTO qa_findings (block_id, "check", severity, message, created_at)'
            " VALUES ('0000-00000', 'x', 'fatal', 'm', 'now')"
        )
