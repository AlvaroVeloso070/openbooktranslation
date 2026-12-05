import AxeBuilder from '@axe-core/playwright'
import type { Page } from '@playwright/test'
import { expect, importBook, runToCompletion, test } from './helpers'

async function scan(page: Page, name: string) {
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  const serious = results.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${name}: ${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)
  expect(serious, `${name} has no serious or critical accessibility violations`).toEqual([])
}

for (const scheme of ['light', 'dark'] as const) {
  test(`every screen passes axe (${scheme})`, async ({ page }) => {
    test.setTimeout(90_000)
    await page.emulateMedia({ colorScheme: scheme })
    const slug = await importBook(page, 'pt-BR')
    await scan(page, 'configure')
    await runToCompletion(page, slug)
    await scan(page, 'run')

    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'Books' })).toBeVisible()
    await expect(page.locator('.shelf li').first()).toBeVisible()
    await scan(page, 'library')

    await page.goto(`/projects/${slug}/review`)
    await expect(page.locator('tr[data-block]').first()).toBeVisible()
    await scan(page, 'review')
    await page.locator('tr[data-block]').first().getByRole('button', { name: 'Edit' }).click()
    await scan(page, 'review (editing)')

    await page.goto(`/projects/${slug}/preview`)
    await expect(page.locator('foliate-paginator')).toBeAttached()
    await scan(page, 'preview')

    await page.goto(`/projects/${slug}/export`)
    await page.getByRole('button', { name: 'Build export' }).click()
    await expect(page.getByText('Edited by you')).toBeVisible()
    await scan(page, 'export')
  })
}
