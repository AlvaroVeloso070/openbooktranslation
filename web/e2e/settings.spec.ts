import { expect, test, toasts } from './helpers'

// The e2e servers keep API keys in an in-memory keychain (tests/helpers/e2e_keyring.py, set up
// in playwright.config.ts), never in the OS keychain.
const KEYCHAIN = 'In-memory keychain (e2e)'
const FAKE_KEY = 'sk-ant-api03-e2e-not-a-real-key-0000000000wxyz'

test('the theme is switched in Settings and kept across a reload', async ({ page }) => {
  await page.goto('/')
  const html = page.locator('html')
  // Graphite (dark) is the default.
  await expect(html).toHaveClass(/\bdark\b/)

  // ⌘/Ctrl+, opens the settings window on Appearance.
  await page.keyboard.press('ControlOrMeta+Comma')
  const settings = page.getByRole('dialog', { name: 'Settings' })
  await expect(settings.getByRole('heading', { name: 'Appearance' })).toBeVisible()
  const themes = settings.getByRole('radiogroup', { name: 'Theme' })
  await expect(themes.getByRole('radio', { name: 'Graphite' })).toHaveAttribute('aria-checked', 'true')
  await themes.getByRole('radio', { name: 'Paper' }).click()
  await expect(themes.getByRole('radio', { name: 'Paper' })).toHaveAttribute('aria-checked', 'true')
  await expect(html).not.toHaveClass(/\bdark\b/)
  await settings.getByRole('radio', { name: 'Teal' }).click()
  await expect(html).toHaveAttribute('data-accent', 'teal')
  await page.keyboard.press('Escape')
  await expect(settings).toBeHidden()

  // The choice survives a reload (index.html applies it before the first paint).
  await page.reload()
  await expect(html).not.toHaveClass(/\bdark\b/)
  await expect(html).toHaveAttribute('data-accent', 'teal')
  await page.getByRole('button', { name: 'Settings' }).click()
  await expect(themes.getByRole('radio', { name: 'Paper' })).toHaveAttribute('aria-checked', 'true')

  // Back to Graphite, with the keyboard.
  await themes.getByRole('radio', { name: 'Graphite' }).focus()
  await page.keyboard.press('Enter')
  await expect(html).toHaveClass(/\bdark\b/)
})

test('the interface language is switched in Settings and kept across a reload', async ({ page }) => {
  await page.goto('/')
  const html = page.locator('html')
  // The browser speaks English (Playwright's default locale), so the app does too.
  await expect(html).toHaveAttribute('lang', 'en')

  await page.getByRole('button', { name: 'Settings' }).click()
  const settings = page.getByRole('dialog', { name: 'Settings' })
  await settings.getByRole('radiogroup', { name: 'Interface language' }).getByRole('radio', { name: 'Português' }).click()
  // The whole interface changes at once, the open window included.
  const configuracoes = page.getByRole('dialog', { name: 'Configurações' })
  await expect(configuracoes.getByRole('heading', { name: 'Aparência' })).toBeVisible()
  await expect(html).toHaveAttribute('lang', 'pt-BR')
  await page.keyboard.press('Escape')

  await page.reload()
  await expect(html).toHaveAttribute('lang', 'pt-BR')
  await page.getByRole('button', { name: 'Configurações' }).click()
  await configuracoes.getByRole('radiogroup', { name: 'Idioma da interface' }).getByRole('radio', { name: 'Español' }).click()
  await expect(page.getByRole('dialog', { name: 'Configuración' }).getByRole('heading', { name: 'Apariencia' })).toBeVisible()
  await page
    .getByRole('dialog', { name: 'Configuración' })
    .getByRole('radiogroup', { name: 'Idioma de la interfaz' })
    .getByRole('radio', { name: 'English' })
    .click()
  await expect(settings.getByRole('heading', { name: 'Appearance' })).toBeVisible()
  await expect(html).toHaveAttribute('lang', 'en')
})

test('save an API key to the keychain, see its last four characters, and remove it', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Settings' }).click()
  const settings = page.getByRole('dialog', { name: 'Settings' })
  await settings.getByRole('navigation', { name: 'Settings sections' }).getByRole('button', { name: 'Engines' }).click()
  await settings.getByRole('button', { name: /^Anthropic API/ }).click()

  const source = settings.getByTestId('api-key-source')
  await expect(source).toContainText('No key is saved.')
  const field = settings.getByRole('textbox', { name: 'Anthropic API key' })
  // Something that does not look like a key is refused before it is sent, and not kept.
  let sent = false
  page.on('request', (r) => {
    if (r.method() === 'PUT' && r.url().endsWith('/api/engines/anthropic-api/key')) sent = true
  })
  await field.fill('too short')
  await page.keyboard.press('Enter')
  await expect(settings.getByText(/This does not look like an API key/)).toBeVisible()
  await expect(field).toHaveValue('')
  expect(sent).toBe(false)

  // Masked, with a toggle to show it.
  await expect(field).toHaveAttribute('type', 'password')
  await field.fill(FAKE_KEY)
  await settings.getByRole('button', { name: 'Show key' }).click()
  await expect(field).toHaveAttribute('type', 'text')
  await settings.getByRole('button', { name: 'Save to keychain' }).click()

  await expect(toasts(page).getByText('API key saved')).toBeVisible()
  await expect(source).toHaveText(`Using the key saved in ${KEYCHAIN}.`)
  await expect(settings.getByLabel('Saved key ending in wxyz')).toBeVisible()
  await expect(settings.getByText(`Saved in ${KEYCHAIN}`, { exact: true })).toBeVisible()
  await expect(field).toBeHidden()
  // The key itself is nowhere in the page or the browser's storage.
  expect(await page.content()).not.toContain(FAKE_KEY)
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage }))).not.toContain(FAKE_KEY)
  const status = await (await page.request.get('/api/engines/anthropic-api/credential')).json()
  expect(status).toMatchObject({ source: 'keychain', stored: true, last4: 'wxyz', backend: KEYCHAIN })
  expect(JSON.stringify(status)).not.toContain(FAKE_KEY)

  // A reopened window reads the status from the server again.
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Settings' }).click()
  await settings.getByRole('navigation', { name: 'Settings sections' }).getByRole('button', { name: 'Engines' }).click()
  await settings.getByRole('button', { name: /^Anthropic API/ }).click()
  await expect(settings.getByLabel('Saved key ending in wxyz')).toBeVisible()

  await settings.getByRole('button', { name: 'Remove' }).click()
  await expect(toasts(page).getByText('API key removed from the keychain')).toBeVisible()
  await expect(source).toContainText('No key is saved.')
  await expect(settings.getByRole('textbox', { name: 'Anthropic API key' })).toHaveValue('')
  expect(await (await page.request.get('/api/engines/anthropic-api/credential')).json()).toMatchObject({ stored: false, last4: null })
})

test('About asks before checking for updates and never checks by itself', async ({ page }) => {
  const checks: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('/api/system/update')) checks.push(new URL(request.url()).search)
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'More' }).click()
  await page.getByRole('menuitem', { name: 'About OpenBookTranslation' }).click()
  const settings = page.getByRole('dialog', { name: 'Settings' })
  const updates = settings.getByRole('region', { name: 'Updates' })
  const question = updates.getByRole('group', { name: 'Automatic update checks' })
  await expect(question).toBeVisible()
  await expect(updates.getByText('Not checked yet.')).toBeVisible()

  await question.getByRole('button', { name: 'No, only when I ask' }).click()
  await expect(updates.getByRole('switch', { name: 'Check for updates automatically' })).not.toBeChecked()
  expect((await (await page.request.get('/api/settings')).json()).updates).toMatchObject({ auto: false, last_check: null })
  // Only "Check now" asks PyPI; nothing here did.
  expect(checks.every((search) => search === '')).toBe(true)

  // Back to "not asked" for the other specs.
  await page.request.put('/api/settings', { data: { updates: { auto: null } } })
})

test('the model of the review is chosen in Settings → Models and kept', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Settings' }).click()
  const settings = page.getByRole('dialog', { name: 'Settings' })
  const nav = settings.getByRole('navigation', { name: 'Settings sections' })

  try {
    // The review row is off until the review is turned on in Quality.
    await nav.getByRole('button', { name: 'Models' }).click()
    await expect(settings.getByText('The review is turned off.')).toBeVisible()
    await settings.getByRole('button', { name: 'Turn it on in Quality checks' }).last().click()
    await expect(settings.getByRole('heading', { level: 2, name: 'Quality checks' })).toBeVisible()
    await settings.getByRole('switch', { name: /Check each translation/ }).click()
    await settings.getByRole('switch', { name: /Let the engine fix what the checks find/ }).click()

    await nav.getByRole('button', { name: 'Models' }).click()
    const review = settings.getByRole('radiogroup', { name: 'Review model' })
    await expect(review.getByRole('radio', { name: 'Same as translation' })).toHaveAttribute('aria-checked', 'true')
    await review.getByRole('radio', { name: 'Another model' }).click()
    const select = settings.getByRole('combobox', { name: 'Review model' })
    await select.click()
    await page.locator('[role="listbox"] [data-engine="fake"]').getByRole('option').first().click()
    await expect(select).toContainText('Fake')

    // Closed and opened again (and after a reload), the choice is still there.
    await page.keyboard.press('Escape')
    await expect(settings).toBeHidden()
    await page.reload()
    await page.getByRole('button', { name: 'Settings' }).click()
    await nav.getByRole('button', { name: 'Models' }).click()
    await expect(settings.getByRole('combobox', { name: 'Review model' })).toContainText('Fake')
    await expect(settings.getByRole('radiogroup', { name: 'Review model' }).getByRole('radio', { name: 'Another model' })).toHaveAttribute(
      'aria-checked',
      'true',
    )
  } finally {
    // Leave the app-wide defaults as they were: the other specs add books with the approach's values.
    if (!(await settings.isVisible())) {
      await page.goto('/')
      await page.getByRole('button', { name: 'Settings' }).click()
    }
    await nav.getByRole('button', { name: 'Models' }).click()
    await settings.getByRole('button', { name: /Use the approach’s values/ }).click()
    await expect(settings.getByRole('combobox', { name: 'Review model' })).toHaveCount(0)
    await nav.getByRole('button', { name: 'Quality checks' }).click()
    await settings.getByRole('button', { name: /Use the approach’s values/ }).click()
    await expect(settings.getByRole('switch', { name: /Check each translation/ })).not.toBeChecked()
  }
})
