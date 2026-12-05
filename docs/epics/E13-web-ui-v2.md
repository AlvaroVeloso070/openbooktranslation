# E13 — Web UI v2 (React + shadcn/ui)

**Status:** In progress · **Depends on:** E06, E07, E11, E12 · **MVP:** no

## Goal

The web UI in `web/` becomes the React app designed in the prototype (`prototype/web-v2`), wired to the real API.

- It does everything the SvelteKit UI did:
  - library and import;
  - full pipeline configuration, glossary and analysis;
  - running jobs with SSE, quality stages, rate-limit and auth banners, auto-resume;
  - review with the chip editor;
  - preview;
  - export with a cover.
- It adds what the prototype introduced:
  - a desktop-like shell with themes and an accent colour;
  - one settings window, including the API key;
  - a library of covers;
  - model selects;
  - a time-left estimate;
  - the reader's page layouts and the side-by-side view;
  - dismissing findings and notes for retranslation.
- The SvelteKit app is removed.

## Context

- [ADR 0009](../adr/0009-frontend-react-shadcn.md): the stack and what is kept from ADR 0004.
- [ADR 0010](../adr/0010-api-key-in-os-keychain.md): the API key field.
- [E12](E12-api-for-ui-v2.md): the endpoints the new screens use.
- The prototype is the design reference for every screen.
  - Its components, its pure logic (with tests) and its styles move over: `src/lib/*`, `src/components/*`, `src/index.css`.
  - Its mocks and stores do not. The prototype's controls (the flask button) are not part of the product.
- MVP behaviours to keep:
  - [Architecture §8](../architecture.md#8-web-ui), *Implementation notes*: generated API types, `ApiError`, JobStream reconnection, auto-resume, the chip editor, review paging;
  - [E06](E06-web-ui.md);
  - [E07](E07-quality-stages.md) for the UI parts.

## Scope

**In:**
- Replacing the app in `web/`.
- Its unit, component and end-to-end tests.
- CI and packaging updates.
- The docs.

**Out:**
- UI translation (i18n).
- A desktop shell (Tauri, Electron).
- Kobo kepub (E11 follow-up).
- Backend changes beyond what E12 defines. If a screen needs something more, write it down as a follow-up.

## Stories

### E13-1 Scaffold, tooling, CI
As a contributor, I want the new app to build, test and ship like the old one.

**Acceptance criteria**
- `web/` is a Vite + React 19 + TypeScript strict app with Tailwind v4 and shadcn/ui, set up as in the prototype (alias `@/`, `components.json`, `src/components/ui/`).
- **Kept:**
  - `pnpm` and `packageManager`;
  - the foliate-js pin and patch;
  - fontsource fonts;
  - `src/lib/api/openapi.json` and `pnpm gen:api`, which generates `src/lib/api/schema.d.ts`, with a Vitest test that fails when it is stale.
- **Scripts:** `dev`, `build` (to `../src/openbooktranslation/server/static`), `check` (`tsc -b`), `test` (Vitest), `test:e2e` (Playwright), `lint` (prettier check + oxlint), `format`, `gen:api`.
- In dev, the Vite server proxies `/api` to a running `obt serve`.
- The built `index.html` works with the server's CSP: no inline scripts other than the hashed ones the server computes; check `server/security.py`'s handling.
- The CI web job runs `lint`, `check`, `test` and `build`. `check_dist.py` and `wheel_smoke.py` pass with the new assets.
- The SvelteKit sources, configs and dependencies are removed.

### E13-2 Shell, themes, settings window
As a user, I want a calm, consistent app with all settings in one place.

**Acceptance criteria**
- **Shell:** sidebar (library, the open book's sections), unified toolbar, ⌘/Ctrl+K command palette, ⌘/Ctrl+, for settings, toasts.
- **Themes:** Graphite (default) and Paper; follow the system; accent colour; interface size; reduce motion. All are kept in `localStorage`.
- **Settings window panels:**
  - *Appearance*.
  - *Engines*: status from `/health`, setup steps, default model from `/models`, the Anthropic API key from `/credential` and `/key`, and the Ollama host if E12 exposes it.
  - *Translation defaults*, *Quality*, *E-readers*: `GET/PUT /api/settings` with `pipeline_defaults`.
  - *Advanced*: data folder, address and log level, read-only where E12 says so.
  - *About*.
- **API key field:**
  - masked, with show and paste;
  - "Save to keychain", "Test connection" (health) and "Remove";
  - it shows the source in use and the last four characters;
  - with no keychain, it explains the alternatives;
  - the key is never kept in client state after saving and never written to `localStorage`.

### E13-3 API client and job events
As a developer, I want one typed client and a reliable event stream.

**Acceptance criteria**
- `openapi-fetch` client with `ApiError`: `code`, `message`, `fields`, `problems`, `hint`, `resumeAfter`. It shows the toast by default, and a call can opt out.
- Upload with progress.
- `JobStream` (a hook and store) keeps the MVP behaviour:
  - it reconnects with `last_event_id`;
  - it stops on terminal events;
  - pause and cancel answer with the job before the change, so the screen waits for `job.paused` or `job.cancelled`.
- The time-left estimate (`lib/eta.ts` from the prototype) is fed by real events and E12's token counts.

### E13-4 Library and import
**Acceptance criteria**
- Grid of covers (`cover_url`, or a cover generated from the title) and list view.
- Each card shows languages, format, chapters, progress and status.
- Search, filter and sort; a context menu with open, export and delete (with confirmation).
- Drop a file anywhere to import, with the sheet for target language and preset, and upload progress. PDF needs the `pdf` extra: show the server's message.

### E13-5 Translate screen and book settings
**Acceptance criteria**
- **Controls:**
  - an engine and model select, grouped by engine; engines that are not set up are disabled, with their hint;
  - effort;
  - start, pause, resume, cancel.
- **Progress:**
  - overall and per-chapter progress;
  - time left and expected finish;
  - speed, tokens and cost;
  - quality stages as they run;
  - findings summary;
  - activity feed with failed chunks and retry.
- **Banners:**
  - rate-limit banner with countdown, and auto-resume kept per book;
  - auth banner with the engine's hint.
- **Book settings** (inspector sheet): everything the MVP Configure screen had:
  - languages, preset, chunk size, style prompt, output formats;
  - quality toggles, analysis scope and "Run analysis now";
  - style notes, bilingual headings;
  - `output.ereader`;
  - the glossary editor, with entries from the analysis marked and CSV import/export.

### E13-6 Review
**Acceptance criteria**
- **Layout:** the prototype's design: chapter rail with scroll spy, filters (all, needs attention, corrected, edited, failed), search, keyboard shortcuts.
- **Paging:** blocks load from `GET .../documents/{idx}/blocks`, page by page as the list scrolls, so large books stay fast. Use a virtualized list or `content-visibility`.
- **Editing:**
  - the chip editor with clickable missing placeholders;
  - save (`PATCH`) shows the server's 422 `problems`, and undo is available;
  - retranslate with a note and an optional model (E12-7); a block edited by hand asks first and then sends `force`.
- **Findings:**
  - reader-friendly messages;
  - mark as fine, and undo, through E12-6's dismissal API;
  - word diff for corrections by the review pass;
  - "Run checks" (`POST .../qa`) with the summary.

### E13-7 Preview
**Acceptance criteria**
- **Reader:** foliate-js, with the original (`/source`) or the latest export.
- **Layouts:** one page, two pages as an open book, and side by side, which is built from the blocks and loads chapter by chapter as it scrolls. The place in the book is kept when the layout changes.
- **Position:**
  - "Page X of Y" from the page list (E11) when there is one, otherwise the location;
  - percent read, current chapter, time left in the chapter;
  - a draggable progress bar with chapter marks.
- **Controls:** table of contents; text settings (size, typeface, spacing, margins), remembered; keys ←/→, T and F.
- **Formats:** text and Markdown exports are shown as plain text.

### E13-8 Export
**Acceptance criteria**
- Formats are limited to what the source allows.
- Target device: any app, Kindle or Kobo, which fills `output.ereader`, with the page-number options.
- Cover: choose, drop or remove, with a preview.
- Staged progress, then the report (pages, cover, warnings).
- Earlier exports (`GET .../exports`), with download and "open in reader".

### E13-9 End-to-end parity, accessibility, docs
**Acceptance criteria**
- The Playwright specs are ported to the new UI: a11y (axe, both themes), preview, quality, rate-limit, screenshots and translate. Each runs against `obt serve --engine-override fake`, with the CSP-violation fixture.
- Review, settings (theme and API key with a mocked keychain on the server) and export specs are added.
- Keyboard focus is visible everywhere. All flows work with the keyboard. `prefers-reduced-motion` is respected.
- [architecture.md](../architecture.md) §8, [testing.md](../testing.md), the README screenshots, the user guide and CONTRIBUTING are updated.
- `prototype/web-v2` is deleted once everything in it has moved over, or kept with a note that it is frozen; decide and record it here.

## Required tests

- [ ] Vitest, pure logic moved from the MVP and the prototype with their tests:
  - placeholders, chip editor, run countdown, format, languages, CSV;
  - ETA, progress, reader location;
  - review filter, diff, checks wording if any is left client-side.
- [ ] Vitest component tests (Testing Library):
  - settings window: theme switch persists; API key save, remove and no-keychain states, with the key not kept after save;
  - library: cards, filter and sort, import sheet;
  - translate screen: SSE-driven progress via a fake `EventSource`, pause waits for `job.paused`, rate-limit countdown and auto-resume;
  - review: edit and save with 422 problems, dismiss and undo, retranslate with a note, paging;
  - preview: layout switch keeps the chapter;
  - export: device fills `output.ereader`, cover upload, report.
- [ ] JobStream reconnects with `last_event_id` and stops on terminal events.
- [ ] Stale-schema test for `schema.d.ts`.
- [ ] Playwright e2e (CI `e2e` job): all ported specs plus review, settings and export; axe clean in both themes; no CSP violation.
- [ ] `check_dist.py` and `wheel_smoke.py` pass with the new build.

## Deliverables

- `web/` (the React app); `web/e2e/*`; `.github/workflows/ci.yml` (web job)
- `scripts/check_dist.py` and `scripts/wheel_smoke.py`, if they assert Svelte-specific files
- `docs/architecture.md` §8, `docs/testing.md`, `README.md`, `CONTRIBUTING.md`, the user guide

## Definition of Done

- [ ] Global DoD ([docs/epics/README.md](README.md#definition-of-done)), with `pnpm -C web lint`, `check`, `test`, `build` and `test:e2e` green.
- [ ] Every MVP UI feature listed in architecture §8 is present (checklist in the PR).
- [ ] Screenshots of every screen in both themes.
- [ ] New npm dependencies have permissive licences (listed in the PR).

## Kick-off prompt

> Implement epic E13 following docs/epics/E13-web-ui-v2.md and ADR 0009, porting the design from prototype/web-v2 and wiring it to the real API (E12).

## Notes / follow-ups
