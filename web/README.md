# OpenBookTranslation web UI

React 19 + TypeScript single-page app (Vite, Tailwind v4, shadcn/ui), built into
`../src/openbooktranslation/server/static` and served by the local Python server
([ADR 0009](../docs/adr/0009-frontend-react-shadcn.md)).

```bash
pnpm install
pnpm dev          # dev server; proxies /api to `uv run obt serve --port 8765` (OBT_API)
pnpm check        # tsc -b (types)
pnpm lint         # Prettier + oxlint (`pnpm format` rewrites)
pnpm test         # Vitest + Testing Library (jsdom)
pnpm build        # writes ../src/openbooktranslation/server/static
pnpm test:e2e     # Playwright (specs in e2e/); needs `pnpm build` and `uv sync` first
pnpm gen:api      # regenerate src/lib/api/schema.d.ts from src/lib/api/openapi.json
```

From the repository root, use `pnpm -C web <script>`.

- **Layout:** `src/app/` (shell, router, palette, shortcuts), `src/features/<screen>/`
  (library, book, translate, review, preview, export, settings), `src/components/` (shadcn/ui
  primitives in `components/ui/`, ours to edit), `src/lib/` (framework-free logic and the API
  client), `src/stores/` (zustand: appearance, ui, server, library, appSettings, engines,
  reader). See [architecture §8](../docs/architecture.md#8-web-ui).
- **Adding a screen:** a page under `src/features/<name>/`, a route in `src/app/router.tsx`
  (book screens are lazy: `lazyPage(() => import(...))`), and for a book screen an entry in
  `BOOK_SECTIONS` (`src/app/routes.ts`).
- **Engines:** use the shared `useEngines` store (`src/stores/engines.ts`) for the engine list,
  models and health; never check health when a screen loads (a check may start a CLI or spend
  a request of the user's plan).
- **Tests:** `renderApp(path)`, `mockApi({...})` and `resetStores()` in `src/lib/testing/app.tsx`;
  fixtures in `src/lib/testing/`. See [testing.md](../docs/testing.md).
- **Try it without an LLM account:** `pnpm build`, then
  `uv run obt serve --engine-override fake` runs every job on the built-in fake engine.
- **API types:** after an API change, run `uv run python -m openbooktranslation.server.openapi`
  (refreshes `openapi.json`), then `pnpm gen:api`. Tests fail while either file is stale.
- **`index.html`** may contain only the one inline script that applies the saved theme: the
  server's CSP allows it by hash (`src/lib/indexHtml.test.ts`).
- **E2E:** the first run needs a browser: `pnpm exec playwright install chromium`. The config
  starts its own servers on ports 41731–41732 (`OBT_E2E_PORT` to change) with temporary data dirs.
- **Screenshots:** `OBT_E2E_SCREENSHOTS=/some/dir pnpm exec playwright test --project=main screenshots`.
- **foliate-js** is pinned to an upstream commit and patched by `patches/foliate-js@0.0.0.patch`
  (applied on install).
