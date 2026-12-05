# ADR 0009: Frontend with React and shadcn/ui

- **Status:** Accepted (supersedes [0004](0004-frontend-sveltekit-static-foliate-js.md))
- **Date:** 2026-12-04

## Context

The MVP web UI (E06, ADR 0004) is a SvelteKit static app with hand-written CSS. It covers every screen, but it was built to get the pipeline usable, not as the product's final shape:

- settings are spread across screens;
- dark mode only follows the system;
- the library is a list;
- the reader shows one column with little control over the layout.

Before changing the codebase we built a clickable prototype of the final UI in `prototype/web-v2` (merged in PR #3). It runs on mocked data that has the shape of the real API, and covers:

- a desktop-like shell with a sidebar, a toolbar and a command palette;
- a library of covers;
- the translation screen with an estimate of the time left;
- the review screen with the chip editor and quality findings;
- the reader: one page, two pages, or the original next to the translation;
- the export screen with e-reader targets;
- one settings window, with low-contrast dark and light themes, an accent colour and model selects per engine.

It was built with React and shadcn/ui. The prototype is the reference for the real UI, and porting it to Svelte would mean rewriting every screen a second time.

## Decision

- **The web UI is a React single-page app** in `web/`, replacing the SvelteKit app. It is written in TypeScript (strict), built with **Vite** and managed with `pnpm`.
- **Components come from [shadcn/ui](https://ui.shadcn.com)** on Radix primitives (MIT).
  - The components are copied into the repository (`web/src/components/ui/`) and owned by us; there is no runtime component library to upgrade.
  - Styling uses **Tailwind CSS v4** with theme tokens as CSS variables. The themes are a graphite dark (the default) and a paper light, both low contrast, with a configurable accent colour and "follow the system".
- **Supporting libraries:**
  - `react-router` for routes; `zustand` for UI state.
  - `motion` for transitions, all of which respect `prefers-reduced-motion`.
  - `sonner` for toasts, `cmdk` for the command palette, `lucide-react` for icons.
  - Fonts are bundled with fontsource: Inter for the UI and Literata for the reader. Nothing is fetched at runtime.
- **Unchanged from ADR 0004:**
  - The build output still goes to `src/openbooktranslation/server/static/`, and FastAPI serves it with the SPA fallback. There is no Node at runtime.
  - The API contract stays as it is: REST and SSE. Types are generated from the exported OpenAPI schema (`web/src/lib/api/openapi.json`, `pnpm gen:api`, openapi-typescript) and calls go through `openapi-fetch`.
  - **foliate-js** stays the EPUB renderer, pinned to the same commit with the same teardown patch (`web/patches/foliate-js@0.0.0.patch`), and only `paginator.js`, `epub.js` and `vendor/zip.js` are imported.
  - The pure logic of the MVP UI moves over with its tests: placeholders, the chip editor, the run countdown, formatting, languages and CSV.
- **Tooling:**
  - `tsc` for type checking (it replaces `svelte-check`); oxlint and prettier for lint and format.
  - Vitest with Testing Library for units and components; Playwright (with axe) for end-to-end tests against `obt serve --engine-override fake`.
- The migration happens in one epic (E13). The SvelteKit app is removed when the React app reaches feature parity, so the two never ship side by side.

## Consequences

- The product UI matches the reviewed prototype, and the prototype's components and logic can be moved over rather than rewritten.
- The bundle is larger than the Svelte one, but it is served locally, so the cost is small.
- Contributors still need Node and pnpm only to work on the UI. The Python package keeps shipping prebuilt assets, and `check_dist.py` and `wheel_smoke.py` keep checking them.
- The CI web job changes its commands (`pnpm check` runs `tsc` instead of `svelte-check`); the job itself and the e2e job stay.
- The shadcn components in `web/src/components/ui/` are our code: we upgrade them by hand.
- Every dependency must have a permissive licence; `tests/test_licenses.py` covers only Python, so new npm dependencies are reviewed by hand (React, Radix, shadcn, Tailwind, motion, zustand, react-router, sonner, cmdk and lucide are MIT or ISC).

## Alternatives considered

- **Keep SvelteKit and restyle it:** the cheapest option, but every screen of the prototype would have to be rewritten in Svelte, and Svelte has no equivalent of shadcn/ui with the same coverage of accessible primitives.
- **Next.js:** brings a server runtime and routing conventions we do not need for a static, local SPA.
- **A desktop shell (Tauri, Electron):** a native window and keychain access, but a second packaging and release pipeline. The local web UI plus `obt serve` stays the delivery model; this can be revisited later.
