# E04: Pipeline core, jobs and CLI

**Status:** Not started · **Depends on:** E02, E03 · **MVP:** yes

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
- [ ] **Config:** presets load; unknown key error; round-trip save and load; the JSON schema is exported.
- [ ] **Chunker (unit):** budget respected; document boundaries; oversized block alone; determinism.
- [ ] **Chunker (Hypothesis):** for random block sizes, every block appears in exactly one chunk, in order, and no chunk except a single oversized block exceeds the budget.
- [ ] **Context:** previous pairs come from the same document only, including edited blocks and excluding failed ones.
- [ ] **Prompt snapshots:** a glossary filtered to the chunk; the style prompt included; the placeholder rules present.
- [ ] **Runner (FakeEngine `prefix`):** the full fixture book ends with every block done; the exported EPUB contains the prefixed text (reuses E01 checks).
- [ ] **Retries:** a scripted `InvalidOutput` twice and then success → done; persistent invalid output → split-in-half fallback → then failed; failed blocks are retried on the next run.
- [ ] **Rate limit:** a scripted `RateLimited(retry_after=60)` mid-book → the job is `paused` with `resume_after`; resume finishes **without resending completed blocks** (assert on the engine call log).
- [ ] **Auth required:** pauses with `reason=auth_required`.
- [ ] **Crash recovery:** simulate a crash by cancelling the task mid-chunk; restart the manager; stale `in_progress` rows → `pending`; finishing translates only the remainder.
- [ ] **Edited blocks:** never sent to the engine and never overwritten.
- [ ] **Concurrency:** with `concurrency=2`, at most 2 in-flight calls (instrumented fake); one job per project is enforced.
- [ ] **EventBus:** event ordering; a slow subscriber drops only progress events; terminal events are always delivered.
- [ ] **CLI (CliRunner, fake engine):** `translate` happy path producing an output file; exit code 75 on a rate-limit pause; `--resume`; `projects list/show/delete`; `export`; `doctor` lists the engines.

## Deliverables

- `pipeline/**`
- the CLI commands
- tests
- `jinja2` and `rich` as dependencies

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] Manual check recorded in *Notes*: translate a short public-domain story with `claude-subscription` (or `anthropic-api`) and open the result in an e-reader.

## Kick-off prompt
> Implement epic E04 described in `docs/epics/E04-pipeline-core-and-cli.md`. Read `docs/architecture.md` §4–6 first. Build config → chunker → prompts → runner → job manager → export → CLI, testing each with FakeEngine (scripted mode for failures, fake clock for timing). The rate-limit, resume and crash-recovery tests are the most important ones in this epic.

## Notes / follow-ups
-
