import type { Locator, Page } from '@playwright/test'
import { THEME_NAME, axeScan, expect, test, useTheme, type Theme } from './helpers'

// The first-run assistant (E15-6) against a server on a fresh data directory (the `onboarding`
// project in playwright.config.ts). Its fake mode simulates the setup: `fake.<engine>` install
// recipes that only print lines, engines that go from "Not installed" to "Needs sign-in" (Ollama:
// no model) to "Ready", a sign-in that opens no window, and a model download. Nothing is
// installed, no terminal opens, and no request leaves the machine.
//
// The specs run in order and share the server's state: the first one finds a new install.

const NAME = 'Set up OpenBookTranslation'

async function settings(page: Page) {
  return (await (await page.request.get('/api/settings')).json()) as {
    onboarding_completed: boolean
    default_engine: string | null
    default_model: string | null
    updates: { auto: boolean | null }
  }
}

function setup(page: Page, theme: Theme) {
  const found: string[] = []
  return {
    found,
    check: async (name: string) => found.push(...(await axeScan(page, `${THEME_NAME[theme]} assistant: ${name}`))),
  }
}

/** Installs the chosen engine's tool from the Install step and waits for the simulated output. */
async function install(dialog: Locator, tool: string, engine: string) {
  await expect(dialog.getByRole('heading', { name: /^Install / })).toBeVisible()
  await expect(dialog.getByLabel('Install command', { exact: true })).toContainText('[fake] installing')
  await dialog.getByRole('button', { name: `Install ${tool}` }).click()
  const log = dialog.getByRole('log', { name: 'Installer output' })
  await expect(log).toContainText(`[fake] installing ${engine}: step 1 of 5`)
  await expect(log).toContainText('[fake] done (nothing was installed)')
  await expect(dialog.getByText(`${tool} is installed.`)).toBeVisible()
}

test('a new install opens the assistant, which installs, signs in and saves the answers', async ({ page }) => {
  test.setTimeout(90_000)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await useTheme(page, 'dark')
  const { found, check } = setup(page, 'dark')

  // 1. Welcome, on its own on the first start.
  await page.goto('/')
  const dialog = page.getByRole('dialog', { name: NAME })
  await expect(dialog.getByRole('heading', { name: 'Welcome to OpenBookTranslation' })).toBeVisible()
  await check('welcome')
  await dialog.getByRole('button', { name: 'Get started' }).click()

  // 2. Live status on every card.
  await expect(dialog.getByRole('heading', { name: 'Which AI do you already use?' })).toBeVisible()
  await expect(dialog.getByTestId('choice-claude-subscription')).toContainText('Not installed')
  await expect(dialog.getByTestId('choice-anthropic-api')).toContainText('Needs sign-in')
  await check('choose')
  await dialog.getByTestId('choice-claude-subscription').click()
  await expect(dialog.getByRole('radio', { name: /^Claude Pro or Max/ })).toBeChecked()
  await dialog.getByRole('button', { name: 'Continue' }).click()

  // 3. Install: the consent, then the log streams.
  await expect(dialog.getByText('OpenBookTranslation (simulated)', { exact: true })).toBeVisible()
  await check('install (consent)')
  await install(dialog, 'claude', 'claude-subscription')
  await check('install (log)')
  await dialog.getByRole('button', { name: 'Continue' }).click()

  // 4. Sign in: the app waits, checking every 5 seconds, until the engine is ready.
  await expect(dialog.getByRole('heading', { name: 'Sign in to Claude' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Open sign-in window' }).click()
  await expect(dialog.getByText('Waiting for you to sign in…')).toBeVisible()
  await check('sign in (waiting)')
  await expect(dialog.getByText('Signed in. Claude is ready.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Continue' }).click()

  // 5. Meaning checks: the in-app model, saved for new books with the free checks on.
  await expect(dialog.getByRole('heading', { name: 'Also check the meaning?' })).toBeVisible()
  await dialog.getByTestId('meaning-onnx').click()
  await expect(dialog.getByRole('radio', { name: /^In the app/ })).toBeChecked()
  await expect(dialog.getByTestId('meaning-model')).toBeVisible()
  await check('meaning')
  await dialog.getByRole('button', { name: 'Continue' }).click()

  // 6. The update question; the answer is saved.
  await expect(dialog.getByRole('heading', { name: 'Check for updates automatically?' })).toBeVisible()
  await check('updates')
  await dialog.getByRole('button', { name: 'No, only when I ask' }).click()

  // 7. Done.
  await expect(dialog.getByRole('heading', { name: 'You’re all set' })).toBeVisible()
  await expect(dialog.getByRole('switch', { name: 'Use Claude for new books' })).toBeChecked()
  await check('done')
  await dialog.getByRole('button', { name: 'Finish' }).click()
  await expect(dialog).toBeHidden()

  expect(await settings(page)).toMatchObject({
    onboarding_completed: true,
    default_engine: 'claude-subscription',
    updates: { auto: false },
    pipeline_defaults: { embeddings: { provider: 'onnx', model: null }, stages: { review: { enabled: true } } },
  })
  const health = await (await page.request.get('/api/engines/claude-subscription/health')).json()
  expect(health.status).toBe('ok')

  // It does not open again.
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Library', level: 1 })).toBeVisible()
  await page.waitForLoadState('networkidle')
  await expect(page.getByRole('dialog', { name: NAME })).toBeHidden()

  expect(found, 'serious or critical accessibility violations').toEqual([])
})

test('reopened from the command palette: a ready engine is preselected, and Ollama downloads a model', async ({ page }) => {
  test.setTimeout(90_000)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await useTheme(page, 'light')
  const { found, check } = setup(page, 'light')

  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Library', level: 1 })).toBeVisible()
  await page.keyboard.press('ControlOrMeta+k')
  await page.getByRole('option', { name: /Set up an engine/ }).click()
  const dialog = page.getByRole('dialog', { name: NAME })
  await expect(dialog.getByRole('heading', { name: 'Welcome to OpenBookTranslation' })).toBeVisible()
  await check('welcome')
  await dialog.getByRole('button', { name: 'Get started' }).click()

  // Claude is ready since the first spec: marked and preselected.
  await expect(dialog.getByTestId('choice-claude-subscription')).toContainText('Ready')
  await expect(dialog.getByRole('radio', { name: /^Claude Pro or Max/ })).toBeChecked()
  await expect(dialog.getByTestId('choice-ollama')).toContainText('Not installed')
  await check('choose')
  await dialog.getByTestId('choice-ollama').click()
  await dialog.getByRole('button', { name: 'Continue' }).click()

  await expect(dialog.getByText('OpenBookTranslation (simulated)', { exact: true })).toBeVisible()
  await check('install (consent)')
  await install(dialog, 'ollama', 'ollama')
  await check('install (log)')
  await dialog.getByRole('button', { name: 'Continue' }).click()

  await expect(dialog.getByRole('heading', { name: 'Download a model' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Download gemma4:e4b' })).toBeVisible()
  await check('model (offer)')
  await dialog.getByRole('button', { name: 'Download gemma4:e4b' }).click()
  await expect(dialog.getByText(/gemma4:e4b is downloaded/)).toBeVisible()
  await check('model (downloaded)')
  await dialog.getByRole('button', { name: 'Continue' }).click()

  // The meaning checks keep what the first spec chose.
  await expect(dialog.getByRole('radio', { name: /^In the app/ })).toBeChecked()
  await dialog.getByRole('button', { name: 'Continue' }).click()

  // The update question was answered in the first spec: straight to Done.
  await expect(dialog.getByRole('heading', { name: 'You’re all set' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Finish' }).click()
  await expect(dialog).toBeHidden()
  expect(await settings(page)).toMatchObject({ default_engine: 'ollama', default_model: 'gemma4:e4b' })

  expect(found, 'serious or critical accessibility violations').toEqual([])
})

test('reopened from Settings → Engines: sign in to another engine without changing the default', async ({ page }) => {
  test.setTimeout(90_000)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await useTheme(page, 'light')
  const { found, check } = setup(page, 'light')

  await page.goto('/')
  await page.getByRole('button', { name: 'Settings' }).click()
  const settingsWindow = page.getByRole('dialog', { name: 'Settings' })
  await settingsWindow.getByRole('navigation', { name: 'Settings sections' }).getByRole('button', { name: 'Engines' }).click()
  await settingsWindow.getByRole('button', { name: 'Set up an engine…' }).click()
  const dialog = page.getByRole('dialog', { name: NAME })
  await dialog.getByRole('button', { name: 'Get started' }).click()
  await expect(dialog.getByTestId('choice-codex-cli')).toContainText('Not installed')
  await dialog.getByTestId('choice-codex-cli').click()
  await dialog.getByRole('button', { name: 'Continue' }).click()
  await install(dialog, 'codex', 'codex-cli')
  await dialog.getByRole('button', { name: 'Continue' }).click()

  await dialog.getByRole('button', { name: 'Open sign-in window' }).click()
  await expect(dialog.getByText('Waiting for you to sign in…')).toBeVisible()
  await check('sign in (waiting)')
  await expect(dialog.getByText(/^Signed in\. .* is ready\.$/)).toBeVisible()
  await dialog.getByRole('button', { name: 'Continue' }).click()

  await expect(dialog.getByRole('heading', { name: 'Also check the meaning?' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Continue' }).click()

  await expect(dialog.getByRole('heading', { name: 'You’re all set' })).toBeVisible()
  await dialog.getByRole('switch', { name: /^Use .* for new books$/ }).click()
  await check('done')
  await dialog.getByRole('button', { name: 'Finish' }).click()
  await expect(dialog).toBeHidden()
  expect(await settings(page)).toMatchObject({ default_engine: 'ollama' })

  // The Engines panel shows the result.
  await page.getByRole('button', { name: 'Settings' }).click()
  await settingsWindow.getByRole('navigation', { name: 'Settings sections' }).getByRole('button', { name: 'Engines' }).click()
  const card = settingsWindow.getByTestId('engine-card-codex-cli')
  await card.getByRole('button', { name: /^OpenAI Codex CLI/ }).click()
  await card.getByRole('button', { name: /^Check (now|again)$/ }).click()
  await expect(card.getByTestId('engine-health')).toHaveText('Ready')

  expect(found, 'serious or critical accessibility violations').toEqual([])
})
