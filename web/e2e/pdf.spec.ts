import { readFileSync } from 'node:fs'
import { axeScan, expect, EXPORT_STEM, importBook, openSection, test, translate } from './helpers'

test('export a PDF with a chosen page size, download it and open it in a new tab', async ({ page }) => {
  const slug = await importBook(page)
  await translate(page, slug)
  await openSection(page, 'Export')
  await expect(page.getByRole('heading', { name: 'Export', level: 2 })).toBeVisible()

  // PDF: no device to choose; the page size, the contents and the cover instead.
  await page.getByRole('radiogroup', { name: 'Format' }).getByRole('radio', { name: /^PDF/ }).click()
  await expect(page.getByRole('radiogroup', { name: 'Reading on' })).toBeHidden()
  const sizes = page.getByRole('radiogroup', { name: 'Page size' })
  await expect(sizes.getByRole('radio')).toHaveCount(4)
  await expect(sizes.getByRole('radio', { name: /^A5/ })).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByRole('switch', { name: 'Add a table of contents' })).toBeChecked()
  await expect(page.getByRole('heading', { name: 'Cover', level: 3 })).toBeVisible()
  await expect(page.getByTestId('metadata-file-name')).toHaveText(`Files are named “${EXPORT_STEM}.pdf”`)
  expect(await axeScan(page, 'Export (PDF)')).toEqual([])

  await sizes.getByRole('radio', { name: /^6 × 9 in/ }).click()
  await expect(sizes.getByRole('radio', { name: /^6 × 9 in/ })).toHaveAttribute('aria-checked', 'true')
  await page.getByRole('button', { name: 'Export PDF' }).click()

  const report = page.getByRole('region', { name: 'Export report' })
  await expect(report).toBeVisible({ timeout: 45_000 })
  const name = `${EXPORT_STEM}.pdf`
  await expect(report.locator('p').first()).toHaveText(name)
  await expect(report).toContainText('25 of 25')
  await expect(report.getByRole('link', { name: 'Open in reader' })).toHaveCount(0)

  // The page size was saved in the book's settings (`output.pdf`) before the build.
  const pipeline = await (await page.request.get(`/api/projects/${slug}/pipeline`)).json()
  expect(pipeline.output.pdf).toEqual({ page_size: '6x9in', toc: true })

  // "Open" shows the PDF in the browser's viewer, in a new tab, from the inline URL.
  const inline = `/api/projects/${slug}/exports/${encodeURIComponent(name)}`
  const open = report.getByRole('link', { name: 'Open the PDF in a new tab' })
  await expect(open).toHaveAttribute('href', inline)
  await expect(open).toHaveAttribute('target', '_blank')
  await expect(open).toHaveAttribute('rel', 'noopener noreferrer')
  const served = await page.request.get(inline)
  expect(served.headers()['content-type']).toBe('application/pdf')
  expect(served.headers()['content-disposition']).toMatch(/^inline/)
  expect((await served.body()).subarray(0, 5).toString()).toBe('%PDF-')

  // Earlier exports: listed, opened in a new tab too, and downloaded.
  const earlier = page.getByRole('list', { name: 'Earlier exports' })
  await expect(earlier.getByRole('listitem').filter({ hasText: name })).toBeVisible()
  await expect(earlier.getByRole('link', { name: `Open ${name} in the reader` })).toHaveCount(0)
  const openEarlier = earlier.getByRole('link', { name: `Open ${name} in a new tab` })
  await expect(openEarlier).toHaveAttribute('href', inline)
  await expect(openEarlier).toHaveAttribute('target', '_blank')

  const downloading = page.waitForEvent('download')
  await earlier.getByRole('link', { name: `Download ${name}` }).click()
  const download = await downloading
  expect(download.suggestedFilename()).toBe(name)
  expect(
    readFileSync(await download.path())
      .subarray(0, 5)
      .toString(),
  ).toBe('%PDF-')
})
