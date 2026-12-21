import { readFileSync } from 'node:fs'
import { expect, expectTranslated, EXPORT_STEM, importBook, paragraph, test, toasts } from './helpers'

// The main server's fake engine answers the analysis with two names and the LLM review with
// every block's translation plus " (revisto)" (playwright.config.ts).
test('analyze, translate with the Careful preset, see findings and corrections, export bilingual', async ({ page }) => {
  const slug = await importBook(page, { preset: 'Quick' })

  // Book settings: the Careful preset turns the analysis and the review on.
  await page.getByRole('button', { name: 'Book settings' }).click()
  const sheet = page.getByRole('dialog', { name: 'Book settings' })
  await sheet.getByRole('combobox', { name: 'Preset' }).click()
  await page.getByRole('option', { name: 'Careful' }).click()
  await sheet.getByRole('button', { name: 'Apply preset' }).click()
  await expect(sheet.getByRole('switch', { name: 'Analyze the book first' })).toBeChecked()
  await expect(sheet.getByRole('switch', { name: 'Check the translation' })).toBeChecked()
  await expect(sheet.getByRole('switch', { name: 'Let the engine correct its translation' })).toBeChecked()
  await sheet.getByRole('combobox', { name: 'Paragraphs to send' }).click()
  await page.getByRole('option', { name: 'All of them (more requests)' }).click()
  await sheet.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(sheet.getByText('All changes saved')).toBeVisible()
  await sheet.getByRole('button', { name: 'Close' }).first().click()
  await expect(sheet).toBeHidden()

  // The Glossary and style card: run the analysis now, for new glossary entries and style notes.
  const card = page.getByRole('region', { name: 'Glossary and style' })
  await expect(card.getByTestId('analysis-status')).toContainText('It runs on its own before the first translation.')
  await card.getByRole('button', { name: 'Run analysis' }).click()
  await expect(toasts(page).getByText('Analysis done: 2 new glossary entries')).toBeVisible()
  await expect(card.getByTestId('analysis-status')).toContainText('2 terms (2 from the analysis) · With style notes · Analyzed')

  // Its sheet shows them.
  await card.getByRole('button', { name: 'Edit glossary' }).click()
  const glossary = page.getByRole('dialog', { name: 'Glossary and style' })
  await expect(glossary.getByRole('textbox', { name: 'Term 1' })).toHaveValue('Fox')
  await expect(glossary.getByRole('textbox', { name: 'Translation 1' })).toHaveValue('Raposa')
  await expect(glossary.getByText('From the analysis · name')).toHaveCount(2)
  await expect(glossary.getByRole('textbox', { name: 'Style notes' })).toHaveValue('Plain, lively fable prose for young readers.')
  await expect(glossary.getByText(/^Analyzed /)).toBeVisible()
  await glossary.getByRole('button', { name: 'Close' }).first().click()
  await expect(glossary).toBeHidden()

  // Translate: the review runs after the translation and corrects every paragraph.
  await page.getByRole('button', { name: 'Start translation' }).click()
  await expectTranslated(page)
  const quality = page.getByRole('region', { name: 'Quality' })
  await expect(quality.getByRole('status')).toHaveText(/^Checks: \d+ findings? in \d+ blocks?; the engine corrected \d+ blocks?\.$/)
  await expect(quality).toContainText(/Glossary \d+/)

  // Review: the paragraphs the review corrected, with the change.
  await quality.getByRole('link', { name: 'Review them' }).click()
  await expect(page).toHaveURL(new RegExp(`/books/${slug}/review$`))
  const show = page.getByRole('radiogroup', { name: 'Show' })
  await show.getByRole('radio', { name: 'Corrected' }).click()
  const corrected = paragraph(page, 'I. The Fox and the Grapes', 2)
  await expect(corrected).toContainText('(revisto)')
  await expect(corrected).toContainText('Corrected')
  await corrected.click()
  await expect(corrected.getByText('Corrected by the review')).toBeVisible()
  // The changes show at once (the checks still flag the fake translation); they can be hidden.
  await expect(corrected.getByRole('insertion')).toContainText('(revisto)')
  await expect(corrected.getByRole('button', { name: 'Hide changes' })).toHaveAttribute('aria-pressed', 'true')
  await corrected.getByRole('button', { name: 'Hide changes' }).click()
  await expect(corrected.getByRole('insertion')).toHaveCount(0)
  await corrected.getByRole('button', { name: 'Show changes' }).click()
  await expect(corrected.getByRole('insertion')).toContainText('(revisto)')

  // The fake translations keep the English "Fox": the glossary check flags them, and the
  // finding shows on the paragraph.
  await show.getByRole('radio', { name: /^Needs attention/ }).click()
  const flagged = paragraph(page, 'I. The Fox and the Grapes', 1)
  await expect(flagged).toContainText('Glossary')
  await flagged.click()
  await expect(flagged).toContainText(/Fox.*Raposa/)
  await expect(flagged.getByRole('button', { name: 'Mark as fine' })).toBeVisible()

  // Export: the bilingual EPUB keeps the original and adds the translation.
  await page.goto(`/books/${slug}/export`)
  await page
    .getByRole('radiogroup', { name: 'Format' })
    .getByRole('radio', { name: /^Bilingual EPUB/ })
    .click()
  await page
    .getByRole('radiogroup', { name: 'Reading on' })
    .getByRole('radio', { name: /^Any reading app/ })
    .click()
  await page.getByRole('button', { name: 'Export Bilingual EPUB' }).click()
  const report = page.getByRole('region', { name: 'Export report' })
  await expect(report).toContainText(`${EXPORT_STEM}.bilingual.epub`)
  const downloading = page.waitForEvent('download')
  await report.getByRole('link', { name: 'Download' }).click()
  const download = await downloading
  expect(download.suggestedFilename()).toBe(`${EXPORT_STEM}.bilingual.epub`)
  expect(
    readFileSync(await download.path())
      .subarray(0, 2)
      .toString(),
  ).toBe('PK')
})
