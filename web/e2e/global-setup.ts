import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join, resolve } from 'node:path'

const ROOT = resolve(import.meta.dirname, '..', '..')

/**
 * Builds the fixture EPUB (from tests/fixtures/books/public-domain-short), a long variant of it
 * (250 paragraphs per fable, more than a page of the Review list) and a cover image (a 400×600
 * PNG) for the specs.
 */
export default function globalSetup() {
  if (!existsSync(join(ROOT, 'src/openbooktranslation/server/static/index.html'))) {
    throw new Error('The web UI is not built: run `pnpm -C web build` before `pnpm test:e2e`.')
  }
  const books = join(process.env.OBT_E2E_TMP!, 'books')
  execFileSync(
    'uv',
    [
      'run',
      'python',
      '-c',
      [
        'import sys',
        'from pathlib import Path',
        'from tests.helpers.books import build_epub, long_fables',
        'from tests.helpers.docx import png',
        "build_epub('public-domain-short', Path(sys.argv[1]))",
        'Path(sys.argv[2]).write_bytes(png(400, 600, (40, 90, 160)))',
        "build_epub('public-domain-short', Path(sys.argv[3]), long_fables(250))",
      ].join('; '),
      join(books, 'Three Fables.epub'),
      join(books, 'cover.png'),
      join(books, 'Long Fables.epub'),
    ],
    { cwd: ROOT, stdio: 'inherit' },
  )
}
