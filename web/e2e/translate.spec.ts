import { readFileSync } from 'node:fs'
import { chooseLanguage, expect, expectTranslated, EXPORT_STEM, importBook, openSection, paragraph, test, toasts } from './helpers'

test('import, change the book settings, translate to 100%, review and export the EPUB', async ({ page }) => {
  const slug = await importBook(page, { target: 'de' })
  await expect(page.getByRole('main').getByText('English → German')).toBeVisible()
  await expect(page.getByRole('progressbar', { name: 'Book translated' })).toHaveAttribute('aria-valuenow', '0')

  // Book settings: translate into Brazilian Portuguese instead, with the Quick preset.
  await page.getByRole('button', { name: 'Book settings' }).click()
  const sheet = page.getByRole('dialog', { name: 'Book settings' })
  await chooseLanguage(page, sheet.getByRole('combobox', { name: 'Translate into' }), 'pt-BR')
  await sheet.getByRole('combobox', { name: 'Preset' }).click()
  await page.getByRole('option', { name: 'Quick' }).click()
  await sheet.getByRole('button', { name: 'Apply preset' }).click()
  await expect(sheet.getByText('Unsaved changes')).toBeVisible()
  await sheet.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(toasts(page).getByText('Book settings saved')).toBeVisible()
  await expect(sheet.getByText('All changes saved')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(sheet).toBeHidden()
  await expect(page.getByRole('main').getByText('English → Brazilian Portuguese')).toBeVisible()

  // Translate: the progress, the chapters and the activity follow the run to the end.
  await page.getByRole('button', { name: 'Start translation' }).click()
  await expectTranslated(page)
  await expect(page.getByTestId('run-count')).toHaveText('25 of 25 paragraphs')
  const chapters = page.getByRole('region', { name: 'Chapters' })
  for (const bar of await chapters.getByRole('progressbar').all()) await expect(bar).toHaveAttribute('aria-valuenow', '100')
  await expect(page.getByRole('list', { name: 'Activity' }).getByText('Translation finished')).toBeVisible()

  // Review shows the fake engine's translations ("[pt-BR] " + the original).
  await page.getByRole('region', { name: 'Translated' }).getByRole('link', { name: 'Review', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`/books/${slug}/review$`))
  await expect(paragraph(page, 'I. The Fox and the Grapes', 2)).toContainText('[pt-BR] A hungry Fox saw some fine bunches of grapes')
  await expect(page.getByRole('status').filter({ hasText: '25 paragraphs' })).toBeVisible()

  // Export an EPUB for any reading app and download it.
  await openSection(page, 'Export')
  await expect(page.getByText('The whole book is translated.')).toBeVisible()
  await page.getByRole('radiogroup', { name: 'Format' }).getByRole('radio', { name: /^EPUB/ }).click()
  await page
    .getByRole('radiogroup', { name: 'Reading on' })
    .getByRole('radio', { name: /^Any reading app/ })
    .click()
  await page.getByRole('button', { name: 'Export EPUB' }).click()
  const report = page.getByRole('region', { name: 'Export report' })
  await expect(report).toContainText(`${EXPORT_STEM}.epub`)
  await expect(report).toContainText('25 of 25')
  const downloading = page.waitForEvent('download')
  await report.getByRole('link', { name: 'Download' }).click()
  const download = await downloading
  expect(download.suggestedFilename()).toBe(`${EXPORT_STEM}.epub`)
  const bytes = readFileSync(await download.path())
  expect(bytes.subarray(0, 2).toString()).toBe('PK')
  expect(bytes.length).toBeGreaterThan(1000)
})
