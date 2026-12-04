# OpenBookTranslation web UI

SvelteKit + TypeScript single-page app, built with `adapter-static` into
`../src/openbooktranslation/server/static` and served by the local Python server
([ADR 0004](../docs/adr/0004-frontend-sveltekit-static-foliate-js.md)).

```bash
pnpm install
pnpm dev          # dev server; proxies /api to `uv run obt serve --port 8765` (OBT_API)
pnpm check        # svelte-check (types)
pnpm lint         # Prettier + ESLint (`pnpm format` rewrites)
pnpm test         # Vitest + @testing-library/svelte (jsdom)
pnpm build        # writes ../src/openbooktranslation/server/static
pnpm test:e2e     # Playwright (specs in e2e/); needs `pnpm build` and `uv sync` first
pnpm gen:api      # regenerate src/lib/api/schema.d.ts from src/lib/api/openapi.json
```

From the repository root, use `pnpm -C web <script>`.

- **Try it without an LLM account:** `pnpm build`, then
  `uv run obt serve --engine-override fake` runs every job on the built-in fake engine.
- **API types:** after an API change, run `uv run python -m openbooktranslation.server.openapi`
  (refreshes `openapi.json`), then `pnpm gen:api`. Tests fail while either file is stale.
- **E2E:** the first run needs a browser: `pnpm exec playwright install chromium`. The config
  starts its own servers on ports 41731–41732 (`OBT_E2E_PORT` to change) with temporary data dirs.
- **Screenshots:** `OBT_E2E_SCREENSHOTS=/some/dir pnpm exec playwright test --project=main screenshots`.
- **foliate-js** is pinned to an upstream commit and patched by `patches/foliate-js@0.0.0.patch`
  (applied on install).
