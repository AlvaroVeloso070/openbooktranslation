# ADR 0005: One folder plus one SQLite database per project

- **Status:** Accepted; amended by [0014](0014-translated-title-and-export-file-names.md) (exports in `output/` are named after the translated title and authors)
- **Date:** 2026-12-04

## Context

Translating a book takes many LLM requests over hours or days. Usage limits interrupt it, and the user edits the results. State must survive crashes, pauses and restarts, and it must stay on the user's machine.

## Decision

- **Data directory:** `platformdirs.user_data_dir("openbooktranslation")`. It can be overridden with `--data-dir` or `OBT_DATA_DIR`.
- **Each project** is a folder containing:
  - the untouched source file
  - `project.sqlite`: blocks, translations, jobs, usage
  - `pipeline.yaml`
  - `glossary.yaml`
  - `output/`
- **Database setup:**
  - SQLite in WAL mode
  - the schema is versioned with `PRAGMA user_version` and forward-only SQL migrations
- **Editable YAML:** the files the user may want to hand-edit (`pipeline.yaml`, `glossary.yaml`) are YAML and validated with pydantic on load.

## Consequences

- Projects are portable. Zip the folder to back it up or move it.
- No server database. The standard library `sqlite3` is enough, used through a thin repository layer (async wrapper or `aiosqlite`).
- A single writer per project during a job, enforced by `JobManager`.

## Implementation notes (E02)

- **Async access:** the standard library `sqlite3`, called through `asyncio.to_thread` with one short-lived connection per repository call; no `aiosqlite` dependency. Connections use autocommit mode with explicit transactions (`BEGIN IMMEDIATE` for writes), so each repository write is exactly one transaction.
- **Atomic import:** a project is built in a hidden staging folder and renamed into place when complete, so a failed import leaves nothing behind.
