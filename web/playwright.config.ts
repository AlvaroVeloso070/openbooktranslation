import { defineConfig, devices } from '@playwright/test'
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { delimiter, join, resolve } from 'node:path'

// End-to-end specs (web/e2e/) run against the real server, `obt serve --engine-override fake`,
// with a throwaway data directory: three servers, one whose fake engine answers the quality
// stages, one whose fake engine is scripted to hit a rate limit (OBT_FAKE_ENGINE_SCRIPT), and one
// on a fresh data directory for the first-run assistant (onboarding.spec.ts). The UI must be built
// first (`pnpm build`).
//
// The first two start with `onboarding_completed: true` in their settings.yaml, as an install that
// went through the assistant: their specs are about other screens. The onboarding server starts
// like a new install, and its fake mode simulates installing, signing in and downloading a model.
//
// Neither server may touch the OS keychain: keyring loads the in-memory backend of
// tests/helpers/e2e_keyring.py (PYTHON_KEYRING_BACKEND, with the repository root on PYTHONPATH),
// so the settings spec saves and removes a fake API key in the server's memory only.
//
// The config is evaluated by the runner and by every worker; the temp directory is created once
// and handed down through the environment.
const ROOT = resolve(import.meta.dirname, '..')
const PORT = Number(process.env.OBT_E2E_PORT ?? 41731)
const LIMIT_PORT = PORT + 1
const ONBOARDING_PORT = PORT + 2

if (!process.env.OBT_E2E_TMP) {
  const tmp = mkdtempSync(join(tmpdir(), 'obt-e2e-'))
  for (const dir of ['data-main', 'data-limit', 'data-onboarding', 'books']) mkdirSync(join(tmp, dir))
  for (const dir of ['data-main', 'data-limit']) writeFileSync(join(tmp, dir, 'settings.yaml'), 'onboarding_completed: true\n')
  // Rate limits on engine calls 3 and 10 of the process (calls are counted across jobs); the
  // rate-limit spec runs two imports of the six-chunk fixture book in order.
  writeFileSync(
    join(tmp, 'fake-script.json'),
    JSON.stringify({
      mode: 'prefix',
      latency: 0.15,
      failures: [
        { call: 3, error: 'rate_limited', retry_after: 30 },
        { call: 10, error: 'rate_limited', retry_after: 3 },
      ],
    }),
  )
  // The main server's fake engine answers the quality stages (E07): the analysis proposes two
  // names and the LLM review appends " (revisto)" to every block it is sent. It also translates
  // the book's title when the book is added (E16), so the library shows "Três Fábulas de Esopo"
  // and exports are named "Três Fábulas de Esopo - Esopo.epub" (that request is not counted in
  // the script's `call`).
  writeFileSync(
    join(tmp, 'quality-script.json'),
    JSON.stringify({
      mode: 'prefix',
      book_metadata: { title: 'Três Fábulas de Esopo', authors: ['Esopo'] },
      analysis: {
        terms: [
          { term: 'Fox', translation: 'Raposa', kind: 'name', note: '' },
          { term: 'Crow', translation: 'Corvo', kind: 'name', note: '' },
        ],
        style_notes: 'Plain, lively fable prose for young readers.',
      },
      review_suffix: ' (revisto)',
    }),
  )
  process.env.OBT_E2E_TMP = tmp
}
const TMP = process.env.OBT_E2E_TMP

// The servers inherit this environment: an ANTHROPIC_API_KEY of the developer's would win over
// the key the settings spec saves (and the spec expects none).
delete process.env.ANTHROPIC_API_KEY

function server(port: number, dataDir: string, env: Record<string, string> = {}) {
  return {
    command: `uv run obt --data-dir "${join(TMP, dataDir)}" serve --no-browser --port ${port} --engine-override fake`,
    cwd: ROOT,
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
    stdout: 'ignore' as const,
    stderr: 'pipe' as const,
    env: {
      ...env,
      OBT_LOG_LEVEL: 'WARNING',
      PYTHON_KEYRING_BACKEND: 'tests.helpers.e2e_keyring.Keyring',
      PYTHONPATH: [ROOT, process.env.PYTHONPATH].filter(Boolean).join(delimiter),
    },
  }
}

export default defineConfig({
  testDir: 'e2e',
  testMatch: '**/*.spec.ts',
  globalSetup: './e2e/global-setup.ts',
  forbidOnly: !!process.env.CI,
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [['github'], ['list']] : 'list',
  use: {
    ...devices['Desktop Chrome'],
    viewport: { width: 1280, height: 800 },
    locale: 'en-US',
    trace: 'retain-on-failure',
    acceptDownloads: true,
  },
  projects: [
    {
      name: 'main',
      testIgnore: ['**/rate-limit.spec.ts', '**/onboarding.spec.ts'],
      use: { baseURL: `http://127.0.0.1:${PORT}` },
    },
    {
      name: 'rate-limit',
      testMatch: '**/rate-limit.spec.ts',
      use: { baseURL: `http://127.0.0.1:${LIMIT_PORT}` },
    },
    {
      name: 'onboarding',
      testMatch: '**/onboarding.spec.ts',
      use: { baseURL: `http://127.0.0.1:${ONBOARDING_PORT}` },
    },
  ],
  webServer: [
    server(PORT, 'data-main', { OBT_FAKE_ENGINE_SCRIPT: join(TMP, 'quality-script.json') }),
    server(LIMIT_PORT, 'data-limit', { OBT_FAKE_ENGINE_SCRIPT: join(TMP, 'fake-script.json') }),
    server(ONBOARDING_PORT, 'data-onboarding'),
  ],
})
