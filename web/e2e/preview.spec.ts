import type { Page } from '@playwright/test'
import { expect, importBook, test, toasts, translate } from './helpers'

/** Whether a section frame of foliate's paginator (a `blob:` document in its shadow DOM) shows `text`. */
async function frameShows(page: Page, text: string): Promise<boolean> {
  for (const frame of page.frames()) {
    if (!frame.url().startsWith('blob:')) continue
    const body = await frame
      .locator('body')
      .textContent()
      .catch(() => '')
    if (body?.includes(text)) return true
  }
  return false
}

test('preview renders the original book with foliate-js', async ({ page }) => {
  const slug = await importBook(page)
  await page.goto(`/books/${slug}/preview`)

  // No export yet: the reader opens on the original.
  const version = page.getByRole('radiogroup', { name: 'Version' })
  await expect(version.getByRole('radio', { name: /^Original/ })).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByRole('region', { name: 'Original book' })).toBeVisible()
  await expect(page.locator('foliate-paginator')).toBeAttached()
  await expect(page.getByTestId('reader-page')).toHaveText(/^Page \d+ of \d+$/)

  // The contents come from the book's table of contents.
  await page.getByRole('button', { name: 'Contents' }).click()
  const contents = page.getByRole('navigation', { name: 'Contents' })
  await contents.getByRole('button', { name: /^II\. The Tortoise and the Hare/ }).click()
  await expect(contents).toBeHidden()
  await expect(page.getByTestId('reader-chapter')).toHaveText('II. The Tortoise and the Hare')
  await expect.poll(() => frameShows(page, 'The Hare laughed at the Tortoise')).toBe(true)

  // The keyboard turns pages: T opens the contents, the arrows move through the book.
  await page.keyboard.press('t')
  await expect(contents).toBeVisible()
  await contents.getByRole('button', { name: /^I\. The Fox and the Grapes/ }).click()
  await expect(contents).toBeHidden()
  await expect(page.getByTestId('reader-chapter')).toHaveText('I. The Fox and the Grapes')
  await expect.poll(() => frameShows(page, 'A hungry Fox saw some fine bunches of grapes')).toBe(true)
  const pageNumber = page.getByTestId('reader-page')
  const first = (await pageNumber.textContent())!
  await page.keyboard.press('ArrowRight')
  await expect(pageNumber).not.toHaveText(first)
  await page.keyboard.press('ArrowLeft')
  await expect(pageNumber).toHaveText(first)

  // Text settings: the size slider moves with the keyboard and is remembered.
  await page.getByRole('button', { name: 'Text and layout' }).click()
  const size = page.getByRole('slider', { name: 'Text size' })
  await size.focus()
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('dialog').getByText('110%')).toBeVisible()
  await page.keyboard.press('Escape')
  await page.reload()
  await page.getByRole('button', { name: 'Text and layout' }).click()
  await expect(page.getByRole('slider', { name: 'Text size' })).toHaveAttribute('aria-valuenow', '110')
})

test('preview offers to build an export when there is none, then reads it', async ({ page }) => {
  const slug = await importBook(page)
  await translate(page, slug)
  await page.goto(`/books/${slug}/preview`)
  await page
    .getByRole('radiogroup', { name: 'Version' })
    .getByRole('radio', { name: /^Translation/ })
    .click()
  await expect(page.getByText('There is no export to read yet')).toBeVisible()
  await page.getByRole('button', { name: 'Build an export' }).click()
  await expect(toasts(page).getByText(/^Built .+\.epub\.$/)).toBeVisible()
  await expect(page.getByRole('region', { name: 'Translated book' })).toBeVisible()
  await expect(page).toHaveURL(/\?export=.+\.epub$/)
  await expect.poll(() => frameShows(page, '[pt-BR] ')).toBe(true)
})

test('side by side keeps the chapter and shows both languages', async ({ page }) => {
  const slug = await importBook(page)
  await translate(page, slug)
  await page.goto(`/books/${slug}/preview`)
  await page.getByRole('button', { name: 'Contents' }).click()
  await page
    .getByRole('navigation', { name: 'Contents' })
    .getByRole('button', { name: /^III\. The Boy Who Cried Wolf/ })
    .click()
  await expect(page.getByTestId('reader-chapter')).toHaveText('III. The Boy Who Cried Wolf')

  await page.getByRole('radiogroup', { name: 'Version' }).getByRole('radio', { name: 'Side by side' }).click()
  const both = page.getByRole('region', { name: 'Original and translation side by side' })
  await expect(both).toBeVisible()
  await expect(page.getByTestId('reader-chapter')).toHaveText('III. The Boy Who Cried Wolf')
  await expect(page.getByTestId('reader-page')).toHaveText(/^Paragraph \d+ of \d+$/)
  const wolf = both.getByRole('region', { name: 'III. The Boy Who Cried Wolf' })
  await expect(wolf.getByText('He played the trick twice.', { exact: false }).first()).toBeInViewport()
  await expect(wolf).toContainText('[pt-BR] He played the trick twice.')
})
