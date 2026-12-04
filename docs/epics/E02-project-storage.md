# E02: Project storage (folder + SQLite)

**Status:** Done · **Depends on:** E01 · **MVP:** yes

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
- [x] **Paths:** slug generation (unicode titles, collisions, `../` attempts); layout paths.
- [x] **Migrations:** a fresh database reaches the latest version; re-running is a no-op; a deliberately broken migration rolls back (test-only migration dir).
- [x] **Import (integration):** the fixture EPUB gives the expected document and block counts, every translation `pending`, and `pipeline.yaml` and `glossary.yaml` present; a failure during segmentation leaves no folder behind.
- [x] **list/open/delete:** progress counts are correct after a few state changes; delete removes the folder.
- [x] **State machine (unit):** every legal transition succeeds; every illegal one raises; `edited` survives `save_translations`; `reset_stale_in_progress` goes back to `pending`.
- [x] **State machine (Hypothesis, stateful):** random operation sequences never violate the invariants (an `edited` block is never overwritten; counts always sum to the total).
- [x] **Concurrency:** concurrent async reads during a write transaction don't error (WAL).
- [x] **Usage:** summaries aggregate correctly per job and overall.

## Deliverables

- `storage/**`
- the preset YAML stubs needed by import (`pipeline/presets/fast.yaml`, `quality.yaml`), with a minimal schema that E04 extends
- tests

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done)
- [x] Architecture §6 matches the shipped schema.

## Kick-off prompt
> Implement epic E02 described in `docs/epics/E02-project-storage.md`. Read `docs/architecture.md` §3 and §6 and ADR 0005 first. Use the E01 reader and segmenter for import. Write the state-machine tests (including the Hypothesis stateful test) before the repository implementation.

## Notes / follow-ups
- **Where things live:** `storage/{paths,db,errors,repository,project}.py`, `storage/migrations/0001_init.sql`; the minimal `PipelineConfig` and presets in `pipeline/config.py` + `pipeline/presets/{fast,quality}.yaml` (its final home, so E04 extends it in place); the glossary model and file I/O in `pipeline/glossary.py`. Tests: `tests/unit/storage/`, `tests/unit/pipeline/test_config.py`, `tests/integration/storage/test_projects.py`.
- **Deviations / decisions taken in E02:**
  - **API shape:** project operations are methods of `ProjectStore(data_dir)` (the "ProjectStore" of the architecture diagram): `await store.create_project(file, target_language, preset="fast", *, title=None, source_language=None, format_options=None)`, `open_project(slug)`, `list_projects()` (`ProjectSummary`: `ProjectInfo` + overall `StatusCounts`, most recently updated first) and `delete_project(slug)`. `ProjectPaths(data_dir, slug)` takes the data dir explicitly.
  - **Async:** stdlib `sqlite3` + `asyncio.to_thread`, one short-lived connection per repository call (no `aiosqlite`); documented in ADR 0005 and architecture §6. A call whose awaiting task is cancelled still completes its transaction in the worker thread.
  - **Schema additions** to architecture §6 (updated): `project.source_file`, `original_filename`, `book_language`, `format_options` (the E01 follow-up: the `FormatOptions` used at import are stored and `ProjectInfo.format_options` returns them); `usage.cache_write_tokens` and `cost_usd` (E03's `Usage` reports both); `NOT NULL` constraints, foreign keys from `translations.job_id`/`usage.job_id` to `jobs`, a unique `(document_idx, seq)` index and an index on `usage.job_id`.
  - **State machine:** architecture §3 now has an explicit transition table. Beyond the diagram: `failed → in_progress` is direct (a job translates `pending` and `failed` blocks); a manual edit is allowed from every state; `save_translations` and `mark_failed` *skip* `edited` blocks (returning only the ids they changed) instead of raising, so a user edit made while a chunk is in flight wins. Batches are atomic: one illegal id raises `InvalidTransition(operation, offending)` and nothing is written. Unknown ids raise `UnknownBlockError`.
  - **`pending_blocks()` returns `pending` *and* `failed` blocks** (what a job should translate), in reading order.
  - **Extra repository methods** that the import/export and API need: `project_info()`, `set_languages()`, `book()` (rebuilds the imported `Book`, round-trip tested against the reader), `get_job()`, `jobs()`. `create_job(config, status=RUNNING)` takes a pydantic model or a mapping and stores a JSON snapshot; `update_job_status()` replaces `reason`/`resume_after` (None clears them) and sets `finished_at` for terminal statuses (`completed`, `failed`, `cancelled`, `interrupted`). `JobStatus` values: `running`, `paused`, `completed`, `failed`, `cancelled`, `interrupted`.
  - **Slugs:** NFKD + a small transliteration table (ß→ss, æ→ae, œ→oe, ø→o, ł→l, ...), apostrophes dropped (`alices-adventures`), max 64 characters cut at a word boundary, `book` when nothing ASCII is left (e.g. CJK titles), Windows device names (`con`, `nul`, ...) get a `-book` suffix. The title override (`title=`) decides the slug and is stored as the project title (and `Repository.book()` returns it).
  - **Source file:** stored as `source.<ext>` with the format's canonical extension (`.epub`, `.txt`, `.md`); `ProjectPaths.source` finds it, `ProjectInfo.source_file` names it.
  - **Minimal `PipelineConfig`:** validates `version` (1) and the languages (a BCP 47 shape check; `source_language` may be `auto`) and keeps every other section verbatim (`extra="allow"`). Presets carry the full architecture §4 layout. `save_config` writes a clean file (comments are not kept).
  - **Languages** live in `pipeline.yaml` (source of truth) and are mirrored into the `project` row by `Project.save_pipeline()`; the row's `source_language` is the one given at import, else the book's metadata language.
  - Lint: `ASYNC240` (blocking `pathlib` calls in async functions) is ignored under `tests/`.
  - No new dependencies.
- **Follow-ups for later epics:**
  - E04: extend `PipelineConfig` in `pipeline/config.py` in place (typed `engine`/`stages`/`output`/`segmentation`, `extra="forbid"`); keep `load_preset`, `load_config`, `save_config`, `ConfigError`, `UnknownPresetError`. Use `ProjectInfo.format_options` (plus `segmentation.skip_selectors` from `pipeline.yaml`, if they should apply) when calling the E01 writer at export, and `Repository.book()` for the `Book`.
  - E04: at startup, call `reset_stale_in_progress()` and mark jobs left `running` as `interrupted` with `update_job_status()` (there is no bulk helper yet). Use `record_usage(job_id, engine, model, usage)` with E03's `Usage`.
  - E04: `obt translate FILE` "creates or reuses a project": storage has no lookup by source file; match on `ProjectInfo.original_filename`/title, or add a source checksum column in a `0002` migration.
  - E05: `POST .../blocks/{id}/retranslate` needs a user-driven transition back to `pending` (from `done`, `failed` or `edited`), which the state machine does not have yet; add it to the repository, the §3 table and the state-machine tests. `PATCH` must validate placeholders (`placeholders.validate`) before `edit_translation()`, which stores any text.
  - E05: `ProjectStore` operations raise `InvalidSlugError` (a `ValueError`) and `ProjectNotFoundError` (a `LookupError`); map them to 400/404. `create_project` raises the E01 `BookError`s, `UnknownPresetError` and `ValueError` (bad language) before writing anything.
