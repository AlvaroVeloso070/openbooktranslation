# E05: Web API (FastAPI + SSE)

**Status:** Done · **Depends on:** E04 · **MVP:** yes

## Goal

Expose everything the UI needs through a local HTTP API: projects, pipeline config, glossary, jobs with live SSE events, block review and editing, exports, and engine health. Add `obt serve`, which starts the server on localhost and opens the browser.

## Context

- [architecture.md §7](../architecture.md#7-http-api): endpoint table, local security
- [architecture.md §4](../architecture.md#4-pipeline): events
- [testing.md](../testing.md): httpx `AsyncClient` with ASGI transport

## Scope

**In:**
- `server/app.py` (factory, middleware, error handlers, static mount with SPA fallback)
- `server/routers/*`
- dependency injection for settings, the JobManager and the engine registry
- `obt serve`
- an OpenAPI schema export for the frontend client

**Out:**
- The UI itself (E06)
- Analyze and review endpoints (E07)

## Stories

### E05-1 App factory and local security
As a user, I want the local server to be safe from malicious websites, so that a browser tab can't drive my translations or read my books.

**Acceptance criteria**
- `create_app(settings, *, engine_registry=None, job_manager=None)` builds the app; tests inject fakes.
- Binds to `127.0.0.1` by default. Binding to another host requires `--host` plus an explicit `--i-understand-remote-access` flag, which logs a warning.
- **Middleware:**
  - rejects requests whose `Host` is not `127.0.0.1:<port>` or `localhost:<port>` (DNS-rebinding defence)
  - rejects state-changing methods whose `Origin` or `Referer` is not the app's own origin
  - security headers: CSP, `X-Content-Type-Options`
- Uniform error format: `{"error": {"code", "message"}}`. Domain exceptions map to 4xx codes.

### E05-2 Projects, documents and blocks
As the UI, I want to list, import, inspect and delete projects, so that the Library and Review screens work.

**Acceptance criteria**
- Implements the projects, documents, blocks and source endpoints from §7.
- **Upload:**
  - multipart, with a size limit (configurable, default 200 MB)
  - an extension and magic-byte check
  - import runs off the event loop
- Blocks are paginated. Each block includes `source`, `spans` (so the UI can render placeholder chips), `translation`, `status` and `error`.

### E05-3 Pipeline config and glossary
As the UI, I want to read and update configuration with validation, so that users can't save a broken pipeline.

**Acceptance criteria**
- `GET/PUT /pipeline` validates against `PipelineConfig` and returns field-level errors with a 422.
- `GET /presets`; `GET /api/schema/pipeline` returns the JSON schema.
- `GET/PUT /glossary` with validation.

### E05-4 Jobs and SSE
As the UI, I want to control jobs and receive live progress, so that the Run screen updates in real time.

**Acceptance criteria**
- Start, list, pause, resume and cancel endpoints. `409` when a job is already running.
- `GET /api/jobs/{id}/events` is `text/event-stream`:
  - the first message is a state snapshot, so late subscribers catch up
  - then live events
  - a heartbeat comment every 15 s
  - the stream closes after a terminal event
  - `Last-Event-ID` is honoured from a bounded in-memory ring buffer

### E05-5 Block edit, retranslate, export
As a reviewer, I want to fix or retranslate individual blocks and export the result, so that I can polish the book.

**Acceptance criteria**
- `PATCH /blocks/{id}`:
  - validates placeholders against the block's spans (422 with problems)
  - sets status `edited`
- `POST /blocks/{id}/retranslate`:
  - runs a single-chunk job synchronously (with a timeout) and returns the new translation
  - `409` if a job is running
  - clears `edited` only when the request says `force: true`
- `POST /exports` builds the file; `GET /exports/{name}` serves it with the right content type. Names are sanitized.

### E05-6 Engines and `obt serve`
As a user, I want to see whether my engines are ready and start the app with one command.

**Acceptance criteria**
- `GET /api/engines` returns metadata. `GET /api/engines/{id}/health` returns the health status with its setup hint; results are cached for 30 s.
- `obt serve [--port] [--no-browser] [--engine-override fake]`:
  - starts uvicorn
  - opens the browser at the actual port
  - serves the built static UI when it exists, otherwise a JSON message telling you to build the UI
- **Test-only:** with `--engine-override fake`, the env var `OBT_FAKE_ENGINE_SCRIPT` (a JSON file path) configures the FakeEngine mode and script, e.g. a rate limit after N chunks. The E06 Playwright suite uses it. The override is refused unless the engine is `fake`.

## Required tests
- [x] **Security:**
  - wrong `Host` → 400/403
  - cross-origin `POST` → 403
  - same-origin `POST` → OK
  - default bind host is `127.0.0.1`
  - remote bind without the flag → error
- [x] **Projects:** upload EPUB → 201 with a slug; oversized upload → 413; non-book upload → 415; list includes progress; delete → 204, then 404.
- [x] **Blocks:** pagination; status filter; response shape includes spans.
- [x] **Pipeline and glossary:** valid PUT persists to YAML; invalid PUT → 422 with field paths; presets and schema endpoints.
- [x] **Jobs (FakeEngine):** start → SSE stream yields the snapshot, then progress, then `job.completed`; a second start → 409; pause and resume via the API; a scripted rate limit produces a `job.paused` event with `resume_after`.
- [x] **SSE details:** heartbeat with a fake clock; `Last-Event-ID` replay; the stream closes after a terminal event.
- [x] **Edit:** a valid edit → `edited`; broken placeholders → 422; an edited block is untouched by a subsequent job.
- [x] **Retranslate:** returns a new translation; 409 while a job runs; `force` semantics.
- [x] **Exports:** build and download; path traversal in `name` → 404.
- [x] **Engines:** list; health cached (call count); a not-installed hint is surfaced.
- [x] **`obt serve`:** the CLI starts the server with `--no-browser` on an ephemeral port in a subprocess and `/api/health` returns 200. Mark it `slow`; it uses a loopback socket, so allow it explicitly in the network guard.
- [x] **OpenAPI:** the schema generates and is exported to `web/src/lib/api/openapi.json` (test asserts the file is up to date).

## Deliverables

- `server/**` and the `obt serve` command
- tests
- `fastapi`, `uvicorn[standard]`, `sse-starlette` (or a hand-rolled SSE response) and `python-multipart` as dependencies

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done)
- [x] Architecture §7 matches the implemented routes (update the table).

## Kick-off prompt
> Implement epic E05 described in `docs/epics/E05-web-api.md`. Read `docs/architecture.md` §4 and §7 first. Start with the app factory and security middleware tests, then routers one by one, all tested with httpx AsyncClient and FakeEngine. Make the SSE behaviour deterministic in tests with a fake clock.

## Notes / follow-ups

- **Demonstrated** (real loopback, `uv run obt --data-dir <tmp> serve --no-browser --engine-override fake`): `/api/health` → `{"status":"ok","version":"0.1.0","engine_override":"fake"}`; `/api/projects` → `[]`; uploading the `public-domain-short` EPUB → 201 `three-fables-of-aesop`; a POST with `Origin: https://evil.example` → 403 `forbidden_origin`; a foreign `Host` → 400 `invalid_host`; starting a job and reading its SSE stream ends with `job.completed`; `/` serves the built UI; one Ctrl-C stops the server cleanly, also with an SSE stream open.
- **Where things live:** `server/{app,security,errors,schemas,state,sse,health,fake_script,serve,openapi}.py`, `server/routers/{system,projects,blocks,config,jobs,exports}.py`, `storage/lock.py`, `cli.py` (`serve`). Tests: `tests/api/` (security, app, projects, config, jobs + SSE, blocks/edit/retranslate, exports, serve, fake script), `tests/unit/storage/test_lock.py`, `tests/integration/pipeline/test_jobs_lock_retranslate.py`, plus state-machine, settings, registry and event-bus additions.
- **Dependencies added:** `fastapi` (MIT), `uvicorn[standard]` (BSD-3), `python-multipart` (Apache-2.0); dev: `httpx` (BSD-3). SSE is hand-rolled on `StreamingResponse` (no `sse-starlette`).
- **Follow-ups from earlier epics handled here:**
  - E00: `serve` takes `Settings.host`/`port` (`127.0.0.1`, `0` = free port) and calls `configure_logging`.
  - E02: `InvalidSlugError` → 400, `ProjectNotFoundError` → 404; `PATCH` validates placeholders against the block's spans before `edit_translation()` (422 `invalid_placeholders` with `problems`). New user-driven transition `requeue` (`done`/`failed`/`edited` → `pending`; `pending` unchanged; `in_progress` illegal) in the repository, the architecture §3 table and the state-machine tests (table + stateful).
  - E03: engine health is only checked on demand (`GET /api/engines/{id}/health`, cached 30 s, one probe at a time per engine, 120 s timeout); `GET /api/engines` never calls `health()`.
  - E04: `GET /api/schema/pipeline` serves `pipeline_json_schema()`; one `JobManager` + `EventBus` per server, `shutdown()` in the app lifespan; `JobAlreadyRunning`/`JobNotRunning` → 409, `ExportError` → 400; auto-resume is the server flag `obt serve --auto-resume`.
  - E04/E06 (two processes on one project): **per-project lock file** `<project>/.lock` (`fcntl.flock`, `msvcrt` on Windows) held by the `JobManager` while a job runs and during recovery, retranslation and cancelling a paused job. The other process gets `ProjectLockedError` (API 409 `project_locked`, CLI exit 1) instead of marking the live job `interrupted`; read-only API access skips recovery while the lock is held. Deleting a project needs the lock too.
- **Deviations / decisions taken in E05:**
  - **Job routes are nested under the project** (`/api/projects/{slug}/jobs/{id}/pause|resume|cancel|events`), not `/api/jobs/{id}/...`: job ids are per project database. Extra routes: `GET /api/projects/{slug}/jobs/{id}`, `GET /api/projects/{slug}/blocks/{block_id}`, `GET /api/projects/{slug}/exports`. Architecture §7 is updated.
  - **Retranslate** handles one block per request (`{"force": bool}` → `{block, job}`). It runs as a one-block job (`JobManager.retranslate`, a job row with `config.blocks`) with a 300 s timeout, under the project lock. Errors: 409 `job_running`/`project_locked`/`block_edited` (edited block without `force`), 502 `translation_failed` (the engine failed the block), 429 `rate_limited` + `Retry-After`, 503 `auth_required` + hint, 504 `timeout`. It never pauses; on those errors the block goes back to `pending`. `requeue` keeps the previous text until the new one lands.
  - **SSE:** first message `event: snapshot` (job, progress counts, `running`) with `retry: 3000`; event ids are `<run_id>-<seq>` with a random run id per server start, so ids from an older run replay nothing (the snapshot alone catches up). Ring buffer of 2048 events. `Last-Event-ID` also as `?last_event_id=` (EventSource cannot set headers on the first request). Streams of paused jobs stay open; all streams end when the server shuts down.
  - **Security:** the Host check also accepts `[::1]`, and the bind address when it is not loopback (a wildcard bind accepts any host). The Origin check falls back to `Referer`; requests with neither pass (curl, scripts); no CORS at all. Body limit is `max_upload_mb` (new `settings.yaml` key, default 200) + 1 MiB form overhead, checked by `Content-Length` and while streaming. CSP allows the built `index.html`'s inline scripts by SHA-256 hash (no `'unsafe-inline'` for scripts; styles allow `'unsafe-inline'`; images, fonts and frames also allow `blob:`/`data:` for the reader).
  - **Uploads** are staged in `<data_dir>/tmp/` and imported in a worker thread; extension (`.epub`/`.txt`/`.md`) and magic bytes are checked (415). Errors from the book itself → 422 `invalid_book`.
  - **Unknown errors** → 500 `internal_error` with no details in the body (they are in the log).
  - **`--engine-override fake`** swaps the engine factory, not the config: job rows, usage and events still name the project's configured engine; `/api/health` reports `engine_override`. Only `fake` is accepted. The fake engine's call counter is process-wide, so `failures[].call` counts across jobs (resume continues the count).
  - `obt serve` pre-binds the socket (so the printed URL has the real port), handles one Ctrl-C cleanly (exit 0, "Stopped."), waits at most 3 s for connections, and exits 1 if the address is in use. A job interrupted by shutdown is recovered as `interrupted` on next access (unchanged E04 behaviour).
  - The obsolete E00 tests asserting `serve` was a stub were removed (replaced by the real `serve` tests in `tests/api/test_serve.py` and `tests/unit/test_cli.py`).
  - **OpenAPI:** `/api/openapi.json` (Swagger/ReDoc pages disabled); operation ids are the route function names; `JobSnapshot`/`JobEvent` are added as components for the SSE route. Regenerate `web/src/lib/api/openapi.json` with `uv run python -m openbooktranslation.server.openapi`.
- **Follow-ups for later epics:**
  - E06: start Playwright's `webServer` with `obt --data-dir <tmp> serve --no-browser --port <n> --engine-override fake` and `OBT_FAKE_ENGINE_SCRIPT`; generate the TS client/types from `web/src/lib/api/openapi.json`; reconnect SSE with `?last_event_id=`; auto-resume is a server flag today, not a per-job toggle (add an API if the Run screen needs one); check that the CSP suits foliate-js (`blob:` is already allowed for frames, images and fonts; tweak `content_security_policy()` if it needs more); the 202 bodies of pause/cancel are the job before the change, so wait for `job.paused`/`job.cancelled` on the stream.
  - E06: the UI needs `POST .../retranslate` per block; a "small range" retranslate (several blocks in one call) exists in `JobManager.retranslate` but not in the API yet.
  - E07: analyze/review endpoints; `bilingual-epub` exports.
  - E10: packaging must include `server/static/` (built UI) in the wheel.
