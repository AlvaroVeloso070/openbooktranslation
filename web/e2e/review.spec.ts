import type { Page } from '@playwright/test'
import { expect, importBook, LONG_BOOK, paragraph, test, toasts, translate } from './helpers'

// The main server's fake engine (playwright.config.ts) translates "x" as "[pt-BR] x"; with the
// Careful preset the analysis adds "Fox" → "Raposa" to the glossary (which the fake translations
// then miss) and the review pass appends " (revisto)" to the paragraphs the checks flagged.
const FOX = 'I. The Fox and the Grapes'

async function reviewTranslatedBook(page: Page) {
  const slug = await importBook(page, { preset: 'Careful' })
  await translate(page, slug)
  await page.goto(`/books/${slug}/review`)
  await expect(paragraph(page, FOX, 1)).toBeVisible()
  return slug
}

const footer = (page: Page) => page.getByRole('status').filter({ hasText: /paragraphs/ })

test('filters and search narrow the list', async ({ page }) => {
  await reviewTranslatedBook(page)
  const show = page.getByRole('radiogroup', { name: 'Show' })
  await expect(footer(page)).toHaveText(/^25 paragraphs · \d+ need attention$/)
  const attention = Number((await footer(page).textContent())!.match(/(\d+) need attention/)![1])
  expect(attention).toBeGreaterThan(0)

  // Needs attention: only flagged paragraphs (the plain headings are left out).
  await show.getByRole('radio', { name: /^Needs attention/ }).click()
  await expect(footer(page)).toHaveText(new RegExp(`^Showing ${attention} of 25 paragraphs`))
  await expect(page.getByRole('article')).toHaveCount(attention)
  await expect(page.getByRole('region', { name: 'II. The Tortoise and the Hare' }).getByRole('article', { name: 'Paragraph 1', exact: true })).toHaveCount(0)
  await expect(paragraph(page, FOX, 1)).toContainText('Glossary')

  // Corrected: the paragraphs the review pass changed.
  await show.getByRole('radio', { name: 'Corrected' }).click()
  await expect(footer(page)).toHaveText(/^Showing \d+ of 25 paragraphs/)
  for (const row of await page.getByRole('article').all()) await expect(row).toContainText('(revisto)')

  // Edited: nothing yet.
  await show.getByRole('radio', { name: /^Edited/ }).click()
  await expect(page.getByText('No edits yet')).toBeVisible()
  await expect(page.getByRole('article')).toHaveCount(0)

  // Search looks in the original and the translation.
  await show.getByRole('radio', { name: 'All' }).click()
  await page.getByRole('searchbox', { name: 'Search the text' }).fill('Tortoise kept going')
  await expect(page.getByRole('article')).toHaveCount(1)
  await expect(footer(page)).toHaveText(/^Showing 1 of 25 paragraphs/)
  await page.getByRole('button', { name: 'Clear the search' }).click()
  await expect(footer(page)).toHaveText(/^25 paragraphs/)

  // The chapter rail jumps to a chapter and counts what needs attention in it.
  const rail = page.getByRole('navigation', { name: 'Chapters' })
  await expect(rail.getByRole('button', { name: /The Fox and the Grapes/ })).toContainText(/\d+ need attention/)
  await rail.getByRole('button', { name: /The Boy Who Cried Wolf/ }).click()
  await expect(paragraph(page, 'III. The Boy Who Cried Wolf', 1)).toBeInViewport()
})

test('the chapter rail lands on a chapter past hundreds of paragraphs', async ({ page }) => {
  // 250 paragraphs per fable, of one to eight sentences: more than a page (200) per chapter, and
  // rows whose real heights differ from the room kept for them.
  const slug = await importBook(page, { book: LONG_BOOK })
  await translate(page, slug)
  await page.goto(`/books/${slug}/review`)
  await expect(paragraph(page, FOX, 1)).toBeVisible()
  const rail = page.getByRole('navigation', { name: 'Chapters' })
  const list = page.getByTestId('review-list')

  for (const chapter of ['III. The Boy Who Cried Wolf', 'II. The Tortoise and the Hare', FOX, 'III. The Boy Who Cried Wolf']) {
    const pick = rail.getByRole('button', { name: new RegExp(chapter.split('. ')[1]) })
    await pick.click()
    // Pages load above the chapter and rows take their real height; give it all time to settle.
    await page.waitForTimeout(2500)
    const heading = paragraph(page, chapter, 1)
    await expect(heading).toBeInViewport()
    await expect(heading).toContainText(chapter)
    // At the top of the list (under the sticky column titles), not merely somewhere on screen.
    const top = (await heading.boundingBox())!.y - (await list.boundingBox())!.y
    expect(top).toBeGreaterThan(0)
    expect(top).toBeLessThan(150)
    await expect(pick).toHaveAttribute('aria-current', 'location')
  }
})

test('edit a paragraph with formatting chips, save, and undo', async ({ page }) => {
  await reviewTranslatedBook(page)
  // "Those grapes are <em>sour</em> anyway…": the emphasis is a pair of chips in the editor.
  const row = paragraph(page, FOX, 3)
  await row.click()
  await row.getByRole('button', { name: /^Edit/ }).click()
  const editor = row.getByRole('textbox', { name: 'Translation' })
  await expect(editor).toBeFocused()

  // Typing over everything drops the chips: saving waits until they are back.
  await page.keyboard.press('ControlOrMeta+A')
  await page.keyboard.type('Por fim ela foi embora, dizendo: “Essas uvas estão ')
  const save = row.getByRole('button', { name: /^Save/ })
  await expect(row.getByText('Missing formatting. Click to put it back at the cursor:')).toBeVisible()
  await expect(save).toBeDisabled()
  await row.getByRole('button', { name: 'Insert start of em' }).click()
  await page.keyboard.type('verdes')
  await row.getByRole('button', { name: 'Insert end of em' }).click()
  await page.keyboard.type(' mesmo.”')
  await expect(row.getByText(/^Missing formatting/)).toBeHidden()
  await expect(save).toBeEnabled()
  await save.click()

  await expect(toasts(page).getByText('Edit saved')).toBeVisible()
  await expect(editor).toBeHidden()
  await expect(row).toContainText('Essas uvas estão verdes mesmo.”')
  await expect(row.getByRole('emphasis').filter({ hasText: 'verdes' })).toBeVisible()
  await expect(row.getByText('Edited by you')).toBeVisible()
  await expect(page.getByRole('radiogroup', { name: 'Show' }).getByRole('radio', { name: /^Edited/ })).toContainText('1')

  // Undo puts the earlier translation back.
  await toasts(page).getByRole('button', { name: 'Undo' }).click()
  await expect(toasts(page).getByText('Put the earlier translation back.')).toBeVisible()
  await expect(row).toContainText('[pt-BR] At last she walked away')
  await expect(row).not.toContainText('verdes')
})

test('edit with the keyboard only: Enter edits, Ctrl+Enter saves, Escape cancels', async ({ page }) => {
  await reviewTranslatedBook(page)
  // J selects the first paragraph, and moves down from there.
  await page.getByTestId('review-list').focus()
  await page.keyboard.press('j')
  await page.keyboard.press('j')
  const row = paragraph(page, 'Three Fables of Aesop', 2)
  await expect(row).toHaveAttribute('aria-current', 'true')

  await page.keyboard.press('Enter')
  const editor = row.getByRole('textbox', { name: 'Translation' })
  await expect(editor).toBeFocused()
  await page.keyboard.press('End')
  await page.keyboard.type(' Nada mais.')
  await page.keyboard.press('Escape')
  await expect(editor).toBeHidden()
  await expect(row).not.toContainText('Nada mais.')

  await page.keyboard.press('Enter')
  await expect(editor).toBeFocused()
  await page.keyboard.press('End')
  await page.keyboard.type(' Nada mais.')
  await page.keyboard.press('ControlOrMeta+Enter')
  await expect(toasts(page).getByText('Edit saved')).toBeVisible()
  await expect(row).toContainText('Nada mais.')
  await expect(row.getByText('Edited by you')).toBeVisible()
})

test('mark a finding as fine, and undo', async ({ page }) => {
  await reviewTranslatedBook(page)
  const before = Number((await footer(page).textContent())!.match(/(\d+) need attention/)![1])
  const row = paragraph(page, FOX, 1)
  await expect(row).toContainText('Glossary')
  await row.click()
  await expect(row).toContainText('Fox')
  await row.getByRole('button', { name: 'Mark as fine' }).click()

  await expect(toasts(page).getByText('Marked “Glossary” as fine')).toBeVisible()
  await expect(row.getByText('Glossary marked as fine')).toBeVisible()
  await expect(row.getByRole('button', { name: 'Mark as fine' })).toHaveCount(0)
  await expect(footer(page)).toHaveText(new RegExp(`· ${before - 1} need attention$`))

  await row.getByRole('button', { name: 'Undo' }).click()
  await expect(row.getByRole('button', { name: 'Mark as fine' })).toBeVisible()
  await expect(row.getByText('Glossary marked as fine')).toBeHidden()
  await expect(footer(page)).toHaveText(new RegExp(`· ${before} need attention$`))
})

test('retranslate a paragraph with a note for the engine', async ({ page }) => {
  await reviewTranslatedBook(page)
  const row = paragraph(page, 'II. The Tortoise and the Hare', 2)
  await expect(row).toContainText('(revisto)')
  await row.click()
  await row.getByRole('button', { name: /^Retranslate/ }).click()
  const form = page.getByRole('form', { name: 'Retranslate' })
  await form.getByRole('textbox', { name: 'Note for the engine' }).fill('Keep the dialogue informal.')

  const sent = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/retranslate'))
  await form.getByRole('button', { name: 'Retranslate' }).click()
  expect((await sent).postDataJSON()).toMatchObject({ note: 'Keep the dialogue informal.', force: false })

  // The fake engine translates again without the review's suffix.
  await expect(toasts(page).getByText('Translated again')).toBeVisible()
  await expect(row).toContainText('[pt-BR] The Hare laughed at the Tortoise')
  await expect(row).not.toContainText('(revisto)')

  // An edited paragraph asks before its edit is replaced, then forces it.
  await row.getByRole('button', { name: /^Edit/ }).click()
  await page.keyboard.press('End')
  await page.keyboard.type(' Fim.')
  await page.keyboard.press('ControlOrMeta+Enter')
  await expect(row.getByText('Edited by you')).toBeVisible()
  await row.getByRole('button', { name: /^Retranslate/ }).click()
  await expect(form.getByText('This replaces your edit.')).toBeVisible()
  const forced = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/retranslate'))
  await form.getByRole('button', { name: 'Replace my edit' }).click()
  expect((await forced).postDataJSON()).toMatchObject({ force: true })
  await expect(row).not.toContainText('Fim.')
})
