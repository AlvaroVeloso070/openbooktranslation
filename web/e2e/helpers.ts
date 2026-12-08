import AxeBuilder from '@axe-core/playwright'
import { expect, test as base, type Locator, type Page } from '@playwright/test'
import { basename, join } from 'node:path'

/** The fixture book, a long variant of it (250 paragraphs per fable) and a cover image (built by global-setup.ts). */
export const BOOK = join(process.env.OBT_E2E_TMP ?? '', 'books', 'Three Fables.epub')
export const LONG_BOOK = join(process.env.OBT_E2E_TMP ?? '', 'books', 'Long Fables.epub')
export const COVER = join(process.env.OBT_E2E_TMP ?? '', 'books', 'cover.png')

/**
 * The name of the main server's exports: when a book is added, the fake engine translates the title as
 * "Três Fábulas de Esopo" by "Esopo" (`book_metadata` in playwright.config.ts).
 */
export const EXPORT_STEM = 'Três Fábulas de Esopo - Esopo'

/**
 * `page` that fails the test on Content-Security-Policy violations and uncaught page errors,
 * so a UI that breaks under the server's CSP cannot pass.
 */
export const test = base.extend<{ problems: string[] }>({
  problems: [
    async ({ page }, use) => {
      const problems: string[] = []
      page.on('console', (message) => {
        if (message.type() === 'error' && /Content Security Policy|Refused to/i.test(message.text())) {
          problems.push(`CSP: ${message.text()}`)
        }
      })
      page.on('pageerror', (error) => problems.push(`page error: ${error.message}\n${error.stack ?? ''}`))
      await use(problems)
      expect(problems, 'CSP violations or page errors').toEqual([])
    },
    { auto: true },
  ],
})

export { expect }

export type Theme = 'dark' | 'light'
/** The names the settings window gives the themes. */
export const THEME_NAME: Record<Theme, string> = { dark: 'Graphite', light: 'Paper' }

/** Opens every page of this test in the given theme (as if chosen in Settings → Appearance). */
export async function useTheme(page: Page, theme: Theme) {
  await page.addInitScript((mode) => {
    localStorage.setItem('obt.appearance', JSON.stringify({ state: { theme: mode, accent: 'violet', scale: 'medium', reduceMotion: false }, version: 1 }))
  }, theme)
}

/** Picks a language by its tag in a `LanguageSelect` (a combobox with a searchable list). */
export async function chooseLanguage(page: Page, combobox: Locator, tag: string) {
  await combobox.click()
  await page.getByPlaceholder('Search languages').fill(tag)
  await page.getByRole('option', { name: new RegExp(` ${tag.replace(/[.*+?^${}()|[\]\\-]/g, '\\$&')}$`) }).click()
}

/**
 * Adds the fixture book (or `book`) from the Library ("Add book", the import sheet) and returns
 * the new book's slug once its Translate screen is open.
 */
export async function importBook(
  page: Page,
  { target = 'pt-BR', preset = 'Quick', book = BOOK }: { target?: string; preset?: 'Quick' | 'Careful'; book?: string } = {},
) {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Library', level: 1 })).toBeVisible()
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: 'Add book' }).first().click()
  await (await chooser).setFiles(book)
  const sheet = page.getByRole('dialog', { name: 'Add a book' })
  await expect(sheet.getByText(basename(book))).toBeVisible()
  await chooseLanguage(page, sheet.getByRole('combobox', { name: 'Translate into' }), target)
  await sheet.getByRole('radio', { name: new RegExp(`^${preset}`) }).click()
  await sheet.getByRole('button', { name: 'Add to library' }).click()
  await page.waitForURL(/\/books\/[^/]+$/)
  await expect(page.getByRole('heading', { name: 'Translate', level: 1 })).toBeVisible()
  return decodeURIComponent(new URL(page.url()).pathname.split('/')[2])
}

/** Starts the translation on the Translate screen and waits until every paragraph is translated. */
export async function translate(page: Page, slug: string) {
  if (!new URL(page.url()).pathname.endsWith(`/books/${slug}`)) await page.goto(`/books/${slug}`)
  await page.getByRole('button', { name: /^(Start|Continue) translation$/ }).click()
  await expectTranslated(page)
}

/** The Translate screen says the whole book is translated. */
export async function expectTranslated(page: Page) {
  const progress = page.getByRole('region', { name: 'Progress' })
  await expect(progress.getByRole('region', { name: 'Translated' })).toBeVisible()
  await expect(progress.getByRole('progressbar', { name: 'Book translated' })).toHaveAttribute('aria-valuenow', '100')
  await expect(page.getByTestId('run-status')).toHaveText('Translated')
}

/** A paragraph of the Review list: the `n`th (from 1) of a chapter. */
export function paragraph(page: Page, chapter: string, n: number): Locator {
  return page.getByRole('region', { name: chapter, exact: true }).getByRole('article', { name: `Paragraph ${n}`, exact: true })
}

/** The toasts. */
export function toasts(page: Page): Locator {
  return page.getByRole('region', { name: /^Notifications/ })
}

/** Opens a book screen from the sidebar. */
export async function openSection(page: Page, name: 'Translate' | 'Review' | 'Preview' | 'Export') {
  await page.getByRole('group', { name: 'This book' }).getByRole('link', { name, exact: true }).click()
}

/** Runs axe (WCAG 2 A/AA) on the page as it is and returns its serious and critical violations. */
export async function axeScan(page: Page, name: string): Promise<string[]> {
  // Let entrance transitions settle: half-faded text would be measured at the wrong contrast.
  await page.waitForTimeout(400)
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  return results.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${name}: ${v.id} (${v.impact}): ${v.nodes.map((n) => `${n.target.join(' ')} ${n.failureSummary ?? ''}`).join(' | ')}`)
}
