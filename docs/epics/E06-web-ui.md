# E06: Web UI (SvelteKit + foliate-js)

**Status:** Done · **Depends on:** E05 · **MVP:** yes

## Goal

A friendly local web interface where the user can:
- pick or import a book
- preview it
- configure the pipeline
- run and monitor the translation
- review and edit side by side
- export the result

It must work without any LLM account, by using the `fake` engine.

## Context

- [architecture.md §8](../architecture.md#8-web-ui): screens
- [architecture.md §7](../architecture.md#7-http-api): API; [E05](E05-web-api.md) OpenAPI export
- [ADR 0004](../adr/0004-frontend-sveltekit-static-foliate-js.md)
- [testing.md](../testing.md): Vitest and Playwright

## Scope

**In:**
- the SvelteKit app in `web/`
- a typed API client generated from the OpenAPI file (e.g. `openapi-typescript` + a thin fetch wrapper)
- an SSE client store
- the screens: Library, Configure, Run, Review, Preview, Export
- foliate-js integration
- accessibility basics
- light and dark theme

**Out:**
- UI for analyze, QA findings and bilingual output (E07)
- i18n of the UI (future)

## Stories

### E06-1 App shell, API client, design basics
As a user, I want a clean, consistent interface, so that the tool feels approachable.

**Acceptance criteria**
- Layout with a sidebar (Library + the current project's sections) and a top bar showing engine status.
- An API client typed from `openapi.json`, with errors surfaced as toast notifications using the server's `message`.
- A small component kit (button, input, select, table, badge, progress bar, modal, toast) with CSS variables for themes. Follows `prefers-color-scheme`.
- Keyboard-navigable, with visible focus and labelled inputs.

### E06-2 Library
As a user, I want to see my books and import a new one by drag-and-drop.

**Acceptance criteria**
- Project cards: title, author, languages, progress, and the latest job status.
- A drop zone and file picker, with upload progress. On success, navigates to Configure.
- Delete asks for confirmation.

### E06-3 Configure
As a user, I want to set languages, engine and pipeline options in a form, so that I never have to edit YAML.

**Acceptance criteria**
- **Form fields:**
  - source language (auto, or a list) and target language (searchable list of BCP-47 codes with names)
  - engine picker with **live health** and a setup hint (e.g. "Claude CLI not logged in: run `claude`, then `/login` in a terminal"). The UI never asks for credentials.
  - model, effort, preset (apply or reset), chunk size, context blocks, style prompt, output format
- A glossary table editor: add, remove, inline edit; CSV import and export.
- Server validation errors appear next to their fields. Unsaved-changes guard.

### E06-4 Run
As a user, I want to start, watch, pause and resume the translation.

**Acceptance criteria**
- Start, Pause, Resume and Cancel buttons, enabled according to the job state.
- An overall progress bar and per-chapter bars, driven by the SSE store, with reconnects using `Last-Event-ID`.
- **Banners:**
  - `rate_limited`, with a countdown to `resume_after` and an auto-resume toggle
  - `auth_required`, with the login hint
- A token usage summary.
- A list of failed chunks with Retry.

### E06-5 Review (side-by-side editor)
As a reviewer, I want to read and fix the translation next to the original.

**Acceptance criteria**
- Chapter list with status counts. A virtualized table shows source and translation per block, with status badges and filters (all, failed, edited, pending).
- The editor renders placeholders as **non-editable chips** (with a tooltip showing the tag, e.g. `<em>`), so users can't break the markup. Chips can be moved with drag or cut and paste. It validates before saving, and shows server-side 422 problems.
- A per-block Retranslate button shows a spinner and then the result, with Undo back to the previous text.
- Keyboard shortcuts: next or previous block, save, retranslate.

### E06-6 Preview and Export
As a user, I want to read the book in the browser and download the translation.

**Acceptance criteria**
- Preview uses foliate-js, with a toggle between Original and Latest export (building an export when none exists). Chapter navigation and font size controls.
- Export: pick a format, build, download link, and the export report (untranslated, failed and edited counts).

## Required tests
- [x] **Vitest:** API client error mapping; SSE store (snapshot, events, reconnect with `Last-Event-ID`, terminal close) with a mocked `EventSource`.
- [x] **Vitest:** placeholder chip editor. Text with chips serializes back to an exact placeholder string; chips can't be partially deleted; validation flags a missing chip; reordering keeps nesting valid or is rejected.
- [x] **Vitest:** Configure form. Validation errors are mapped to fields; preset apply and reset; the glossary CSV import parses and export round-trips.
- [x] **Vitest:** Run screen state machine. Button enablement per job state; the rate-limit countdown works with fake timers.
- [x] **Vitest:** Library drop zone. Upload calls the API, and errors show a toast.
- [x] **Playwright e2e** (against `obt serve --engine-override fake` with a temp data dir and the fixture EPUB):
  1. import → configure (target `pt-BR`, preset `fast`) → run → progress reaches 100% → review shows prefixed translations
  2. edit one block → export EPUB → download succeeds
  3. a scripted rate limit (fake engine configured via a test-only env var) shows the banner → resume → completes
  4. preview renders the original book (the foliate-js container shows text from chapter 1)
- [x] **Accessibility:** an `@axe-core/playwright` scan on each screen reports no serious or critical violations.
- [x] `svelte-check` reports 0 errors.

## Deliverables

- `web/src/**` (routes, lib/components, lib/api, lib/stores)
- `web/e2e/**`
- `pnpm build` output wired to `src/openbooktranslation/server/static/`
- the CI `e2e` job enabled

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done)
- [x] Screenshots of each screen (light and dark) attached to the PR or saved under `docs/images/`.
- [x] Usable at a 1280×800 viewport and down to 1024 wide.

## Kick-off prompt
> Implement epic E06 described in `docs/epics/E06-web-ui.md`. Read `docs/architecture.md` §7–8, ADR 0004 and the E05 OpenAPI export first. Build the shell and API client, then screens in order Library → Configure → Run → Review → Preview/Export, each with Vitest tests, then the Playwright e2e flows against `obt serve` with the fake engine. The placeholder chip editor is the riskiest component: test it thoroughly.

## Notes / follow-ups

**Done in E06** (`web/`; Vitest 121 tests in 13 files, Playwright 8 e2e tests plus an opt-in screenshot run):
- Typed client generated from `openapi.json` (`pnpm gen:api`, `openapi-typescript` + `openapi-fetch`); a Vitest test fails while `schema.d.ts` is stale.
- `JobStream` reconnects itself with `?last_event_id=` (the browser's own retry cannot carry the id across a new `EventSource`). Pause and cancel wait for `job.paused` / `job.cancelled` before the controls change.
- **CSP:** foliate-js loads a book's stylesheets as `blob:` URLs, which `style-src` blocked. `style-src` now allows `blob:` (scripts still do not; `tests/api/test_security.py` covers it), and an e2e fixture fails on any CSP violation or page error.
- Chips show `InlineSpan.raw` for opaque spans (label and tooltip).
- Prettier + ESLint added for `web/` (`pnpm lint`, also in CI). `pnpm dev` proxies `/api` to `obt serve --port 8765`.
- The CI `e2e` job runs the suite (Chromium only) and uploads `web/test-results/` on failure; `test:e2e` no longer passes with no tests.
- foliate-js is pinned to upstream commit `78914ae` as a pnpm git dependency, with a local patch for teardown races ([ADR 0004](../adr/0004-frontend-sveltekit-static-foliate-js.md)). Only the paginator, EPUB parser and zip.js are bundled.
- Fonts (OFL-1.1) are bundled from `@fontsource-variable`; [ADR 0006](../adr/0006-license-apache-2.md) now lists OFL-1.1 for fonts and MPL-2.0 for dev-only tooling (`@axe-core/playwright`).
- "Virtualized table": blocks load in pages of 200 as the table scrolls, and rows use `content-visibility: auto`. That is enough for chapters of a few thousand blocks; a windowed list is a follow-up if real books need it.
- Screenshots were captured for the PR (light and dark, 1280×800) and checked at 1024 wide; they are not committed.

**Decisions**
- **Auto-resume toggle** is per book in the browser (`localStorage`) and only acts while the Run screen is open. A server-side, per-job toggle needs an API change (follow-up). `obt serve --auto-resume` still covers unattended runs.
- **Retry for failed chunks** retranslates the chunk's blocks one by one through the per-block endpoint, because there is no multi-block retranslate in the API (follow-up).

**Follow-ups**
- API: a per-job auto-resume flag, and multi-block retranslate (or `scope` by block ids on `POST /jobs`).
- Offer the foliate-js teardown fix upstream and drop `web/patches/` once it lands.
- `openapi-typescript` 7.x declares a `typescript@^5` peer dependency; it works with TypeScript 6 but warns on install. Update when a release supports TS 6.
- A drag-and-drop chip move is covered by unit tests only (jsdom and Playwright cannot drive a native drag into `contenteditable` reliably); add an e2e test if a reliable way appears.
- Windowed rendering in Review if chapters with many thousands of blocks turn out slow.
- The engine setup hint comes from the server (E03) and names the vendor's CLI product; the UI shows it as is.
- E07 owns the UI for analyze, QA findings and bilingual output; E10 must ship the built `static/` (fonts included) in the wheel.
- UI i18n (future).
