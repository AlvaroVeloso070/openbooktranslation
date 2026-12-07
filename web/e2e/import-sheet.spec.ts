import { expect, importBook, test } from './helpers'

test('an added book shows its title in the target language, with the original in the book view', async ({ page }) => {
  const slug = await importBook(page)
  const heading = page.getByRole('heading', { level: 2, name: /^Três Fábulas de Esopo/ })
  await expect(heading).toBeVisible()
  await expect(heading.getByTestId('original-title')).toHaveText('(Three Fables of Aesop)')
  await expect(page.getByTestId('original-authors')).toHaveText('(Aesop)')

  await page.goto('/')
  const card = page.locator(`a[href="/books/${slug}"]`).first()
  await expect(card).toContainText('Três Fábulas de Esopo')
  await expect(card).toContainText('Esopo')
  await expect(card).not.toContainText('Three Fables of Aesop')
})

test('a long file name is truncated inside the import sheet', async ({ page }) => {
  const name = `${'Достоевский Федор. Записки из подполья - royallib.com '.repeat(3).trim()}.epub`
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Library', level: 1 })).toBeVisible()
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: 'Add book' }).first().click()
  await (await chooser).setFiles({ name, mimeType: 'application/epub+zip', buffer: Buffer.from('not read') })
  const sheet = page.getByRole('dialog', { name: 'Add a book' })
  await expect(sheet.getByText(name)).toBeVisible()

  // Nothing in the sheet sticks out of it: the name is cut, not the sheet stretched.
  const box = (await sheet.boundingBox())!
  for (const inner of [sheet.getByText(name), sheet.getByRole('combobox', { name: 'Translate into' }), sheet.getByRole('button', { name: 'Add to library' })]) {
    const b = (await inner.boundingBox())!
    expect(b.x).toBeGreaterThanOrEqual(box.x)
    expect(b.x + b.width).toBeLessThanOrEqual(box.x + box.width + 0.5)
  }
  await expect(sheet.getByText(name)).toHaveAttribute('title', name)
})
