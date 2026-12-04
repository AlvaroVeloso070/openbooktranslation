# E02: Project storage (folder + SQLite)

**Status:** Not started · **Depends on:** E01 · **MVP:** yes

## Goal

Importing a book creates a self-contained project folder with an SQLite database holding every block and its translation state. A typed repository layer gives the pipeline, CLI and API safe, consistent access.

## Context

- [architecture.md §6](../architecture.md#6-storage): layout and schema
- [architecture.md §3 (translation state)](../architecture.md#translation-state)
- [ADR 0005](../adr/0005-local-storage-project-folder-sqlite.md)

## Scope

**In:**
- `storage/paths.py`, `storage/db.py`, `storage/migrations/0001_init.sql`
- `storage/repository.py`, `storage/project.py`
- slug generation
- `pipeline.yaml` and `glossary.yaml` file I/O. The minimal models live here; the full `PipelineConfig` comes in E04, so keep the model in one place and extend it there.

**Out:**
- Job execution (E04)
- HTTP (E05)

## Stories

### E02-1 Paths and project layout
As the app, I want deterministic project paths, so that every component finds project files the same way.

**Acceptance criteria**
- `ProjectPaths(slug)` exposes `root`, `source`, `db`, `pipeline`, `glossary` and `output_dir`, under `<data_dir>/projects/<slug>/`.
- Slugs are generated from the title as ASCII, lowercase and hyphenated, with a numeric suffix on collision. Path traversal is impossible.

### E02-2 Database and migrations
As a maintainer, I want versioned schema migrations, so that old projects keep opening after upgrades.

**Acceptance criteria**
- `open_db(path)` enables WAL and foreign keys, then applies pending migrations in order, based on `PRAGMA user_version`.
- `0001_init.sql` matches architecture §6.
- A migration failure rolls back and leaves the database at its previous version.

### E02-3 Import a book into a project
As a user, I want to import a book file, so that it becomes a project I can configure and translate.

**Acceptance criteria**
- `create_project(file, target_language, preset="fast")`:
  1. copies the source
  2. reads and segments it (E01)
  3. inserts documents and blocks, and creates `translations` rows with status `pending`
  4. writes `pipeline.yaml` from the preset and an empty `glossary.yaml`

  All of this is transactional: on failure, no partial folder remains.
- `open_project(slug)`, `list_projects()` (with progress counts by status) and `delete_project(slug)` are provided.
- Importing the same file twice creates two projects with distinct slugs.

### E02-4 Repository layer
As the pipeline and API, I want typed queries, so that no SQL is scattered across the codebase.

**Acceptance criteria**
- **Queries:**
  - `documents()`
  - `blocks(document_idx, status=None, offset, limit)`
  - `pending_blocks(scope=None)`
  - `get_translation(block_id)`
  - `progress()`: counts by status, overall and per document
- **Translation state transitions**, which enforce the state machine in architecture §3:
  - `mark_in_progress(ids, job_id)`
  - `save_translations(dict, engine, model, job_id)`
  - `mark_failed(ids, error)`
  - `edit_translation(block_id, text)`: status `edited`
  - `reset_stale_in_progress()`
- **Invariants:**
  - `edited` is never overwritten by `save_translations`
  - illegal transitions raise `InvalidTransition`
- **Jobs and usage:**
  - `create_job`, `update_job_status`, `latest_job`
  - `record_usage`, `usage_summary(job_id | None)`
- An async-safe API: blocking sqlite3 runs in a worker thread, or `aiosqlite` is used. Document the choice in ADR 0005 if it differs.

## Required tests
- [ ] **Paths:** slug generation (unicode titles, collisions, `../` attempts); layout paths.
- [ ] **Migrations:** a fresh database reaches the latest version; re-running is a no-op; a deliberately broken migration rolls back (test-only migration dir).
- [ ] **Import (integration):** the fixture EPUB gives the expected document and block counts, every translation `pending`, and `pipeline.yaml` and `glossary.yaml` present; a failure during segmentation leaves no folder behind.
- [ ] **list/open/delete:** progress counts are correct after a few state changes; delete removes the folder.
- [ ] **State machine (unit):** every legal transition succeeds; every illegal one raises; `edited` survives `save_translations`; `reset_stale_in_progress` goes back to `pending`.
- [ ] **State machine (Hypothesis, stateful):** random operation sequences never violate the invariants (an `edited` block is never overwritten; counts always sum to the total).
- [ ] **Concurrency:** concurrent async reads during a write transaction don't error (WAL).
- [ ] **Usage:** summaries aggregate correctly per job and overall.

## Deliverables

- `storage/**`
- the preset YAML stubs needed by import (`pipeline/presets/fast.yaml`, `quality.yaml`), with a minimal schema that E04 extends
- tests

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] Architecture §6 matches the shipped schema.

## Kick-off prompt
> Implement epic E02 described in `docs/epics/E02-project-storage.md`. Read `docs/architecture.md` §3 and §6 and ADR 0005 first. Use the E01 reader and segmenter for import. Write the state-machine tests (including the Hypothesis stateful test) before the repository implementation.

## Notes / follow-ups
-
