# ADR 0004: Frontend with SvelteKit (static) and foliate-js for book preview

- **Status:** Superseded by [0009](0009-frontend-react-shadcn.md)
- **Date:** 2026-12-04

## Context

The user needs a friendly local web interface:
- library
- pipeline configuration
- live progress
- side-by-side review and editing
- a real book preview

It must ship inside the Python package and work offline.

## Decision

- **SvelteKit** with `adapter-static`, in TypeScript and managed with `pnpm`, lives in `web/`.
  - The build output goes to `src/openbooktranslation/server/static/`.
  - FastAPI serves it with a SPA fallback.
- **[foliate-js](https://github.com/johnfactotum/foliate-js)** (MIT) renders EPUBs in the browser for the Preview screen. It is pinned as a pnpm git dependency to one upstream commit (`web/package.json`) and bundled at build time, so nothing is fetched at runtime.
  - Only `paginator.js`, `epub.js` and `vendor/zip.js` (BSD-3-Clause) are imported; the PDF.js vendor files are not bundled.
  - `web/patches/foliate-js@0.0.0.patch` (applied by `pnpm install`) guards against teardown races: a view or paginator destroyed while a section is still loading no longer throws. It should be offered upstream; drop the patch when upstream has an equivalent fix.
- The UI talks to the backend over REST, and over **SSE** for job events.

## Consequences

- Small bundles and a simple reactive model. The built assets are static, so there is no Node at runtime.
- Contributors need Node and pnpm only to work on the UI. The Python package ships the prebuilt assets.

## Alternatives considered

- **React + Vite:** larger ecosystem, but heavier for this scope.
- **HTMX + Jinja:** a single language, but a poor fit for the interactive side-by-side editor and the reader.
- **epub.js:** older and less maintained than foliate-js.
