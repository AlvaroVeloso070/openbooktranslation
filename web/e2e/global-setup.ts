import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join, resolve } from 'node:path'

const ROOT = resolve(import.meta.dirname, '..', '..')

/** Builds the fixture EPUB (from tests/fixtures/books/public-domain-short) for the specs. */
export default function globalSetup() {
  if (!existsSync(join(ROOT, 'src/openbooktranslation/server/static/index.html'))) {
    throw new Error('The web UI is not built: run `pnpm -C web build` before `pnpm test:e2e`.')
  }
  const out = join(process.env.OBT_E2E_TMP!, 'books', 'Three Fables.epub')
  execFileSync(
    'uv',
    [
      'run',
      'python',
      '-c',
      'import sys; from pathlib import Path; from tests.helpers.books import build_epub; ' + "build_epub('public-domain-short', Path(sys.argv[1]))",
      out,
    ],
    { cwd: ROOT, stdio: 'inherit' },
  )
}
