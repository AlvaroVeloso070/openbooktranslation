# E04: Pipeline core, jobs and CLI

**Status:** Done · **Depends on:** E02, E03 · **MVP:** yes

## Goal

Translate a whole book end-to-end from the command line. This epic adds:
- pipeline configuration and presets
- deterministic chunking with context
- prompt templates
- the translate and rebuild stages
- a job manager with pause, resume and cancel
- in-process events

After this epic, `obt translate book.epub --to pt-BR` works with the `fake` engine and with real engines.

## Context

- [architecture.md §4](../architecture.md#4-pipeline): stages, chunk context, request contract, config YAML, jobs and events
- [architecture.md §5](../architecture.md#5-engines)
- [E02](E02-project-storage.md) repository API; [E03](E03-engines.md) engines

## Scope

**In:**
- `pipeline/{config,chunker,runner,events,jobs}.py`
- `pipeline/prompts/translate.j2`
- `pipeline/presets/*.yaml`
- `pipeline/stages/{translate,rebuild}.py`
- CLI commands: `translate`, `projects`, `doctor` (full), `export`

**Out:**
- The analyze and review stages and bilingual output (E07)
- HTTP and SSE transport (E05)

## Stories

### E04-1 PipelineConfig and presets
As a user, I want a validated, editable pipeline configuration, so that I can tune translations without touching code.

**Acceptance criteria**
- A `PipelineConfig` pydantic model matches the YAML in architecture §4.
  - Extends the minimal E02 model in place.
  - Unknown keys raise, with a helpful message.
- `fast.yaml` and `quality.yaml` presets.
- `load_config(path)` and `save_config(path, cfg)` keep comments where practical, otherwise write a clean file.
- The model's JSON schema is exported, for the UI to use in E06.

### E04-2 Chunker
As the pipeline, I want blocks grouped into right-sized chunks with context, so that requests are efficient and coherent.

**Acceptance criteria**
- `make_chunks(blocks, chunk_tokens)` follows the rules in architecture §4:
  - deterministic
  - never splits a block
  - never crosses a document boundary
  - an oversized block forms its own chunk
- `build_context(chunk, repo, previous_blocks)` returns the previous done or edited source/translation pairs from the same document.

### E04-3 Prompt templates
As a maintainer, I want prompts as templates, so that they can be improved without code changes.

**Acceptance criteria**
- `translate.j2` renders the system prompt from: source and target language, the style prompt, glossary entries filtered to terms that appear in the chunk, and the placeholder rules (keep every `⟦n⟧…⟦/n⟧` and `⟦n/⟧`; they may be reordered; never translate inside a placeholder token itself).
- It also states the output contract: JSON only, with the exact ids.
- Rendering is a pure function; snapshot-tested.

### E04-4 Translate stage and runner
As a user, I want the book translated chunk by chunk with automatic retries, so that transient model mistakes don't need my attention.

**Acceptance criteria**
- For each chunk:
  1. `mark_in_progress`
  2. call `engine.translate`
  3. on success, `save_translations` and `record_usage`
  4. on `InvalidOutput`, retry up to `max_retries`, then fall back to splitting the chunk in half once before marking blocks `failed`
- **Error handling:**
  - `RateLimited` and `AuthRequired` propagate to the job manager, which pauses the job
  - other `EngineError`s mark the chunk's blocks `failed` and continue
- Respects `engine.concurrency`.
- Emits the events from architecture §4.
- Scope can be limited to given document indexes.

### E04-5 Job manager: pause, resume, cancel, crash recovery
As a user with usage limits, I want jobs to pause and resume safely, so that I never lose work or pay twice.

**Acceptance criteria**
- `JobManager.start(project, scope=None)` creates a job row and runs an asyncio task. Only one running job per project is allowed (`JobAlreadyRunning`).
- **Pause:**
  - user request → `paused(reason="user")`
  - `RateLimited` → `paused(reason="rate_limited", resume_after=…)`, with optional auto-resume at `resume_after`
  - `AuthRequired` → `paused(reason="auth_required")`
- **Resume** continues with the pending and failed blocks.
- **Cancel** lets the in-flight chunk finish, then stops.
- At startup, `reset_stale_in_progress()` runs and jobs left `running` are marked `interrupted`.
- `EventBus` is an async pub/sub with bounded per-subscriber queues. Slow subscribers drop the oldest *progress* events, but never terminal events.

### E04-6 Rebuild stage and export
As a user, I want the translated file written out, so that I can read it.

**Acceptance criteria**
- `export(project, format)` calls the E01 writers for `epub`, `md` and `txt` (whichever is valid for the source) and writes to `output/<slug>.<target>.<ext>`.
- It returns a report: untranslated, failed and edited counts.

### E04-7 CLI
As a power user, I want everything available headless, so that I can script translations.

**Acceptance criteria**
- `obt translate FILE --to LANG [--engine ID] [--model M] [--preset fast|quality] [--format epub|md|txt] [--out PATH]`:
  - creates or reuses a project
  - runs the job with a rich progress bar
  - on a rate-limit pause, prints the resume time and exits with code 75 (EX_TEMPFAIL)
  - `obt translate --resume SLUG` continues
- `obt projects list|show SLUG|delete SLUG`
- `obt export SLUG [--format]`
- `obt doctor`: shows the health of every engine.

## Required tests
- [x] **Config:** presets load; unknown key error; round-trip save and load; the JSON schema is exported.
- [x] **Chunker (unit):** budget respected; document boundaries; oversized block alone; determinism.
- [x] **Chunker (Hypothesis):** for random block sizes, every block appears in exactly one chunk, in order, and no chunk except a single oversized block exceeds the budget.
- [x] **Context:** previous pairs come from the same document only, including edited blocks and excluding failed ones.
- [x] **Prompt snapshots:** a glossary filtered to the chunk; the style prompt included; the placeholder rules present.
- [x] **Runner (FakeEngine `prefix`):** the full fixture book ends with every block done; the exported EPUB contains the prefixed text (reuses E01 checks).
- [x] **Retries:** a scripted `InvalidOutput` twice and then success → done; persistent invalid output → split-in-half fallback → then failed; failed blocks are retried on the next run.
- [x] **Rate limit:** a scripted `RateLimited(retry_after=60)` mid-book → the job is `paused` with `resume_after`; resume finishes **without resending completed blocks** (assert on the engine call log).
- [x] **Auth required:** pauses with `reason=auth_required`.
- [x] **Crash recovery:** simulate a crash by cancelling the task mid-chunk; restart the manager; stale `in_progress` rows → `pending`; finishing translates only the remainder.
- [x] **Edited blocks:** never sent to the engine and never overwritten.
- [x] **Concurrency:** with `concurrency=2`, at most 2 in-flight calls (instrumented fake); one job per project is enforced.
- [x] **EventBus:** event ordering; a slow subscriber drops only progress events; terminal events are always delivered.
- [x] **CLI (CliRunner, fake engine):** `translate` happy path producing an output file; exit code 75 on a rate-limit pause; `--resume`; `projects list/show/delete`; `export`; `doctor` lists the engines.

## Deliverables

- `pipeline/**`
- the CLI commands
- tests
- `jinja2` and `rich` as dependencies

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done)
- [ ] Manual check recorded in *Notes*: translate a short public-domain story with `claude-subscription` (or `anthropic-api`) and open the result in an e-reader.

## Kick-off prompt
> Implement epic E04 described in `docs/epics/E04-pipeline-core-and-cli.md`. Read `docs/architecture.md` §4–6 first. Build config → chunker → prompts → runner → job manager → export → CLI, testing each with FakeEngine (scripted mode for failures, fake clock for timing). The rate-limit, resume and crash-recovery tests are the most important ones in this epic.

## Notes / follow-ups

- **Manual check (pending, for the developer).** The implementing session was not allowed to make real LLM calls, so the real-engine check is not done. To record it, run with a short public-domain book (the fixture works: `uv run python -c "from pathlib import Path; from tests.helpers.books import build_epub; build_epub('public-domain-short', Path('/tmp/fables.epub'))"`):
  `uv run obt --data-dir /tmp/obt-manual translate /tmp/fables.epub --to pt-BR --engine claude-subscription`
  then open `/tmp/obt-manual/projects/three-fables-of-aesop/output/three-fables-of-aesop.pt-BR.epub` in an e-reader and tick the DoD item above.
- **Demonstrated with the fake engine:** `obt --data-dir <tmp> translate "Three Fables.epub" --to pt-BR --engine fake` imports the book (6 documents, 25 blocks), runs 6 chunks and writes `projects/three-fables-of-aesop/output/three-fables-of-aesop.pt-BR.epub` with every block prefixed `[pt-BR] ` (exit 0); running it again reuses the project.
- **Where things live:** `pipeline/{config,chunker,runner,events,jobs}.py`, `pipeline/prompts/{__init__.py,translate.j2}`, `pipeline/stages/{translate,rebuild}.py`, `cli.py`. Tests: `tests/unit/pipeline/` (config, chunker incl. Hypothesis, prompts + snapshots, events), `tests/integration/pipeline/` (runner, jobs, export), `tests/integration/test_cli_pipeline.py`, `tests/unit/test_cli.py`; helper `tests/helpers/engines.py` (`HookEngine`).
- **Follow-ups from earlier epics handled here:**
  - E01/E03: `engines.output.check_placeholders` delegates to `placeholders.validate` (expected placeholders read from the source text; escaped `⟦⟦`/`⟧⟧` are now handled correctly). New `engines.output.check_spans()` re-checks every translation against the block's stored spans before it is saved, mapping `PlaceholderError` to `InvalidOutput(placeholders)`. The expected messages in `tests/unit/engines/test_output.py` changed to E01's wording (same cases, plus escaped brackets and `check_spans`); the engine contract suite is unchanged and green.
  - E03: engines are built with `create_engine(id, concurrency=...)` (`jobs.default_engine_factory`); `FakeEngine` gained an optional `concurrency` (semaphore) so every engine accepts it. `ContentRefused` fails the chunk, no pause. Rendered system prompts stay under 64 KiB (glossary trimmed, `style_prompt` capped at 10 000 characters).
  - E02: `PipelineConfig` extended in place (typed sections, `extra="forbid"`); `skip_selectors` go into `SegmentOptions` at import (`format_options_for`); export uses `ProjectInfo.format_options` and `Repository.book()`; recovery calls `reset_stale_in_progress()` and the new bulk `Repository.interrupt_running_jobs()`.
  - E00: `translate` and `export` call `configure_logging`; `doctor` still creates nothing in the data dir. `FileSettings`/`Settings` gained `default_engine` (from `settings.yaml` only).
- **Deviations / decisions taken in E04:**
  - **"Creates or reuses a project":** migration `0002_source_checksum.sql` adds `project.source_sha256`, filled at import. `ProjectStore.find_by_source(file, target)` matches on contents + target language (renamed copies match); projects imported before 0002 get their checksum computed from the stored source and backfilled.
  - **Output format** must be the source's format (the E01 writers rewrite a copy of the source): `epub`→`epub`, `md`→`md`, `txt`→`txt`. At import, a preset's `epub` is switched to the source's format for TXT/MD books. `bilingual-epub` is accepted by the config model but refused by export until E07.
  - **Split fallback:** after `1 + max_retries` invalid answers, the chunk is split in half once and each half gets **one** attempt (keeps the cost bounded); single-block chunks are not split.
  - **Job outcome:** a job whose chunks all ran is `completed` even with failed blocks (counts in `job.completed`); `failed` is reserved for unexpected errors (stored in `jobs.reason`). `obt translate` exits 0 in that case and prints how many blocks failed plus the `--resume` command.
  - **Exit codes:** 75 on a rate-limit pause (as specified); **77** (`EX_NOPERM`) on an auth pause; 1 on a failed job; 2 on usage errors; 130 on Ctrl-C (prints the resume command).
  - **Events:** droppable "progress" events are `job.progress`, `chunk.completed` and `chunk.failed`; all other events are never dropped (the queue grows past its bound for them). Every event has a bus-wide `seq`.
  - **`jobs.config`** stores a `JobSpec` (`{pipeline, scope}`) instead of the bare pipeline config, so a resumed job keeps its scope. Resume uses the current `pipeline.yaml` (an engine or model fix applies).
  - **Recovery** runs the first time a `JobManager` touches a project. Cancelling a job task outright (shutdown) cleans up nothing, so shutdown and crash share one recovery path.
  - The `fake` engine built by the job manager runs in `prefix` mode with `"[<target>] "`, so CLI demos and the E06 e2e suite produce visibly changed output.
  - `chunk_tokens` minimum is 1 (one-block chunks are legitimate), maximum 200 000.
  - `save_config` keeps the leading comment block of an existing `pipeline.yaml`; other comments are not kept (a clean rewrite from the model).
  - `obt doctor` calls `health()` on every engine (`--engine ID` limits it to one); the claude-subscription probe spends one tiny turn.
  - Dependencies added: `jinja2` (BSD-3, + `markupsafe`) and `rich` (MIT; already present through typer, now explicit).
- **Follow-ups for later epics:**
  - E05: serve `pipeline_json_schema()` for the settings form; one `JobManager` + `EventBus` per server process; call `JobManager.shutdown()` on exit; map `JobAlreadyRunning` → 409 and `JobNotRunning` → 409/404; `ExportError` → 400. Auto-resume can be offered as a server option (`JobManager(auto_resume=True)`).
  - E05/E06: two processes (e.g. `obt serve` and `obt translate --resume`) on the same project would each treat the other's running job as stale. Consider a per-project lock file before the server and CLI are used together.
  - E06: `obt serve --engine fake` should rely on `default_engine_factory` (prefix mode) for visible e2e output.
  - E07: add `bilingual-epub` to `valid_output_formats("epub")` and the rebuild stage; analyze/review prompt templates go next to `translate.j2`.
  - Later: a `--skip-selector` option for `obt translate` (today `skip_selectors` only come from the preset at import); an `obt translate --wait` that sleeps until `resume_after` instead of exiting 75; re-wrapping/escaping review for Markdown output (brackets are backslash-escaped by the E01 writer).
