import { readFileSync } from 'node:fs'
import { BOOK, expect, importBook, runToCompletion, test } from './helpers'

test('import, configure, run to 100% and review the translation', async ({ page }) => {
  const slug = await importBook(page, 'de')

  // Configure: target pt-BR, preset "fast".
  await page.getByLabel('Translate into').fill('pt-BR')
  await page.getByLabel('Preset', { exact: true }).selectOption('fast')
  await page.getByRole('button', { name: 'Apply preset' }).click()
  await page.getByRole('button', { name: 'Save settings' }).click()
  await expect(page.getByText('Settings saved.')).toBeVisible()
  await expect(page.getByText('All changes saved.')).toBeVisible()

  await runToCompletion(page, slug)

  // Review shows the fake engine's prefixed translations.
  await page.getByRole('link', { name: 'Review' }).first().click()
  await expect(page.getByRole('heading', { name: 'Review', level: 1 })).toBeVisible()
  await page.getByRole('button', { name: /The Fox and the Grapes/ }).click()
  const rows = page.locator('tr[data-block]')
  await expect(rows.first()).toBeVisible()
  await expect(rows.first().locator('td.target')).toContainText('[pt-BR] ')
  await expect(rows.first().getByText('Translated')).toBeVisible()
})

test('edit one block, export the EPUB and download it', async ({ page }) => {
  const slug = await importBook(page, 'pt-BR')
  await runToCompletion(page, slug)

  await page.goto(`/projects/${slug}/review`)
  await page.getByRole('button', { name: /The Fox and the Grapes/ }).click()
  const row = page.locator('tr[data-block]').nth(1)
  await row.getByRole('button', { name: 'Edit' }).click()
  const editor = row.getByRole('textbox')
  await expect(editor).toBeFocused()
  // Replace the text but keep the chips: select all text and type over it is not possible
  // without losing chips, so append a word at the end.
  await page.keyboard.press('End')
  await page.keyboard.type(' (revisado)')
  await page.keyboard.press('Control+Enter')
  await expect(row.getByText('Edited', { exact: true })).toBeVisible()
  await expect(row.locator('td.target')).toContainText('(revisado)')

  await page.getByRole('link', { name: 'Export' }).first().click()
  await page.getByRole('button', { name: 'Build export' }).click()
  const report = page.getByRole('region').filter({ has: page.getByRole('heading', { name: /\.epub$/ }) })
  await expect(page.getByText('Edited by you')).toBeVisible()
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('link', { name: 'Download', exact: true }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toMatch(/\.epub$/)
  const path = await download.path()
  const bytes = readFileSync(path)
  expect(bytes.subarray(0, 2).toString()).toBe('PK')
  expect(bytes.length).toBeGreaterThan(1000)
  expect(BOOK).toBeTruthy()
  void report
})
