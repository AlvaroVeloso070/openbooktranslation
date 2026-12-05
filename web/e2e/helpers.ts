import { expect, test as base, type Page } from '@playwright/test'
import { join } from 'node:path'

/** The fixture book (built by global-setup.ts). */
export const BOOK = join(process.env.OBT_E2E_TMP ?? '', 'books', 'Three Fables.epub')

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

/** Imports the fixture book from the Library and returns the new project's slug. */
export async function importBook(page: Page, target = 'de'): Promise<string> {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Library', level: 1 })).toBeVisible()
  await page.getByLabel('Translate into').fill(target)
  await page.getByLabel('Book file', { exact: true }).setInputFiles(BOOK)
  await page.waitForURL(/\/projects\/[^/]+\/configure$/)
  const slug = new URL(page.url()).pathname.split('/')[2]
  await expect(page.getByRole('heading', { name: 'Configure', level: 1 })).toBeVisible()
  return slug
}

/** Starts a run from the Run screen and waits until every block is translated. */
export async function runToCompletion(page: Page, slug: string) {
  await page.goto(`/projects/${slug}/run`)
  await page.getByRole('button', { name: /Start/ }).click()
  await expect(page.getByRole('progressbar').first()).toHaveAttribute('aria-valuenow', '100')
  await expect(page.getByRole('heading', { name: 'Every block is translated' })).toBeVisible()
}
