import { readFileSync } from 'node:fs'
import { COVER, expect, importBook, openSection, test, toasts, translate } from './helpers'

test('export for Kindle with a chosen cover, read the report, then open it in the reader', async ({ page }) => {
  const slug = await importBook(page)
  await translate(page, slug)
  await openSection(page, 'Export')
  await expect(page.getByRole('heading', { name: 'Export', level: 2 })).toBeVisible()

  // An EPUB book can be exported as EPUB or bilingual EPUB only.
  const formats = page.getByRole('radiogroup', { name: 'Format' }).getByRole('radio')
  await expect(formats).toHaveCount(2)
  await page.getByRole('radiogroup', { name: 'Format' }).getByRole('radio', { name: /^EPUB/ }).click()

  // Kindle: page numbers on, with Kindle's page size.
  const devices = page.getByRole('radiogroup', { name: 'Reading on' })
  await devices.getByRole('radio', { name: /^Kindle/ }).click()
  await expect(devices.getByRole('radio', { name: /^Kindle/ })).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByRole('switch', { name: 'Add page numbers' })).toBeChecked()
  await expect(page.getByRole('spinbutton', { name: 'Characters per page' })).toHaveValue('1850')

  // The cover: choose an image.
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: 'Choose image…' }).click()
  await (await chooser).setFiles(COVER)
  await expect(toasts(page).getByText('Cover replaced')).toBeVisible()
  await expect(page.getByTestId('cover-label')).toHaveText('Your image')
  await expect(page.getByRole('button', { name: 'Remove your image' })).toBeVisible()

  await page.getByRole('button', { name: 'Export for Kindle' }).click()
  const report = page.getByRole('region', { name: 'Export report' })
  await expect(report).toBeVisible()
  const name = (await report.locator('p').first().textContent())!
  expect(name).toMatch(/\.pt-BR\.epub$/)
  await expect(report.getByRole('definition').filter({ hasText: 'Your image' })).toBeVisible()
  await expect(report.getByText('Pages', { exact: true })).toBeVisible()
  await expect(report).toContainText('25 of 25')

  // The device was saved in the book's settings (`output.ereader`).
  const pipeline = await (await page.request.get(`/api/projects/${slug}/pipeline`)).json()
  expect(pipeline.output.ereader).toMatchObject({ enabled: true })
  expect(pipeline.output.ereader.page_numbers).not.toBe('off')

  // Earlier exports: download it again, and open it in the reader.
  const earlier = page.getByRole('list', { name: 'Earlier exports' })
  await expect(earlier.getByRole('listitem').filter({ hasText: name })).toBeVisible()
  const downloading = page.waitForEvent('download')
  await earlier.getByRole('link', { name: `Download ${name}` }).click()
  const download = await downloading
  expect(download.suggestedFilename()).toBe(name)
  expect(
    readFileSync(await download.path())
      .subarray(0, 2)
      .toString(),
  ).toBe('PK')

  await earlier.getByRole('link', { name: `Open ${name} in the reader` }).click()
  await expect(page).toHaveURL(new RegExp(`/books/${slug}/preview\\?export=${encodeURIComponent(name).replace(/\./g, '\\.')}$`))
  await expect(page.getByRole('radiogroup', { name: 'Version' }).getByRole('radio', { name: /^Translation/ })).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByRole('region', { name: 'Translated book' })).toBeVisible()
  // The Kindle export has a page list: the footer counts its pages.
  await expect(page.getByTestId('reader-page')).toHaveText(/^Page \d+ of \d+$/)
})

test('a bilingual export, then the cover removed, from the report to the reader', async ({ page }) => {
  const slug = await importBook(page)
  await translate(page, slug)
  await page.goto(`/books/${slug}/export`)

  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: 'Choose image…' }).click()
  await (await chooser).setFiles(COVER)
  await expect(page.getByTestId('cover-label')).toHaveText('Your image')
  await page.getByRole('button', { name: 'Remove your image' }).click()
  await expect(toasts(page).getByText('Your image was removed')).toBeVisible()
  await expect(page.getByTestId('cover-label')).not.toHaveText('Your image')

  await page
    .getByRole('radiogroup', { name: 'Format' })
    .getByRole('radio', { name: /^Bilingual EPUB/ })
    .click()
  await page
    .getByRole('radiogroup', { name: 'Reading on' })
    .getByRole('radio', { name: /^Any reading app/ })
    .click()
  await expect(page.getByRole('switch', { name: 'Add page numbers' })).toBeHidden()
  await page.getByRole('button', { name: 'Export Bilingual EPUB' }).click()
  const report = page.getByRole('region', { name: 'Export report' })
  await expect(report).toContainText(/\.pt-BR\.bilingual\.epub/)
  await expect(report.getByText('Pages', { exact: true })).toHaveCount(0)

  await report.getByRole('link', { name: 'Open in reader' }).click()
  await expect(page).toHaveURL(/\/preview\?export=.+\.bilingual\.epub$/)
  await expect(page.getByRole('region', { name: 'Translated book' })).toBeVisible()
})
