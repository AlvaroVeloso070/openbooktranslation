# OpenBookTranslation web UI

SvelteKit + TypeScript single-page app, built with `adapter-static` into
`../src/openbooktranslation/server/static` and served by the local Python server
([ADR 0004](../docs/adr/0004-frontend-sveltekit-static-foliate-js.md)).

```bash
pnpm install
pnpm dev          # dev server
pnpm check        # svelte-check (types)
pnpm test         # Vitest + @testing-library/svelte (jsdom)
pnpm test:e2e     # Playwright (specs in e2e/)
pnpm build        # writes ../src/openbooktranslation/server/static
```

From the repository root, use `pnpm -C web <script>`.
