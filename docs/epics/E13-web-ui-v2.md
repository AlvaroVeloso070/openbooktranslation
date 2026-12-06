# E13 — Web UI v2 (React + shadcn/ui)

**Status:** Done · **Depends on:** E06, E07, E11, E12 · **MVP:** no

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
**Progress:** done.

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
**Progress:** done. Every panel is wired to E12 (`GET/PUT /api/settings`, `/models`, `/health`, `/credential`, `/key`), with the API key field in *Engines*; the sidebar footer shows the default engine and its last check. The Ollama host is not editable (E12 does not expose it; see the notes).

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
**Progress:** done. The time-left estimate (`src/lib/eta.ts`, with its tests) is fed by real `chunk.completed` events and E12's token counts in the Translate screen (E13-5).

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
**Progress:** done. `cover_url` and `chapters` are read when present (`LibraryBook` in `src/lib/api/types.ts`); until E12 adds them to the project summary, every card shows a generated cover and no chapter count. "Export…" in the context menu opens the Export screen, still a placeholder (E13-8).

**Acceptance criteria**
- Grid of covers (`cover_url`, or a cover generated from the title) and list view.
- Each card shows languages, format, chapters, progress and status.
- Search, filter and sort; a context menu with open, export and delete (with confirmation).
- Drop a file anywhere to import, with the sheet for target language and preset, and upload progress. PDF needs the `pdf` extra: show the server's message.

### E13-5 Translate screen and book settings
**Progress:** done. The Translate screen (`src/features/translate/`) and the book settings sheet with the glossary editor (`src/features/book/BookSettingsSheet.tsx`, `GlossaryEditor.tsx`) are wired to the real API; the time-left estimate is fed by `chunk.completed` events and the project's `tokens`/`tokens_done`. See the notes below for the choices made.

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
**Progress:** done (`src/features/review/`, `src/lib/reviewFilter.ts`). See *Notes / follow-ups* (E13-6) for the choices made and the backend gaps.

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
**Progress:** done (`src/features/preview/`, `src/lib/foliate.ts`, `src/lib/readerLocation.ts`, `src/stores/reader.ts`). The reader opens the latest export it can show, or the one named by `?export=<file name>` (see *Notes*). The Playwright spec (`e2e/preview.spec.ts`) was ported in E13-9.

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
**Progress:** done.

**Acceptance criteria**
- Formats are limited to what the source allows.
- Target device: any app, Kindle or Kobo, which fills `output.ereader`, with the page-number options.
- Cover: choose, drop or remove, with a preview.
- Staged progress, then the report (pages, cover, warnings).
- Earlier exports (`GET .../exports`), with download and "open in reader".

### E13-9 End-to-end parity, accessibility, docs
**Progress:** the cleanup and the docs are done (see *Notes / follow-ups*, E13-9): one `engines` store, `resetStores()` resets every store, the sidebar follows the live counts, the import sheet starts from the settings' defaults, lazy routes and settings panels, dead code removed; architecture §8, testing.md, the README (stack and screenshots), CONTRIBUTING, the user guide and `web/README.md` updated; `prototype/web-v2` kept and frozen. Still open: the Playwright specs (ported separately), the keyboard and reduced-motion audit they cover, and the screenshots in the dark theme.

**Acceptance criteria**
- The Playwright specs are ported to the new UI: a11y (axe, both themes), preview, quality, rate-limit, screenshots and translate. Each runs against `obt serve --engine-override fake`, with the CSP-violation fixture.
- Review, settings (theme and API key with a mocked keychain on the server) and export specs are added.
- Keyboard focus is visible everywhere. All flows work with the keyboard. `prefers-reduced-motion` is respected.
- [architecture.md](../architecture.md) §8, [testing.md](../testing.md), the README screenshots, the user guide and CONTRIBUTING are updated.
- `prototype/web-v2` is deleted once everything in it has moved over, or kept with a note that it is frozen; decide and record it here.

## Required tests

- [x] Vitest, pure logic moved from the MVP and the prototype with their tests:
  - [x] placeholders, chip editor, run countdown, format, languages, CSV;
  - [x] ETA, progress; [x] reader location;
  - [x] review filter, diff (`diffWords` in `quality.ts`); no checks wording is left client-side.
- [x] Vitest component tests (Testing Library):
  - settings window: [x] theme switch persists; [x] API key save, remove and no-keychain states, with the key not kept after save; [x] panels persist via `PUT /api/settings`, with 422 field errors;
  - [x] library: cards, filter and sort, import sheet;
  - [x] translate screen: SSE-driven progress via a fake `EventSource`, pause waits for `job.paused`, rate-limit countdown and auto-resume (plus the book settings sheet and the glossary editor);
  - [x] review: edit and save with 422 problems, dismiss and undo, retranslate with a note, paging;
  - [x] preview: layout switch keeps the chapter (also: side-by-side chapter loading, text settings kept, plain-text exports);
  - [x] export: device fills `output.ereader`, cover upload, report, earlier exports.
- [x] JobStream reconnects with `last_event_id` and stops on terminal events.
- [x] Stale-schema test for `schema.d.ts`.
- [x] Playwright e2e (CI `e2e` job): all ported specs plus review, settings and export; axe clean in both themes; no CSP violation.
- [x] `check_dist.py` and `wheel_smoke.py` pass with the new build.

## Deliverables

- `web/` (the React app); `web/e2e/*`; `.github/workflows/ci.yml` (web job)
- `scripts/check_dist.py` and `scripts/wheel_smoke.py`, if they assert Svelte-specific files
- `docs/architecture.md` §8, `docs/testing.md`, `README.md`, `CONTRIBUTING.md`, the user guide

## Definition of Done

- [x] Global DoD ([docs/epics/README.md](README.md#definition-of-done)), with `pnpm -C web lint`, `check`, `test`, `build` and `test:e2e` green.
- [x] Every MVP UI feature listed in architecture §8 is present (checklist in the PR).
- [x] Screenshots of every screen in both themes: `OBT_E2E_SCREENSHOTS=<dir> pnpm -C web exec playwright test --project=main screenshots` captures them (Graphite and Paper); the README uses the Paper set in `docs/images/`.
- [x] New npm dependencies have permissive licences (listed in the PR).

## Kick-off prompt

> Implement epic E13 following docs/epics/E13-web-ui-v2.md and ADR 0009, porting the design from prototype/web-v2 and wiring it to the real API (E12).

## Notes / follow-ups

- **Foundation (E13-1 to E13-4)** is in: the React app, shell, themes, settings window (Appearance and About), API client, `JobStream`, Library and import. (The book screens' `ScreenPlaceholder` is gone: E13-5 to E13-8 replaced it.)
- **New npm dependencies** (all permissive): react, react-dom, react-router, radix-ui, cmdk, cn, motion, sonner, zustand, lucide-react (ISC), class-variance-authority (Apache-2.0), openapi-fetch, `@fontsource-variable/inter` (fonts under OFL-1.1, like Literata); dev: vite, `@vitejs/plugin-react`, tailwindcss, `@tailwindcss/vite`, tw-animate-css, shadcn, oxlint, `@testing-library/react`, `@testing-library/user-event`, `@types/react`, `@types/react-dom`, `@types/node`, typescript (Apache-2.0). MIT unless stated. Removed: Svelte, SvelteKit, ESLint and the Atkinson Hyperlegible font.
- **TypeScript 6**, not 7: `openapi-typescript` (and `pnpm gen:api`) needs the TypeScript JS API, which TS 7 does not ship yet.
- **The e2e specs** (`web/e2e/`) were ported to the React UI in E13-9 (see *E13-9* below). The Playwright config still starts two `obt serve --engine-override fake` servers.
- **Backend follow-ups (not changed here):**
  - ~~`server/security.py`'s `inline_script_hashes` docstring still says SvelteKit boots from an inline script~~ (done in E13-9: it names the appearance boot script).
  - The sidebar footer shows the default engine and the result of its last on-demand check (done in E13-2; with the fake-engine override it still shows the override and the version).
  - Library cards use `cover_url` and `chapters` from `ProjectSummaryOut` since E12 was merged (done).
- **Repo follow-ups:** ~~split routes with `React.lazy`~~ (done in E13-9: Translate, Review, Preview and Export are lazy routes, and the settings panels load with the window; main bundle 914.4 kB → 716.6 kB, gzip 290.0 → 232.2 kB). (Preview was lazy since E13-7: the Preview chunk is 52 kB, gzip 18 kB, plus foliate's `paginator` 21 kB, `epub` 26 kB, `zip` 36 kB and `progress` 2 kB chunks, loaded on first use.)
- **foliate-js `view.js` (decided in E13-7): not used.** `<foliate-view>` would give the page list, locations and time left, but `view.js` imports the PDF (with the PDF.js vendor files), MOBI, FB2, comic-book, fixed-layout, search and TTS modules dynamically, and Vite would ship them all. `src/lib/foliate.ts`'s `BookReader` does instead what the reader needs from it on top of the paginator, with foliate's own `progress.js` (pure code, `SectionProgress` and `TOCProgress`): fraction, locations, time left, the current TOC item and page-list page, `goToFraction`, links inside the book. Imported from foliate-js: `paginator.js`, `epub.js` (with `epubcfi.js`), `vendor/zip.js`, `progress.js`. Checked in the build output: no PDF.js, MOBI, FB2 or comic-book code.
- **Review (E13-6):**
  - **Paging:** each chapter section loads its blocks in pages of 200 when its placeholder comes within 1200 px of the screen (`IntersectionObserver`; a *Show more* button for the keyboard, *Try again* after a failure). The placeholder keeps room for the paragraphs not loaded yet, so the scroll bar and the chapter rail work before everything loads. Rows use `content-visibility: auto`; the prototype's per-row `layout` animations are dropped, since they measure every row on each render.
  - **Filters ask the server:** *edited* and *failed* use `status`, *corrected* `revised=true`, *needs attention* merges `check=any` (dismissed findings left out) and `status=failed`. Filtered listings are small, so each chapter loads whole (pages of 500) as it comes into view; chapters that the book's counts rule out are not asked for. The same rules run in the browser, so a block a fix takes out of the filter stays until the selection moves (as in the prototype). *Failed* shows only when the book has failed blocks.
  - **Search** runs in the browser over the loaded blocks; while a search is on, the rest of the chapters load one page after another.
  - **Counts:** the rail's per-chapter issues come from `GET .../findings` (every open finding, paged) plus each document's `failed` count, kept up to date after each change. *Corrected* has no count (nothing in the API counts revised blocks without listing them).
  - **Undo:** undoing a save or a retranslation sends `PATCH` with the earlier text, so the block ends up `edited` even if it was `done`, and its dismissals lapse. Nothing to undo to when the block had no translation. Dismissed findings stay in the selected block's details as "marked as fine", with *Undo* (`DELETE`), after the toast is gone.
  - **Retranslate:** the popover has the note (≤ 2000 characters) and a model select (the book's model, or another from `GET /api/engines/{id}/models`); ⌥R retranslates at once, except for a block edited by hand, where it opens the popover, which warns and sends `force`.
  - **Diff:** the MVP's `diffWords` in `src/lib/quality.ts` is the one implementation (the prototype's `diff.ts` was the same code; its tests are already in `quality.test.ts`). The diff compares the review's `old_text` with the current translation. The check labels are the prototype's ("Formatting" for placeholders). `qualityOptions`/`qualityQuery` (the MVP's quality dropdown) were no longer used and were removed in E13-9.
  - `RichText.tsx` and `ChipEditor.tsx` are in `src/features/review/` as in the prototype (the preview's side-by-side view imports `RichText` from there). Review-only API calls (retranslate with `note`/`model`, dismissals, models, all open findings) are in `src/features/review/reviewApi.ts` rather than in `api`.
  - **Backend follow-ups (not changed here):**
    - Undo needs a way to restore a block as it was (translation, status `done`, dismissals), e.g. `PATCH` with `status` or a `POST .../blocks/{id}/restore`.
    - A text search in the blocks listing (`?q=`), so a search does not have to load the whole book.
    - Per-document review counts (blocks with open findings, revised blocks) in `DocumentOut`, so the rail and the filter counts need no `/findings` scan, and *Corrected* can show its count.
    - `status` on the blocks listing takes one value; *needs attention* needs two requests per chapter (`check=any` and `status=failed`).
  - **UI follow-ups:** ~~the sidebar's Review badge counts failed blocks only~~ (done in E13-9: failed blocks plus `findings.blocks`); the e2e spec for Review came with E13-9.
- **E13-5 (Translate screen and book settings):**
  - **Engine and model select** (`features/translate/EngineModelSelect.tsx`, store `features/translate/engines.ts`): engines from `GET /api/engines`, models from `.../models` for every engine. Health is checked when the select opens (results reused for a minute), never when the screen loads, because the `claude-subscription` and `gemini-cli` checks send a request with the user's plan; under `--engine-override fake` nothing is checked and the select says so. An engine whose check is not `ok` is listed with its message and hint and its models are disabled (the current one stays selectable). The model in `pipeline.yaml` stays free text: a model missing from the list is still shown. The settings window's Engines panel (E13-2) can reuse the store (done in E13-9: one `stores/engines.ts`).
  - **Engine, model and effort** on the screen save `pipeline.yaml` at once (`PUT .../pipeline`); they are locked while a job runs (a running job keeps its settings; a paused one picks up the change on resume). Effort is disabled for engines without `supports_effort`.
  - **Progress:** a run over the whole book uses the stream's counts as they arrive; the project is fetched again after events (at once for lifecycle events, at most every 800 ms for progress) for the chapters, tokens, usage and findings. Speed is paragraphs a minute over the same sliding window as the time left. "Sent" counts input plus cache tokens. Cost shows dollars when the engine reports them, else "Included in your plan" (subscription), "Free" (Ollama, fake) or "Not reported".
  - **Failed paragraphs:** the list merges the stored failures (`GET .../blocks?status=failed` for chapters with failures, grouped by chapter and error) with the stream's `chunk.failed` reports that are newer than the last load; each group has Retry (`POST .../retranslate` per block, as in the MVP), available when no run is active. The banner's "Retry N" starts a new run (it translates pending and failed paragraphs).
  - **Stop** is the prototype's name for cancel; it waits for `job.cancelled` like pause waits for `job.paused`.
  - **Book settings sheet:** everything the MVP Configure form had, plus the engine and model select, effort and parallel requests; presets are named as in the import sheet (Quick, Careful). The form loads when the sheet opens; Close discards unsaved changes. "Run analysis now" needs saved changes and no running job.
  - **Shared files touched:** none of `router.tsx`, `routes.ts`, `client.ts`, `types.ts`, `fixtures.ts` or `index.css`. New endpoints (models) are called with `call(() => client.GET(...))`. `features/book/BookRoute.test.tsx` lost its Translate placeholder row.
  - **Follow-ups:**
    - Retrying a group calls `retranslate` once per paragraph (one job each). A backend route that retries a list of blocks (or `POST .../jobs` with block ids) would make it one job.
    - `ProjectOut.engine` has no effort: the screen reads it from `GET .../pipeline` (one more request on open). Adding `effort` to `EngineRef` would save it.
    - Health has no "all engines" route; the select sends one request per engine.
    - ~~`components/ui/slider.tsx`'s track colour (`bg-muted`) barely shows on the sheet's background~~ (done in E13-9: the component's track uses `bg-foreground/12`; the sheet's override is gone).
- **Settings window (E13-2):**
  - Calls and types of the E12 endpoints live in `features/settings/settingsApi.ts` (not in `lib/api/client.ts`); the stores are `stores/appSettings.ts` (settings, presets, pipeline schema) and `stores/engineStatus.ts` (engines, last health check, models; merged into `stores/engines.ts` in E13-9). Neither holds a credential.
  - Panels save on change (switches, selects) or on Enter/blur (numbers). `PUT /api/settings` replaces `pipeline_defaults` as a whole, so the panel sends the current object with one key changed (`lib/pipelineDefaults.ts`). Numbers are checked against the bounds in `GET /api/schema/pipeline` first; a 422 shows each field's message on its row.
  - The values shown are the ones new books get: `pipeline_defaults`, else the default preset's (`GET /api/presets`), else the schema default. "Use the approach's values" removes a panel's keys.
  - *Engines*: one default engine and model (`default_engine`/`default_model`); the default engine's card edits the model, the others have "Use for new books". Health is checked only on "Check now" / "Test connection" (a check may start a CLI). The fake engine is listed only when it is in use (override or default). When the model list is empty (Ollama down), the model is free text.
  - *API key*: the key lives only in the field's state and is cleared the moment "Save to keychain" is pressed, whatever the outcome; 409/422/503 are shown in the field with the server's hint. A component test checks that the key is in no store, storage, URL or the page after saving or failing.
  - *E-readers* edits `output.ereader` as it is (on/off, page numbers, characters per page, cover fix, EPUB 2 upgrade) rather than a device, since the config has no device field.
  - *Advanced*: data folder, address and port are read-only with their source; log level and upload limit are editable. There is no "show in file manager" (no endpoint): "Copy path" instead.
- **Export (E13-8):**
  - The device fills the book's `output.ereader` in `pipeline.yaml` (`PUT .../pipeline`, only when it changed) just before `POST .../exports`: "Any reading app" sets `enabled: false`; Kindle and Kobo set `enabled: true` with the page-number options. Kindle and Kobo produce the same EPUB, so which one was picked is remembered in `localStorage` (`obt.export.device`) only for the labels.
  - Progress is staged on the client (saving the e-reader settings, writing, checking the list): the API has one blocking request, no export events.
  - "Open in reader" links to **`/books/:slug/preview?export=<file name>`** (URL-encoded name from `GET .../exports`). E13-7 should open that export when the parameter is present (Word documents get no link).
- **Backend follow-ups (from E13-2/E13-8, not changed here):**
  - `EreaderConfig` has no device field (Kindle vs Kobo); add one if the two ever differ (Kobo kepub).
  - The Ollama host is only `OLLAMA_HOST` in the server's environment; E12 exposes no setting for it, so the panel shows the hint only.
  - No endpoint opens the data folder in the file manager.
  - Exports have no progress events; a large book's export shows one long "Writing" step.
- **UI follow-up:** ~~the import sheet (E13-4) picks its own target language and preset~~ (done in E13-9: it starts from `default_target_language` and `default_preset` when they are set, else the last language used and `fast`).
- **Preview (E13-7) notes:**
  - **Query parameter:** `/books/:slug/preview?export=<file name>`, the URL-encoded `name` from `GET .../exports` (the Export screen's "Open in reader" link). An unknown name shows a toast and the latest export. Without the parameter the reader opens the newest export of the book's kind (EPUB for EPUB, PDF and Word books; text or Markdown for text books), else the newest it can show; Word exports cannot be shown. A menu in the toolbar switches between exports. With no export, "Build an export" (`POST .../exports` with the pipeline's format) is offered.
  - **Keeping the place:** each view hands the next a place (the chapter file, which is both the EPUB section's path and the document's `href`, how far into it, and the fraction of the book as the fallback). Two pages and one page keep the same paginator, so its own anchor holds. The paginator reports a chapter's last page as 1 into it: side by side then opens on that chapter's last screen, not on the next chapter (the bug the prototype fixed).
  - **Side by side** lists the documents with blocks, except the EPUB 2 NCX (the EPUB 3 nav shows as its "Contents" chapter). A chapter loads its blocks (pages of 500) when it comes within one screen of the view, or when the reader jumps to it (contents, progress bar, the place from another layout; the chapters it passes are not loaded). Until then it holds about its height; the view keeps its place by hand as chapters above it arrive (native scroll anchoring off). Fractions and chapter marks come from the documents' token counts.
  - **Pages in the book's frames** use the theme's colour scheme (`color-scheme: dark|light`), otherwise Chromium paints an opaque white backdrop behind a frame whose scheme differs from the page's (dark theme on a light system). The typefaces (Literata, Inter) are loaded by absolute URL from the app's own font files: a relative URL means nothing in a `blob:` document, and inlining them as data would add 300 kB to the chunk.
  - **Text settings** (size, typeface, line spacing, margins, one or two pages) live in `localStorage["obt.reader"]` (`src/stores/reader.ts`).
  - `src/components/ui/slider.tsx` passes `aria-label` to the thumb (the element with `role="slider"`), so the reader's sliders have names.
  - The side-by-side view uses Review's `src/features/review/RichText.tsx` (the same file as on the Review branch).
  - **Follow-ups:** the side-by-side footer names a chapter by the document's (source) title, while the EPUB views use the export's (translated) TOC; the backend could expose the translated title. Percent read differs slightly between the EPUB views (foliate counts to the end of the page) and side by side (top of the view). A very long chapter (thousands of blocks) still renders all its blocks once loaded; `content-visibility` or paging within a chapter can come with Review's list work.
- **E13-9 (cleanup and docs):**
  - **One engines store** (`src/stores/engines.ts`) replaces `features/translate/engines.ts` and `stores/engineStatus.ts`: the engine list and each engine's models are fetched once (concurrent calls share one request); `check(id, maxAge)` joins a check in flight and reuses a result younger than `maxAge` (the select passes a minute, "Check now" none). `api.models` moved into `lib/api/client.ts`, so `reviewApi.ts` and `settingsApi.ts` no longer have their own. `resetStores()` (`src/lib/testing/app.tsx`) resets every store, so the tests' own resets are gone.
  - **Sidebar:** the Translate screen hands the stream's counts to the `library` store (`setLive`), so the "In progress" entry moves with the screen (`livePercent`); the Review badge is failed blocks plus `findings.blocks`.
  - **Route splitting:** `src/app/lazyPage.tsx` wraps `React.lazy` with a spinner (`role="status"`, named "Loading the book", "Loading the review", "Loading the preview", "Loading the export"); the settings window's panels are one lazy chunk (`SettingsPanel.tsx`, "Loading the settings"). Main bundle 914.4 kB → 716.6 kB (gzip 290.0 → 232.2 kB). The chunks are modules from `'self'`, so the CSP is unchanged.
  - **Dead code removed:** unused helpers in `lib/quality.ts` (`qualityOptions`, `qualityQuery`, the MVP check tables), `lib/format.ts` (status text and tone, `languagePair`, `blockNumber`), `lib/languages.ts` (`searchLanguages`), `lib/chipEditor.ts` (`plainToEncoded`), `lib/foliate.ts` (`flattenToc`), `lib/progress.ts` (`emptyCounts`), and the unused shadcn components (badge, progress, scroll-area, separator, tabs, toggle, toggle-group).
  - **Screenshots** (`docs/images/`): taken with Playwright in script mode against `obt serve --engine-override fake` (1280×800, Paper theme, the Three Fables test book), as CONTRIBUTING describes; `configure.png` and `run.png` are gone with their screens.
  - **`prototype/web-v2` is kept, frozen** (decided in E13-9): everything in it has moved to `web/`, but it stays as the design reference (the mocked flows run without a server). Its README said so; it got no fixes and was not built or tested in CI. **Deleted on 2026-12-06:** `web/` had long outgrown it (the UI translations of [ADR 0015](../adr/0015-web-ui-translations.md) were the last change it did not have); it remains in the git history.
- **E13-9 (end-to-end specs and accessibility):**
  - **Specs:** `translate`, `rate-limit`, `preview`, `quality`, `a11y` and `screenshots` ported; `review`, `settings` and `export` added (see [testing.md](../testing.md)). Locators go by role and name; the CSP and page-error fixture is on every spec. Two full runs: 18 passed, 1 skipped (screenshots, opt-in).
  - **Fake keychain:** `tests/helpers/e2e_keyring.py` (a `MemoryKeyring` subclass registered as "In-memory keychain (e2e)" in `credentials.SECURE_BACKENDS`), loaded by the e2e servers through `PYTHON_KEYRING_BACKEND` with the repository root on `PYTHONPATH`; `ANTHROPIC_API_KEY` is removed from their environment. No backend change.
  - **Bugs fixed:** a run that ended before the Translate screen's stream connected (a short book with the fake engine) left the screen on "Stopped" with stale counts; the screen now catches up from the stream's snapshot (`activityFromEndedJob`). The settings' *Parallel requests* slider had no accessible name (`Slider` forwards `aria-labelledby` to its thumb). Library cards had an `aria-label` that did not contain their visible text (label-in-name); the status is now in the text, with a screen-reader prefix.
  - **Contrast (WCAG AA, both themes):** Paper's `--primary`, `--tint`, `--ring`, `--ok`, `--warn`, `--destructive`, `--muted-foreground` and `--faint` are darker; Graphite's `--muted-foreground`, `--faint` and `--destructive` are lighter; the reader's muted colours too. `text-foreground/70` and `opacity-70` text became `text-muted-foreground` or `opacity-80`; the Review list is a focusable region (axe's scrollable-region-focusable); the Activity feed's *Review them* link is underlined.
  - **Follow-ups:** `rate-limit.spec.ts` depends on the fake engine's call counts (the script rate-limits calls 3 and 10 of the server process, so the two tests must run in order on a fresh server); keyboard shortcuts in the reader are ignored while a sheet is still closing (the spec waits for it), which a fast user may notice.
