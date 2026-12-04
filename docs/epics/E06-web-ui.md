# E06: Web UI (SvelteKit + foliate-js)

**Status:** Not started · **Depends on:** E05 · **MVP:** yes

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
- [ ] **Vitest:** API client error mapping; SSE store (snapshot, events, reconnect with `Last-Event-ID`, terminal close) with a mocked `EventSource`.
- [ ] **Vitest:** placeholder chip editor. Text with chips serializes back to an exact placeholder string; chips can't be partially deleted; validation flags a missing chip; reordering keeps nesting valid or is rejected.
- [ ] **Vitest:** Configure form. Validation errors are mapped to fields; preset apply and reset; the glossary CSV import parses and export round-trips.
- [ ] **Vitest:** Run screen state machine. Button enablement per job state; the rate-limit countdown works with fake timers.
- [ ] **Vitest:** Library drop zone. Upload calls the API, and errors show a toast.
- [ ] **Playwright e2e** (against `obt serve --engine-override fake` with a temp data dir and the fixture EPUB):
  1. import → configure (target `pt-BR`, preset `fast`) → run → progress reaches 100% → review shows prefixed translations
  2. edit one block → export EPUB → download succeeds
  3. a scripted rate limit (fake engine configured via a test-only env var) shows the banner → resume → completes
  4. preview renders the original book (the foliate-js container shows text from chapter 1)
- [ ] **Accessibility:** an `@axe-core/playwright` scan on each screen reports no serious or critical violations.
- [ ] `svelte-check` reports 0 errors.

## Deliverables

- `web/src/**` (routes, lib/components, lib/api, lib/stores)
- `web/e2e/**`
- `pnpm build` output wired to `src/openbooktranslation/server/static/`
- the CI `e2e` job enabled

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] Screenshots of each screen (light and dark) attached to the PR or saved under `docs/images/`.
- [ ] Usable at a 1280×800 viewport and down to 1024 wide.

## Kick-off prompt
> Implement epic E06 described in `docs/epics/E06-web-ui.md`. Read `docs/architecture.md` §7–8, ADR 0004 and the E05 OpenAPI export first. Build the shell and API client, then screens in order Library → Configure → Run → Review → Preview/Export, each with Vitest tests, then the Playwright e2e flows against `obt serve` with the fake engine. The placeholder chip editor is the riskiest component: test it thoroughly.

## Notes / follow-ups
-
