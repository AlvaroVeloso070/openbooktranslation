import { expect, expectTranslated, importBook, test } from './helpers'

// Runs against the server whose fake engine is scripted (playwright.config.ts): engine calls 3
// and 10 of the process answer with a rate limit (30 s, then 3 s). Each test translates the
// six-chunk fixture book with the Quick preset (one call a chunk); they run in this order.
test.describe.configure({ mode: 'serial' })

test('a rate limit shows the banner with a countdown; resuming completes the run', async ({ page }) => {
  await importBook(page)
  await page.getByRole('button', { name: 'Start translation' }).click()

  const banner = page.getByRole('region', { name: 'Rate limit' })
  await expect(banner).toBeVisible()
  await expect(banner).toContainText('The engine’s usage limit was reached')
  await expect(banner.getByTestId('countdown')).toHaveText(/^0:[0-3]\d$/)
  // The countdown runs.
  const first = await banner.getByTestId('countdown').textContent()
  await expect(banner.getByTestId('countdown')).not.toHaveText(first!)
  await expect(page.getByTestId('run-status')).toHaveText('Waiting for the rate limit')
  await expect(page.getByTestId('time-left')).toContainText('Paused')
  await expect(page.getByRole('button', { name: 'Pause' })).toBeHidden()
  await expect(page.getByRole('list', { name: 'Activity' })).toContainText('Rate limit reached, waiting')

  await banner.getByRole('button', { name: 'Resume now' }).click()
  await expect(banner).toBeHidden()
  await expectTranslated(page)
})

test('auto-resume resumes by itself when the countdown ends', async ({ page }) => {
  await importBook(page)
  await page.getByRole('button', { name: 'Start translation' }).click()

  const banner = page.getByRole('region', { name: 'Rate limit' })
  await expect(banner).toBeVisible()
  const auto = banner.getByRole('switch', { name: 'Resume automatically' })
  await expect(auto).not.toBeChecked()
  await auto.click()
  await expect(auto).toBeChecked()
  await expect(banner).toContainText('Translation resumes on its own')
  await expect(banner).toBeHidden({ timeout: 20_000 })
  await expectTranslated(page)
})
