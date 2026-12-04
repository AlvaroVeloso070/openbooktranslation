# E05: Web API (FastAPI + SSE)

**Status:** Not started · **Depends on:** E04 · **MVP:** yes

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
- [ ] **Security:**
  - wrong `Host` → 400/403
  - cross-origin `POST` → 403
  - same-origin `POST` → OK
  - default bind host is `127.0.0.1`
  - remote bind without the flag → error
- [ ] **Projects:** upload EPUB → 201 with a slug; oversized upload → 413; non-book upload → 415; list includes progress; delete → 204, then 404.
- [ ] **Blocks:** pagination; status filter; response shape includes spans.
- [ ] **Pipeline and glossary:** valid PUT persists to YAML; invalid PUT → 422 with field paths; presets and schema endpoints.
- [ ] **Jobs (FakeEngine):** start → SSE stream yields the snapshot, then progress, then `job.completed`; a second start → 409; pause and resume via the API; a scripted rate limit produces a `job.paused` event with `resume_after`.
- [ ] **SSE details:** heartbeat with a fake clock; `Last-Event-ID` replay; the stream closes after a terminal event.
- [ ] **Edit:** a valid edit → `edited`; broken placeholders → 422; an edited block is untouched by a subsequent job.
- [ ] **Retranslate:** returns a new translation; 409 while a job runs; `force` semantics.
- [ ] **Exports:** build and download; path traversal in `name` → 404.
- [ ] **Engines:** list; health cached (call count); a not-installed hint is surfaced.
- [ ] **`obt serve`:** the CLI starts the server with `--no-browser` on an ephemeral port in a subprocess and `/api/health` returns 200. Mark it `slow`; it uses a loopback socket, so allow it explicitly in the network guard.
- [ ] **OpenAPI:** the schema generates and is exported to `web/src/lib/api/openapi.json` (test asserts the file is up to date).

## Deliverables

- `server/**` and the `obt serve` command
- tests
- `fastapi`, `uvicorn[standard]`, `sse-starlette` (or a hand-rolled SSE response) and `python-multipart` as dependencies

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] Architecture §7 matches the implemented routes (update the table).

## Kick-off prompt
> Implement epic E05 described in `docs/epics/E05-web-api.md`. Read `docs/architecture.md` §4 and §7 first. Start with the app factory and security middleware tests, then routers one by one, all tested with httpx AsyncClient and FakeEngine. Make the SSE behaviour deterministic in tests with a fake clock.

## Notes / follow-ups
-
