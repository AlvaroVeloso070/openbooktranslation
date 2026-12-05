import { act, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { jsonResponse } from '@/lib/testing/fixtures'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { credential, resetSettingsStores, settingsOut, settingsRoutes } from '@/lib/testing/settings'
import { useAppSettings } from '@/stores/appSettings'
import { useEngineStatus } from '@/stores/engineStatus'
import { useLibrary } from '@/stores/library'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import type { CredentialStatus } from './settingsApi'

const KEY = 'sk-ant-test-0000000000000000000000-7890'
const noContent = () => new Response(null, { status: 204 })

let cred: CredentialStatus
let server: ReturnType<typeof mockApi>

function setup(routes: Record<string, unknown> = {}) {
  const state = { settings: settingsOut() }
  server = mockApi({
    'GET /api/projects': [],
    'GET /api/health': { status: 'ok', version: '1.4.0', engine_override: null },
    ...settingsRoutes(state),
    'GET /api/engines/anthropic-api/credential': () => cred,
    'PUT /api/engines/anthropic-api/key': () => {
      cred = { ...cred, source: 'keychain', stored: true, last4: '7890' }
      return noContent()
    },
    'DELETE /api/engines/anthropic-api/key': () => {
      cred = { ...cred, source: 'sdk', stored: false, last4: null }
      return noContent()
    },
    'GET /api/engines/anthropic-api/health': {
      engine: 'anthropic-api',
      status: 'ok',
      message: null,
      hint: null,
      checked_at: '2026-12-05T10:00:00Z',
      cached: false,
    },
    ...routes,
  })
}

async function openKeyField() {
  const app = renderApp('/')
  await screen.findByText('No books here yet')
  act(() => useUi.getState().openSettings('engines', 'anthropic-api'))
  const dialog = await screen.findByRole('dialog', { name: 'Settings' })
  const field = await within(dialog).findByTestId('api-key')
  return { ...app, dialog, field }
}

/** Every place the key must never be kept: the page, the browser's storage and the app's stores. */
function expectKeyNowhere() {
  expect(screen.queryByDisplayValue(KEY)).toBeNull()
  expect(document.body.innerHTML).not.toContain(KEY)
  expect(JSON.stringify({ ...localStorage })).not.toContain(KEY)
  expect(JSON.stringify({ ...sessionStorage })).not.toContain(KEY)
  expect(location.href).not.toContain(KEY)
  for (const store of [useAppSettings, useEngineStatus, useUi, useServer, useLibrary]) {
    expect(JSON.stringify(store.getState())).not.toContain(KEY)
  }
}

beforeEach(() => {
  resetStores()
  resetSettingsStores()
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
  cred = credential()
})
afterEach(() => vi.unstubAllGlobals())

describe('Anthropic API key', () => {
  it('saves the key to the keychain, then forgets it and shows only the last four characters', async () => {
    setup()
    const { field, user } = await openKeyField()
    expect(within(field).getByTestId('api-key-source')).toHaveTextContent('No key is saved')
    const input = within(field).getByLabelText('Anthropic API key')
    expect(input).toHaveAttribute('type', 'password')
    await user.type(input, KEY)
    await user.click(within(field).getByRole('button', { name: 'Show key' }))
    expect(input).toHaveAttribute('type', 'text')

    await user.click(within(field).getByRole('button', { name: 'Save to keychain' }))
    const put = server.calls('PUT /api/engines/anthropic-api/key')
    expect(put).toHaveLength(1)
    expect(await put[0].json()).toEqual({ key: KEY })

    expect(await within(field).findByLabelText('Saved key ending in 7890')).toBeInTheDocument()
    expect(within(field).getByTestId('api-key-source')).toHaveTextContent('Using the key saved in Secret Service.')
    expect(within(field).queryByLabelText('Anthropic API key')).toBeNull()
    expectKeyNowhere()

    // Replacing shows an empty field: the saved key is never shown again.
    await user.click(within(field).getByRole('button', { name: 'Replace key' }))
    expect(within(field).getByLabelText('Anthropic API key')).toHaveValue('')
  })

  it('removes the saved key', async () => {
    cred = credential({ source: 'keychain', stored: true, last4: '7890' })
    setup()
    const { field, user } = await openKeyField()
    await user.click(await within(field).findByRole('button', { name: 'Remove' }))
    expect(server.calls('DELETE /api/engines/anthropic-api/key')).toHaveLength(1)
    expect(await within(field).findByLabelText('Anthropic API key')).toHaveValue('')
    expect(within(field).queryByRole('button', { name: 'Remove' })).toBeNull()
  })

  it('without a keychain, explains the alternatives and cannot save', async () => {
    cred = credential({ keychain_available: false, backend: null })
    setup()
    const { field } = await openKeyField()
    expect(await within(field).findByText(/There is no secure keychain on this system/)).toHaveTextContent(/ANTHROPIC_API_KEY.*ant auth login/)
    expect(within(field).getByLabelText('Anthropic API key')).toBeDisabled()
    expect(within(field).getByRole('button', { name: 'Save to keychain' })).toBeDisabled()
  })

  it('says when the environment variable is used instead of the saved key', async () => {
    cred = credential({ source: 'environment', stored: true, last4: '7890' })
    setup()
    const { field } = await openKeyField()
    expect(within(field).getByTestId('api-key-source')).toHaveTextContent('ANTHROPIC_API_KEY from the environment')
    expect(within(field).getByTestId('api-key-source')).toHaveTextContent('the key saved in Secret Service is not used while it is set')
  })

  it.each([
    [
      409,
      { code: 'keychain_unavailable', message: 'No secure keychain is available.', hint: 'Set ANTHROPIC_API_KEY instead, or run `ant auth login`.' },
      ['No secure keychain is available.', 'Set ANTHROPIC_API_KEY instead'],
    ],
    [422, { code: 'validation_error', message: 'invalid', fields: [{ path: 'key', message: 'not an API key', type: 'value_error' }] }, ['not an API key']],
    [
      503,
      { code: 'keychain_error', message: 'The keychain is locked.', hint: 'Unlock your keychain, then try again.' },
      ['The keychain is locked.', 'Unlock your keychain'],
    ],
  ])('shows a %i in the field and does not keep the key', async (status, error, texts) => {
    setup({ 'PUT /api/engines/anthropic-api/key': () => jsonResponse(status, { error }) })
    const { field, user } = await openKeyField()
    const input = within(field).getByLabelText('Anthropic API key')
    await user.type(input, KEY)
    await user.click(within(field).getByRole('button', { name: 'Save to keychain' }))
    const alert = await within(field).findByRole('alert')
    for (const text of texts) expect(alert).toHaveTextContent(text)
    expect(within(field).getByLabelText('Anthropic API key')).toHaveValue('')
    expect(toast.error).not.toHaveBeenCalled()
    expectKeyNowhere()
  })

  it('refuses something that is not a key without sending it', async () => {
    setup()
    const { field, user } = await openKeyField()
    await user.type(within(field).getByLabelText('Anthropic API key'), 'not a key')
    await user.click(within(field).getByRole('button', { name: 'Save to keychain' }))
    expect(await within(field).findByRole('alert')).toHaveTextContent('does not look like an API key')
    expect(server.calls('PUT /api/engines/anthropic-api/key')).toHaveLength(0)
    expect(within(field).getByLabelText('Anthropic API key')).toHaveValue('')
  })

  it('pastes from the clipboard', async () => {
    setup()
    const { field, user } = await openKeyField()
    vi.spyOn(navigator.clipboard, 'readText').mockResolvedValue(`  ${KEY}\n`)
    await user.click(within(field).getByRole('button', { name: 'Paste key' }))
    await waitFor(() => expect(within(field).getByLabelText('Anthropic API key')).toHaveValue(KEY))
  })

  it('tests the connection with a health check', async () => {
    setup()
    const { field, user } = await openKeyField()
    await user.click(within(field).getByRole('button', { name: 'Test connection' }))
    expect(await within(field).findByText(/Connected/)).toBeInTheDocument()
    expect(server.calls('GET /api/engines/anthropic-api/health')).toHaveLength(1)
    expect(screen.getByTestId('engine-card-anthropic-api')).toHaveTextContent('Ready')
  })
})
