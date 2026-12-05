import { expect, importBook, test } from './helpers'

test('preview renders the original book with foliate-js', async ({ page }) => {
  const slug = await importBook(page, 'pt-BR')
  await page.goto(`/projects/${slug}/preview`)

  const reader = page.getByRole('region', { name: 'Original book' })
  await expect(reader).toBeVisible()
  await expect(page.locator('foliate-paginator')).toBeAttached()

  // Chapter navigation comes from the book's table of contents.
  await page.getByLabel('Chapter').selectOption({ label: 'I. The Fox and the Grapes' })

  // foliate-js renders each section in a blob: frame inside its shadow DOM.
  await expect
    .poll(async () => {
      for (const frame of page.frames()) {
        if (!frame.url().startsWith('blob:')) continue
        const text = await frame
          .locator('body')
          .textContent()
          .catch(() => '')
        if (text?.includes('A hungry Fox saw some fine bunches of grapes')) return true
      }
      return false
    })
    .toBe(true)

  await page.getByRole('button', { name: /larger text/ }).click()
  await expect(page.getByText('110%')).toBeVisible()
})

test('preview offers to build an export when there is none', async ({ page }) => {
  const slug = await importBook(page, 'pt-BR')
  await page.goto(`/projects/${slug}/preview`)
  await page.getByLabel('Latest export').check()
  await expect(page.getByText('There is no export yet')).toBeVisible()
  await page.getByRole('button', { name: 'Build an export' }).click()
  await expect(page.getByRole('region', { name: 'Translated book' })).toBeVisible()
})
