import { join } from 'node:path'
import { THEME_NAME, expect, importBook, paragraph, test, translate, type Theme } from './helpers'

// Screenshots of every screen in Graphite and Paper (Definition of Done of E13). Opt-in:
// OBT_E2E_SCREENSHOTS=<dir> pnpm exec playwright test --project=main screenshots
const DIR = process.env.OBT_E2E_SCREENSHOTS

test.skip(!DIR, 'set OBT_E2E_SCREENSHOTS=<dir> to capture screenshots')

test('capture every screen in both themes', async ({ page }) => {
  test.setTimeout(180_000)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const slug = await importBook(page, { preset: 'Careful' })
  await translate(page, slug)
  // One edited paragraph, so Review shows every kind of tag.
  await page.goto(`/books/${slug}/review`)
  const edited = paragraph(page, 'I. The Fox and the Grapes', 4)
  await edited.click()
  await edited.getByRole('button', { name: /^Edit/ }).click()
  await page.keyboard.press('End')
  await page.keyboard.type(' (revisado)')
  await page.keyboard.press('ControlOrMeta+Enter')
  await expect(edited.getByText('Edited by you')).toBeVisible()
  await page.goto(`/books/${slug}/export`)
  await page
    .getByRole('radiogroup', { name: 'Reading on' })
    .getByRole('radio', { name: /^Kindle/ })
    .click()
  await page.getByRole('button', { name: 'Export for Kindle' }).click()
  await expect(page.getByRole('region', { name: 'Export report' })).toBeVisible()

  const screens: [string, string, () => Promise<void>][] = [
    ['library', '/', async () => {}],
    ['translate', `/books/${slug}`, async () => {}],
    [
      'book-settings',
      `/books/${slug}`,
      async () => {
        await page.getByRole('button', { name: 'Book settings' }).click()
        await expect(page.getByRole('dialog', { name: 'Book settings' }).getByText('All changes saved')).toBeVisible()
      },
    ],
    [
      'review',
      `/books/${slug}/review`,
      async () => {
        const row = paragraph(page, 'I. The Fox and the Grapes', 2)
        await row.click()
        await expect(row.getByRole('button', { name: 'Show changes' })).toBeVisible()
      },
    ],
    [
      'review-editing',
      `/books/${slug}/review`,
      async () => {
        const row = paragraph(page, 'I. The Fox and the Grapes', 3)
        await row.click()
        await row.getByRole('button', { name: /^Edit/ }).click()
      },
    ],
    ['preview', `/books/${slug}/preview`, async () => expect(page.getByTestId('reader-page')).toHaveText(/^Page \d+ of \d+$/)],
    [
      'preview-side-by-side',
      `/books/${slug}/preview`,
      async () => {
        await page.getByRole('radiogroup', { name: 'Version' }).getByRole('radio', { name: 'Side by side' }).click()
        await expect(page.getByTestId('reader-page')).toHaveText(/^Paragraph \d+ of \d+$/)
      },
    ],
    ['export', `/books/${slug}/export`, async () => expect(page.getByRole('list', { name: 'Earlier exports' })).toBeVisible()],
    [
      'settings',
      '/',
      async () => {
        await page.getByRole('button', { name: 'Settings' }).click()
        await page.getByRole('dialog', { name: 'Settings' }).getByRole('button', { name: 'Engines' }).click()
        await page
          .getByRole('dialog', { name: 'Settings' })
          .getByRole('button', { name: /^Anthropic API/ })
          .click()
      },
    ],
  ]
  for (const theme of ['dark', 'light'] as Theme[]) {
    await page.evaluate((mode) => {
      localStorage.setItem('obt.appearance', JSON.stringify({ state: { theme: mode, accent: 'violet', scale: 'medium', reduceMotion: false }, version: 1 }))
    }, theme)
    for (const [name, url, prepare] of screens) {
      await page.goto(url)
      await page.waitForLoadState('networkidle')
      await prepare()
      await page.waitForTimeout(600)
      await page.screenshot({ path: join(DIR!, `${name}-${THEME_NAME[theme].toLowerCase()}.png`) })
    }
  }
})
