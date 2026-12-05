# E12 — API for the v2 web UI (models, settings, API key, covers, review)

**Status:** Done · **Depends on:** E05, E07, E09, E11 · **MVP:** no

## Goal

The backend serves everything the v2 web UI (E13) needs, which the MVP API does not offer:

- the model list of each engine;
- the app's settings, readable and writable from the UI;
- an Anthropic API key saved in the OS keychain;
- covers and chapter counts in the library listing;
- the size of each chapter for the time-left estimate;
- findings that can be dismissed, with messages written for readers;
- a note for the engine when retranslating one paragraph.

## Context

- [ADR 0010](../adr/0010-api-key-in-os-keychain.md): the API key in the OS keychain. Read it in full before story E12-3.
- [ADR 0002](../adr/0002-llm-engines-via-user-owned-cli-no-credentials.md): what stays forbidden. Subscription credentials are never touched.
- [ADR 0009](../adr/0009-frontend-react-shadcn.md): the UI this API serves.
- The prototype `prototype/web-v2`, which mocks these contracts. Its README's table "How the mock maps to the backend" lists the gaps.
- [Architecture §5 (engines), §7 (HTTP API)](../architecture.md).

## Scope

**In:** the stories below, their CLI counterparts where noted, the regenerated OpenAPI schema (`web/src/lib/api/openapi.json`) and the docs.

**Out:**
- Any web UI work (E13).
- Keys for engines other than `anthropic-api` (see ADR 0010, *Revisit when*).
- Live model listing from the Anthropic API (a follow-up; static lists for now).

## Stories

### E12-1 Models per engine
As a user, I want to pick a model from a list, so that I do not have to know model ids.

**Acceptance criteria**
- `GET /api/engines/{id}/models` returns `[{id, display_name, default}]`, with exactly one `default: true` when the engine has a default model.
  - `claude-subscription` and `anthropic-api`: a static list from one module (claude-fable-5-2, claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5; default = the engine's default model).
  - `codex-cli` and `gemini-cli`: static lists, including the CLI's own default (`auto` for Gemini where applicable).
  - `ollama`: the installed models from the server's `/api/tags`. If the server is down, 200 with an empty list plus `unavailable_reason`.
  - `fake`: one model.
- Unknown engine → 404 `engine_not_found` (the existing error shape).
- The model field stays free text in `pipeline.yaml`; the list is a suggestion and is never enforced.

### E12-2 App settings over the API
As a user, I want to change the app's defaults from the settings window.

**Acceptance criteria**
- `GET /api/settings` returns the resolved settings:
  - **editable:** `default_engine`, `default_model`, `default_target_language`, `default_preset`, `max_upload_mb`, `log_level`, `pipeline_defaults`;
  - **read-only, with where each value came from (`flag`, `env`, `file`, `default`):** `data_dir`, `host`, `port`.
- `pipeline_defaults` is a partial pipeline config (for example `quality.*`, `output.ereader.*`, `stages.translate.concurrency`, effort). It is validated against the pipeline schema and applied over the preset when a project is created (`obt translate` and `POST /api/projects`). Existing projects are not changed.
- `PUT /api/settings` validates, then writes `settings.yaml` atomically (temp file + rename), keeping only known keys. It returns the new resolved settings.
  - Invalid values → 422 with field paths.
  - A change that needs a restart (none of the editable ones today) is flagged `restart_required`.
- New `FileSettings` fields are documented in `settings.py` and the architecture document.
- `settings.yaml` never holds a credential: a test asserts that no field name or value matching `key|token|secret|password` can be written.

### E12-3 Anthropic API key in the OS keychain (ADR 0010)
As a user of the web UI, I want to paste my API key once and have it kept safely.

**Acceptance criteria**
- New module `engines/credentials.py`.
  - It wraps `keyring` with service `openbooktranslation` and username `anthropic-api`.
  - It accepts only these backends: macOS, Windows, SecretService, kwallet, libsecret. A chainer counts only through one of them. Anything else means "no keychain".
  - Functions: `keychain_status()`, `save_api_key(engine_id, key)`, `load_api_key(engine_id)` (only for the engine), `delete_api_key(engine_id)`, `credential_status(engine_id)`.
- `AnthropicApiEngine` resolves credentials as ADR 0010 says:
  1. `ANTHROPIC_API_KEY` set → no-argument client (only presence is checked);
  2. else a keychain key → `AsyncAnthropic(api_key=...)`;
  3. else the no-argument client.
  - The registry or health cache drops the cached client and health result when the key changes.
- **API:**
  - `GET /api/engines/anthropic-api/credential` → `{source: environment|keychain|sdk|none, stored: bool, last4: str|null, keychain_available: bool, backend: str|null}`. `last4` is set only for a keychain key. `sdk` means no key in the environment or the keychain, so the SDK resolves its own credentials (a profile may exist; we do not look).
  - `PUT /api/engines/anthropic-api/key` with `{key}` → 204.
    - The key is 20–400 printable non-space ASCII characters; otherwise 422, and the response never echoes the value.
    - With no keychain → 409 `keychain_unavailable` with a hint.
  - `DELETE` on the same path → 204, idempotent.
  - Other engines → 404 `credential_not_supported`.
- **CLI:** `obt engines key set|remove|status anthropic-api`. `set` uses a hidden prompt (`getpass`) or `--stdin`, never an argument. Exit codes follow the rest of the CLI.
- `obt doctor` shows the credential source for `anthropic-api` (never the key).
- `keyring` is added with `uv add`. `tests/test_licenses.py` passes with its dependencies (adjust the allowlist only for permissive licences).

### E12-4 Covers and chapters in the library
As a user, I want my library to show each book's cover and size.

**Acceptance criteria**
- `ProjectSummaryOut` gains `cover_url: str | null` and `chapters: int` (linear spine documents with blocks).
- `GET /api/projects/{slug}/cover` serves the chosen cover (E11) when there is one. Otherwise it serves the book's own cover, found with E11's cover detection (`formats/epub/cover.py`) on the source EPUB (or the EPUB made at import from PDF/DOCX).
  - The extracted image is cached in the project folder and invalidated when the source changes; 404 when the book has none.
  - The response carries `ETag` and `Cache-Control: no-cache`.
- `cover_url` includes a version query (`?v=<hash>`), so a replaced cover is reloaded.
- TXT/MD projects have `cover_url: null` unless the user chose a cover.

### E12-5 Chapter sizes for the time-left estimate
As a user, I want an estimate of the time left that accounts for long and short chapters.

**Acceptance criteria**
- `DocumentOut` gains `tokens` (estimated source tokens of its blocks, with the chunker's estimator) and `tokens_done` (the same, over blocks that are `done` or `edited`).
- `StatusCounts` or the project details expose the book's total `tokens` and `tokens_done`.
- The `chunk.completed` event carries `tokens` (estimated source tokens of the chunk) when it is not already derivable. Check the existing event first and add only what is missing.

### E12-6 Findings: reader-friendly messages, structured data, dismissal
As a reviewer, I want to understand a finding at a glance and mark it as fine when it is not a problem.

**Acceptance criteria**
- Each check writes a message for readers, for example "“fox” should be translated as “raposa”." or "The translation is much shorter than the original (38%)." It is no longer log style.
- `FindingOut` gains `data: dict[str, JsonValue]` with the facts:
  - glossary: `term`, `rendering`;
  - length ratio: `ratio`, `min`, `max`;
  - placeholders: `missing`, `extra`;
  - untranslated: `detected_language`;
  - artifacts: `match`.
- A finding can be dismissed with `PUT /api/projects/{slug}/blocks/{block_id}/dismissals/{check}`, and the dismissal undone with `DELETE` on the same path.
  - A dismissal is stored in a new table with `block_id`, `check`, the hash of the translation it applies to and `created_at`. It needs a schema migration through the existing migration mechanism.
  - It holds while the translation is unchanged: re-running QA keeps it. Editing or retranslating the block makes it lapse, and the finding shows again if it still applies.
  - `FindingOut` gains `dismissed: bool`.
  - Finding summaries and the `findings` filter of the blocks list leave dismissed findings out by default; `?include_dismissed=true` brings them back.
  - The QA result counts (`QAOut`) leave out dismissed findings.

### E12-7 A note for the engine when retranslating
As a reviewer, I want to tell the engine what was wrong when I retranslate one paragraph.

**Acceptance criteria**
- `RetranslateIn` gains `note: str | None` (at most 2000 characters) and `model: str | None` (the project's engine, a different model).
- The note goes into the user message for that block only. It is marked as reviewer guidance, after the glossary and context, and is never stored in the project config.
- `obt` has no CLI for single-block retranslation today; none is added.

## Required tests

- [x] Models: static lists per engine with exactly one default; Ollama through a mocked transport (installed models, and the server down → empty list plus reason); unknown engine → 404.
- [x] Settings:
  - GET reports values and their sources;
  - PUT writes `settings.yaml` atomically and round-trips;
  - invalid input → 422;
  - unknown keys are dropped;
  - `pipeline_defaults` is validated and applied to new projects (CLI and API) and leaves existing ones alone;
  - no credential-like field can be written.
- [x] Credentials, with an in-memory keyring backend installed by an **autouse fixture for the whole test run** (no test may reach the real keychain):
  - save, load, delete and status;
  - an insecure backend (plaintext or fail) is refused;
  - a chainer is accepted only with a secure backend;
  - last4;
  - the environment variable takes precedence and is never read for its value.
- [x] Engine: the client is built with no arguments when the env var is set, with `api_key=` from the keychain otherwise, and with no arguments with neither. Saving or deleting a key drops the cached client and the health result.
- [x] API key routes:
  - 204 on PUT and DELETE;
  - 409 without a keychain;
  - 422 without echoing the value;
  - 404 for other engines;
  - cross-origin PUT → 403.
- [x] **No leak:** after saving a key through the API and the CLI, and after a failed request, the key does not appear in `caplog` records (all levels), any response body, `settings.yaml`, the project database or the log files.
- [x] CLI: `obt engines key set` (prompt and `--stdin`), `remove`, `status`, and `obt doctor`'s credential line.
- [x] Covers:
  - the summary has `cover_url` and `chapters`;
  - the embedded cover is served when none was chosen, and is cached and invalidated;
  - a chosen cover wins;
  - 404 when there is no cover;
  - ETag;
  - TXT gives null.
- [x] Tokens: `DocumentOut.tokens` and `tokens_done` match the chunker's estimate; the event carries tokens.
- [x] Findings: the new message wording and `data` for every check.
- [x] Dismissals:
  - PUT and DELETE;
  - a dismissal survives a QA re-run, and lapses on edit and on retranslate;
  - summaries, filters and `QAOut` leave dismissed findings out;
  - `include_dismissed` brings them back;
  - the migration works from an E11-era database.
- [x] Retranslate: the note is in the prompt for that block only and is not persisted; the model override is used; the note's length is limited.
- [x] The exported OpenAPI schema is regenerated, and the stale-schema test passes.
- [x] `tests/test_licenses.py` is green with `keyring` and its dependencies.

## Deliverables

- `engines/credentials.py` and changes to `engines/anthropic_api.py` and `engines/registry.py`
- `engines/models.py` (static model lists)
- `settings.py` (new fields, writer)
- `server/routers/settings.py` and `credentials` routes; changes to `system.py`, `projects.py`, `exports.py`, `quality.py` and `blocks.py`
- `server/schemas.py`
- `qa/*` (messages and data)
- the storage migration for dismissals
- `cli.py` (`engines key`, `doctor`)
- `web/src/lib/api/openapi.json`
- [architecture.md](../architecture.md) (§5, §7) and [testing.md](../testing.md) (the keyring fixture)

## Definition of Done

- [x] Global DoD ([docs/epics/README.md](README.md#definition-of-done)). The "no credentials" item now reads: nothing but ADR 0010's keychain path handles a key, and subscription credentials are never touched.
- [x] `keyring` and its dependencies accepted by the licence test.
- [ ] The existing SvelteKit UI still builds against the regenerated schema (`pnpm -C web check`), unless E13 has already replaced it. *Not checked:* E12 was implemented backend-only, and E13 (in progress) replaces the SvelteKit UI. `web/src/lib/api/schema.d.ts` was not regenerated, and the old ExportScreen reads `cover_url` from `ProjectOut`, which moved to the summary (see the notes below).

## Kick-off prompt

> Implement epic E12 following docs/epics/E12-api-for-ui-v2.md, ADR 0010 and ADR 0002. Backend only; do not touch the web UI except regenerating `web/src/lib/api/openapi.json`.

## Notes / follow-ups

Decisions taken during implementation (the simplest reading where the stories left room):

- **Models:** `GET /api/engines/{id}/models` answers an object, `{engine, models, unavailable_reason}`, not a bare list, so Ollama can say why the list is empty.
- **Settings:**
  - `PUT /api/settings` is a partial merge: absent keys keep their value; unknown keys are dropped.
  - `overridden` lists the editable settings that a CLI flag or an `OBT_*` variable currently overrides; `port` reports the configured value.
  - `pipeline_defaults` may not hold the languages or the engine id or model (those are chosen per project).
  - Credential-like fields are refused by name and by value patterns.
  - `restart_required` is always false today.
- **Credentials:**
  - For `anthropic-api` the source is `environment`, `keychain` or `sdk` (the SDK's own resolution); `none` is never produced.
  - A key changed from another process (the CLI) is not seen by a client already cached in the server; engines are built per job, so the next job sees it.
  - `obt engines key set|remove|status` take an optional `ENGINE` argument that defaults to `anthropic-api`.
  - `obt doctor` shows the source only, never `last4`.
- **Covers:**
  - The summary gains `cover` (`custom` or `found`) as well as `cover_url`. `cover_url` moved from `ProjectOut` to `ProjectSummaryOut` (which `ProjectOut` extends), and now also points at the book's own cover, not only a chosen one: the SvelteKit ExportScreen, which read it as "a chosen cover", is out of date (E13 replaces it).
  - Only EPUB sources are inspected. DOCX covers are not found (follow-up). An SVG cover is never shown (it is not a raster image). A failed inspection is logged and not cached.
  - `chapters` counts the documents with blocks that are in the linear spine (EPUB), or all documents with blocks for other formats.
- **Tokens:** the totals `tokens` and `tokens_done` are on `ProjectOut` and `DocumentOut`, not on the library summary. `chunk.completed.tokens` is the estimate of the whole chunk.
- **Dismissals:**
  - Dismissing needs an existing finding and a translated text (else 404 `finding_not_found`); `DELETE` is idempotent.
  - Dismissals are deleted when the translation changes (save, edit, revise); the stored text hash is a second guard.
  - Dismissed findings are also left out of the LLM review and of the `obt qa` listing.
  - Findings stored before E12 keep their old message and have empty `data` until QA runs again.
- **Retranslate:** the model override is recorded in the job's config snapshot, so the job list shows the model used.

Follow-ups:

- DOCX covers (the first image of a DOCX, or its thumbnail) in the library.
- Regenerate `web/src/lib/api/schema.d.ts` with the new UI (E13).
- Live model listing for `anthropic-api` (`client.models.list()`) when credentials are present, cached, falling back to the static list.
- Keys for other API-key engines (a Gemini API key for `gemini-cli`) need a new ADR (ADR 0010, *Revisit when*).
- A per-block engine override for retranslation (not only the model).
