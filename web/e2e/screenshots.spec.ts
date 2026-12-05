import { join } from 'node:path'
import { expect, importBook, runToCompletion, test } from './helpers'

// Screenshots of every screen in light and dark (Definition of Done of E06). Opt-in:
// OBT_E2E_SCREENSHOTS=<dir> pnpm test:e2e screenshots
const DIR = process.env.OBT_E2E_SCREENSHOTS

test.skip(!DIR, 'set OBT_E2E_SCREENSHOTS=<dir> to capture screenshots')

test('capture every screen in light and dark', async ({ page }) => {
  test.setTimeout(120_000)
  const slug = await importBook(page, 'pt-BR')
  await runToCompletion(page, slug)
  // One edited block, so Review shows every kind of badge.
  await page.goto(`/projects/${slug}/review`)
  await page.getByRole('button', { name: /The Fox and the Grapes/ }).click()
  const row = page.locator('tr[data-block]').nth(2)
  await row.getByRole('button', { name: 'Edit' }).click()
  await page.keyboard.press('End')
  await page.keyboard.type(' (revisado)')
  await page.keyboard.press('Control+Enter')
  await expect(row.getByText('Edited', { exact: true })).toBeVisible()

  const screens: [string, string, () => Promise<void>][] = [
    ['library', '/', async () => {}],
    ['configure', `/projects/${slug}/configure`, async () => {}],
    ['run', `/projects/${slug}/run`, async () => {}],
    [
      'review',
      `/projects/${slug}/review`,
      async () => {
        await page.getByRole('button', { name: /The Fox and the Grapes/ }).click()
        await page.locator('tr[data-block]').nth(1).getByRole('button', { name: 'Edit' }).click()
      },
    ],
    [
      'preview',
      `/projects/${slug}/preview`,
      async () => {
        await page.getByLabel('Chapter').selectOption({ label: 'I. The Fox and the Grapes' })
        await page.waitForTimeout(800)
      },
    ],
    [
      'export',
      `/projects/${slug}/export`,
      async () => {
        await page.getByRole('button', { name: 'Build export' }).click()
        await expect(page.getByText('Edited by you')).toBeVisible()
      },
    ],
  ]
  for (const scheme of ['light', 'dark'] as const) {
    await page.emulateMedia({ colorScheme: scheme })
    for (const [name, url, prepare] of screens) {
      await page.goto(url)
      await page.waitForLoadState('networkidle')
      await prepare()
      await page.waitForTimeout(300)
      await page.screenshot({ path: join(DIR!, `${name}-${scheme}.png`) })
    }
  }
})
