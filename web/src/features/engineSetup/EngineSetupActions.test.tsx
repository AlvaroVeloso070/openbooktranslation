import { act, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SettingsOut } from '@/features/settings/settingsApi'
import type { EngineHealthOut, HealthStatus } from '@/lib/api/types'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { jsonResponse } from '@/lib/testing/fixtures'
import { MockEventSource } from '@/lib/testing/mockEventSource'
import { credential, healthOut, installOut, installPlan, recipe, settingsOut, settingsRoutes } from '@/lib/testing/settings'
import { useUi } from '@/stores/ui'
import { SIGN_IN_LIMIT_MS, SIGN_IN_POLL_MS, START_LIMIT_MS, START_POLL_MS } from './hooks'

let server: ReturnType<typeof mockApi>
/** The health answers, in order; the last one repeats. */
let healths: Record<string, (HealthStatus | EngineHealthOut)[]>

function health(engine: string) {
  return () => {
    const list = healths[engine] ?? ['not_installed']
    const next = list.length > 1 ? list.shift()! : list[0]
    return typeof next === 'string' ? healthOut(engine, next, `${engine} says ${next}`) : next
  }
}

function setup(routes: Record<string, unknown> = {}, settings: Partial<SettingsOut> = {}) {
  const state = { settings: settingsOut(settings) }
  server = mockApi({
    'GET /api/projects': [],
    'GET /api/health': { status: 'ok', version: '1.4.0', engine_override: null },
    'GET /api/engines/anthropic-api/credential': credential(),
    'GET /api/engines/claude-subscription/health': health('claude-subscription'),
    'GET /api/engines/ollama/health': health('ollama'),
    'GET /api/engines/claude-subscription/install': () => jsonResponse(404, { error: { code: 'install_not_found', message: 'none' } }),
    'GET /api/engines/ollama/models/pull': () => jsonResponse(404, { error: { code: 'pull_not_found', message: 'none' } }),
    ...settingsRoutes(state),
    ...routes,
  })
}

/** Settings → Engines with `engine`'s card open, after "Check now". */
async function openCard(engine: string) {
  const app = renderApp('/')
  await screen.findByText('No books here yet')
  act(() => useUi.getState().openSettings('engines', engine))
  const dialog = await screen.findByRole('dialog', { name: 'Settings' })
  const card = await within(dialog).findByTestId(`engine-card-${engine}`)
  await app.user.click(within(card).getByRole('button', { name: 'Check now' }))
  await waitFor(() => expect(within(card).getByTestId('engine-health')).not.toHaveTextContent(/Checking|Not checked/))
  return { ...app, dialog, card }
}

const emit = (type: string, data: Record<string, unknown>) => act(() => MockEventSource.last.emit(type, { type, ...data }))

beforeEach(() => {
  resetStores()
  MockEventSource.reset()
  vi.stubGlobal('EventSource', MockEventSource)
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
  healths = {}
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('Install', () => {
  it('asks first with the exact command, then streams the installer and can cancel it', async () => {
    healths = { 'claude-subscription': ['not_installed'] }
    setup({
      'GET /api/engines/claude-subscription/install-plan': installPlan(),
      'POST /api/engines/claude-subscription/install': () => jsonResponse(202, installOut()),
      'DELETE /api/engines/claude-subscription/install': installOut({ status: 'running' }),
    })
    const { card, user } = await openCard('claude-subscription')
    expect(within(card).getByTestId('engine-health')).toHaveTextContent('Not installed')

    await user.click(within(card).getByRole('button', { name: 'Install…' }))
    const consent = await screen.findByRole('dialog', { name: 'Install Claude' })
    // Nothing ran yet: the exact command, the vendor and the documentation come first.
    expect(within(consent).getByLabelText('Install command')).toHaveTextContent("bash -c 'curl -fsSL https://claude.ai/install.sh | bash'")
    expect(within(consent).getByText('Anthropic')).toBeInTheDocument()
    expect(within(consent).getByRole('link', { name: /docs\.anthropic\.com/ })).toHaveAttribute('href', 'https://docs.anthropic.com/en/docs/claude-code/setup')
    expect(server.calls('POST /api/engines/claude-subscription/install')).toHaveLength(0)

    await user.click(within(consent).getByRole('button', { name: 'Install claude' }))
    expect(await server.calls('POST /api/engines/claude-subscription/install')[0].json()).toEqual({ recipe_id: 'claude-subscription.linux.script' })
    expect(await within(consent).findByText('Installing claude…')).toBeInTheDocument()
    expect(MockEventSource.last.url).toBe('/api/engines/claude-subscription/install/events')
    emit('line', { seq: 1, text: 'Downloading claude…' })
    emit('line', { seq: 2, text: 'Verifying…' })
    expect(within(consent).getByRole('log', { name: 'Installer output' })).toHaveTextContent('Downloading claude… Verifying…')

    await user.click(within(consent).getByRole('button', { name: 'Cancel install' }))
    expect(server.calls('DELETE /api/engines/claude-subscription/install')).toHaveLength(1)
    emit('finished', { seq: 3, status: 'cancelled', exit_code: null, message: 'The install was cancelled.' })
    expect(await within(consent).findByText('The install was cancelled.')).toBeInTheDocument()
    expect(MockEventSource.last.readyState).toBe(MockEventSource.CLOSED)

    // Try again goes back to the consent step.
    await user.click(within(consent).getByRole('button', { name: 'Try again' }))
    expect(within(consent).getByRole('button', { name: 'Install claude' })).toBeInTheDocument()
  })

  it('checks the engine after a successful install, which then offers the sign-in', async () => {
    healths = { 'claude-subscription': ['not_installed', 'auth_required'] }
    setup({
      'GET /api/engines/claude-subscription/install-plan': installPlan(),
      'POST /api/engines/claude-subscription/install': () => jsonResponse(202, installOut()),
    })
    const { card, user } = await openCard('claude-subscription')
    await user.click(within(card).getByRole('button', { name: 'Install…' }))
    const consent = await screen.findByRole('dialog', { name: 'Install Claude' })
    await user.click(within(consent).getByRole('button', { name: 'Install claude' }))
    await within(consent).findByText('Installing claude…')
    emit('finished', { seq: 1, status: 'succeeded', exit_code: 0, message: 'Installed.', tool_path: '/home/me/.local/bin/claude' })
    expect(await within(consent).findByText('claude is installed.')).toBeInTheDocument()

    await user.keyboard('{Escape}')
    await waitFor(() => expect(within(card).getByTestId('engine-health')).toHaveTextContent('Needs sign-in'))
    expect(within(card).getByRole('button', { name: 'Open sign-in window' })).toBeInTheDocument()
    expect(within(card).queryByRole('button', { name: 'Install…' })).toBeNull()
  })

  it('installs a prerequisite first, then offers the engine’s own installer', async () => {
    const node = recipe({ id: 'node.macos.brew', engine_id: 'node', tool: 'node', vendor: 'Homebrew', method: 'brew', command: 'brew install node' })
    const gemini = recipe({
      id: 'gemini-cli.macos.npm',
      engine_id: 'gemini-cli',
      tool: 'gemini',
      vendor: 'Google',
      method: 'npm',
      command: 'npm install -g @google/gemini-cli',
    })
    const plans = [installPlan({ recipe: node, next_recipe: gemini }), installPlan({ recipe: gemini })]
    healths = { 'claude-subscription': ['not_installed'] }
    setup({
      'GET /api/engines/claude-subscription/install-plan': () => (plans.length > 1 ? plans.shift() : plans[0]),
      'POST /api/engines/claude-subscription/install': () => jsonResponse(202, installOut({ recipe: node })),
    })
    const { card, user } = await openCard('claude-subscription')
    await user.click(within(card).getByRole('button', { name: 'Install…' }))
    const consent = await screen.findByRole('dialog', { name: 'Install Claude' })
    expect(await within(consent).findByText(/needs/)).toHaveTextContent('Claude needs node first.')
    expect(within(consent).getByLabelText('Install command')).toHaveTextContent('brew install node')
    await user.click(within(consent).getByRole('button', { name: 'Install node' }))
    await within(consent).findByText('Installing node…')
    emit('finished', { seq: 1, status: 'succeeded', exit_code: 0, message: 'Installed.' })

    expect(await within(consent).findByText('Node.js is installed. Next, install Claude.')).toBeInTheDocument()
    expect(within(consent).getByLabelText('Install command')).toHaveTextContent('npm install -g @google/gemini-cli')
    expect(server.calls('GET /api/engines/claude-subscription/install-plan')).toHaveLength(2)
  })

  it('opens a terminal for a terminal recipe, or shows the command when it cannot', async () => {
    const terminal = recipe({ mode: 'terminal', method: 'winget', command: 'winget install Anthropic.ClaudeCode' })
    const answers = [installOut({ id: null, recipe: terminal, status: 'not_opened', message: 'No terminal could be opened.' })]
    healths = { 'claude-subscription': ['not_installed'] }
    setup({
      'GET /api/engines/claude-subscription/install-plan': installPlan({ recipe: terminal }),
      'POST /api/engines/claude-subscription/install': () => jsonResponse(202, answers[0]),
    })
    const { card, user } = await openCard('claude-subscription')
    await user.click(within(card).getByRole('button', { name: 'Install…' }))
    const consent = await screen.findByRole('dialog', { name: 'Install Claude' })
    expect(await within(consent).findByText(/opens in a terminal window/)).toBeInTheDocument()
    await user.click(within(consent).getByRole('button', { name: 'Open the installer' }))
    expect(await within(consent).findByText(/No terminal window could be opened/)).toBeInTheDocument()
    expect(within(consent).getByLabelText('Install command')).toHaveTextContent('winget install Anthropic.ClaudeCode')
    expect(MockEventSource.instances).toHaveLength(0)

    answers[0] = installOut({ id: null, recipe: terminal, status: 'terminal_opened' })
    await user.click(within(consent).getByRole('button', { name: 'Back' }))
    await user.click(within(consent).getByRole('button', { name: 'Open the installer' }))
    expect(await within(consent).findByText(/A terminal window opened with the installer/)).toBeInTheDocument()
    expect(within(consent).getByRole('button', { name: 'Check again' })).toBeInTheDocument()
  })

  it('links to the instructions when nothing can be installed here, and re-plans when the plan changed', async () => {
    healths = { 'claude-subscription': ['not_installed'] }
    let manual = false
    setup({
      'GET /api/engines/claude-subscription/install-plan': () =>
        manual
          ? installPlan({ status: 'manual', recipe: null, manual_url: 'https://nodejs.org/en/download', message: 'Install Node.js 20 or newer first.' })
          : installPlan(),
      'POST /api/engines/claude-subscription/install': () => {
        manual = true
        return jsonResponse(409, { error: { code: 'plan_changed', message: 'the install plan has changed' } })
      },
    })
    const { card, user } = await openCard('claude-subscription')
    await user.click(within(card).getByRole('button', { name: 'Install…' }))
    const consent = await screen.findByRole('dialog', { name: 'Install Claude' })
    await user.click(await within(consent).findByRole('button', { name: 'Install claude' }))
    expect(await within(consent).findByText('Install Node.js 20 or newer first.')).toBeInTheDocument()
    expect(within(consent).getByRole('link', { name: /Open the install instructions/ })).toHaveAttribute('href', 'https://nodejs.org/en/download')
  })

  it('shows the documented command as text with Show command', async () => {
    healths = { 'claude-subscription': ['not_installed'] }
    setup({ 'GET /api/engines/claude-subscription/install-plan': installPlan() })
    const { card, user } = await openCard('claude-subscription')
    await user.click(within(card).getByRole('button', { name: 'Show command' }))
    const fallback = within(card).getByTestId('setup-fallback')
    expect(await within(fallback).findByLabelText('Install command')).toHaveTextContent('curl -fsSL https://claude.ai/install.sh | bash')
    // The registry's setup hint stays as the textual fallback.
    expect(fallback).toHaveTextContent('Install Claude Code so that claude is on your PATH')
    await user.click(within(card).getByRole('button', { name: 'Hide command' }))
    expect(within(card).queryByTestId('setup-fallback')).toBeNull()
  })
})

describe('Sign in', () => {
  const login = { engine: 'claude-subscription', opened: true, command: '/home/me/.local/bin/claude', terminal: 'gnome-terminal', instructions: 'Type /login.' }

  it('opens the sign-in window, checks every 5 seconds and stops once the engine is ready', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    healths = { 'claude-subscription': ['auth_required', 'auth_required', 'auth_required', 'ok'] }
    setup({ 'POST /api/engines/claude-subscription/login': login })
    const { card, user } = await openCard('claude-subscription')
    const fresh = () => server.calls('GET /api/engines/claude-subscription/health').filter((r) => r.url.includes('fresh=true')).length

    await user.click(within(card).getByRole('button', { name: 'Open sign-in window' }))
    expect(await within(card).findByText('Waiting for you to sign in…')).toBeInTheDocument()
    expect(within(card).getByText(/A terminal window opened\. Type \/login\./)).toBeInTheDocument()
    expect(fresh()).toBe(0)
    await act(() => vi.advanceTimersByTimeAsync(SIGN_IN_POLL_MS))
    expect(fresh()).toBe(1)
    await act(() => vi.advanceTimersByTimeAsync(SIGN_IN_POLL_MS))
    expect(fresh()).toBe(2)
    await act(() => vi.advanceTimersByTimeAsync(SIGN_IN_POLL_MS))

    await waitFor(() => expect(within(card).getByTestId('engine-health')).toHaveTextContent('Ready'))
    expect(await screen.findByText('Claude (your subscription) is ready')).toBeInTheDocument()
    expect(within(card).getByText('Signed in. Claude is ready.')).toBeInTheDocument()
    expect(within(card).queryByText('Waiting for you to sign in…')).toBeNull()
    await act(() => vi.advanceTimersByTimeAsync(SIGN_IN_POLL_MS * 4))
    expect(fresh()).toBe(3)
  })

  it('stops checking on Cancel', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    healths = { 'claude-subscription': ['auth_required'] }
    setup({ 'POST /api/engines/claude-subscription/login': { ...login, opened: false, terminal: null } })
    const { card, user } = await openCard('claude-subscription')
    const fresh = () => server.calls('GET /api/engines/claude-subscription/health').filter((r) => r.url.includes('fresh=true')).length

    await user.click(within(card).getByRole('button', { name: 'Open sign-in window' }))
    // No terminal: the command to run by hand.
    expect(await within(card).findByText(/No terminal window could be opened/)).toBeInTheDocument()
    expect(within(card).getByLabelText('Sign-in command')).toHaveTextContent('/home/me/.local/bin/claude')
    await act(() => vi.advanceTimersByTimeAsync(SIGN_IN_POLL_MS))
    expect(fresh()).toBe(1)

    await user.click(within(card).getByRole('button', { name: 'Cancel' }))
    expect(within(card).queryByText('Waiting for you to sign in…')).toBeNull()
    await act(() => vi.advanceTimersByTimeAsync(SIGN_IN_POLL_MS * 5))
    expect(fresh()).toBe(1)
    expect(within(card).getByRole('button', { name: 'Open sign-in window' })).toBeInTheDocument()
  })

  it('gives up after 10 minutes, and Check again asks at once', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    healths = { 'claude-subscription': ['auth_required'] }
    setup({ 'POST /api/engines/claude-subscription/login': login })
    const { card, user } = await openCard('claude-subscription')
    await user.click(within(card).getByRole('button', { name: 'Open sign-in window' }))
    await within(card).findByText('Waiting for you to sign in…')
    const group = within(card).getByRole('group', { name: 'Sign in to Claude' })
    await user.click(within(group).getByRole('button', { name: 'Check again' }))
    await act(() => vi.advanceTimersByTimeAsync(SIGN_IN_LIMIT_MS))
    expect(await within(card).findByText(/Still not signed in after 10 minutes/)).toBeInTheDocument()
    const fresh = server.calls('GET /api/engines/claude-subscription/health').filter((r) => r.url.includes('fresh=true')).length
    expect(fresh).toBe(SIGN_IN_LIMIT_MS / SIGN_IN_POLL_MS + 1)

    healths['claude-subscription'] = ['ok']
    await user.click(within(within(card).getByRole('group', { name: 'Sign in to Claude' })).getByRole('button', { name: 'Check again' }))
    await waitFor(() => expect(within(card).getByTestId('engine-health')).toHaveTextContent('Ready'))
  })

  it('says why the window could not open', async () => {
    healths = { 'claude-subscription': ['auth_required'] }
    setup({
      'POST /api/engines/claude-subscription/login': () =>
        jsonResponse(409, { error: { code: 'engine_not_installed', message: '`claude` was not found; install it first' } }),
    })
    const { card, user } = await openCard('claude-subscription')
    await user.click(within(card).getByRole('button', { name: 'Open sign-in window' }))
    expect(await within(card).findByText('`claude` was not found; install it first')).toBeInTheDocument()
    expect(toast.error).not.toHaveBeenCalled()
  })
})

describe('Ollama model', () => {
  const recommended = { name: 'gemma4:e4b', size: '6.6 GB', description: 'A small model for many languages.', installed: false }

  it('downloads the recommended model with progress', async () => {
    healths = { ollama: [healthOut('ollama', 'error', 'Ollama is running, but no model is installed.'), 'ok'] }
    let have = false
    setup({
      'GET /api/engines/ollama/models/recommended': () => ({ ...recommended, installed: have }),
      'POST /api/engines/ollama/models/pull': () =>
        jsonResponse(202, { id: 'p1', name: 'gemma4:e4b', status: 'running', message: null, started_at: '2026-12-05T10:00:00Z', finished_at: null }),
    })
    const { card, user } = await openCard('ollama')
    expect(within(card).getByText('Ollama is running, but no model is installed.')).toBeInTheDocument()
    await user.click(await within(card).findByRole('button', { name: 'Download gemma4:e4b' }))
    expect(await server.calls('POST /api/engines/ollama/models/pull')[0].json()).toEqual({ name: 'gemma4:e4b' })
    const bar = await within(card).findByRole('progressbar', { name: 'Downloading gemma4:e4b' })
    expect(MockEventSource.last.url).toBe('/api/engines/ollama/models/pull/events')
    emit('progress', { seq: 1, status: 'pulling sha256:abc', digest: 'sha256:abc', total: 1000, completed: 250 })
    expect(bar).toHaveAttribute('aria-valuenow', '25')
    expect(within(card).getByText(/pulling sha256:abc · 25%/)).toBeInTheDocument()

    have = true
    emit('finished', { seq: 2, status: 'succeeded', message: 'Downloaded gemma4:e4b.' })
    await waitFor(() => expect(within(card).getByTestId('engine-health')).toHaveTextContent('Ready'))
    expect(await within(card).findByText(/gemma4:e4b is downloaded/)).toBeInTheDocument()
    expect(server.calls('GET /api/engines/ollama/models').length).toBeGreaterThan(1)
  })

  it('says when Ollama is not running, and can cancel a download', async () => {
    healths = { ollama: [healthOut('ollama', 'error', 'No model.')] }
    const answers: { name: string; size: string; description: string; installed: boolean | null }[] = [{ ...recommended, installed: null }]
    setup({
      'GET /api/engines/ollama/models/recommended': () => answers[0],
      'POST /api/engines/ollama/models/pull': () =>
        jsonResponse(202, { id: 'p1', name: 'gemma4:e4b', status: 'running', message: null, started_at: '2026-12-05T10:00:00Z', finished_at: null }),
      'DELETE /api/engines/ollama/models/pull': {
        id: 'p1',
        name: 'gemma4:e4b',
        status: 'running',
        message: null,
        started_at: '2026-12-05T10:00:00Z',
        finished_at: null,
      },
    })
    const { card, user } = await openCard('ollama')
    expect(await within(card).findByText(/Ollama is not running, so it cannot download a model/)).toBeInTheDocument()
    answers[0] = recommended
    await user.click(within(card).getAllByRole('button', { name: 'Check again' })[0])
    await user.click(await within(card).findByRole('button', { name: 'Download gemma4:e4b' }))
    await user.click(await within(card).findByRole('button', { name: 'Cancel download' }))
    expect(server.calls('DELETE /api/engines/ollama/models/pull')).toHaveLength(1)
    emit('finished', { seq: 1, status: 'cancelled', message: 'The download was cancelled.' })
    expect(await within(card).findByText('The download was cancelled.')).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Download gemma4:e4b' })).toBeInTheDocument()
  })

  it('downloads any model by name once Ollama is ready', async () => {
    healths = { ollama: ['ok'] }
    setup({
      'GET /api/engines/ollama/models/recommended': { ...recommended, installed: true },
      'POST /api/engines/ollama/models/pull': () =>
        jsonResponse(202, { id: 'p2', name: 'qwen3:8b', status: 'running', message: null, started_at: '2026-12-05T10:00:00Z', finished_at: null }),
    })
    const { card, user } = await openCard('ollama')
    expect(await within(card).findByText(/The recommended model,/)).toBeInTheDocument()
    expect(within(card).queryByRole('button', { name: 'Download gemma4:e4b' })).not.toBeInTheDocument()
    const library = within(card).getByRole('link', { name: /See the available models on ollama\.com/ })
    expect(library).toHaveAttribute('href', 'https://ollama.com/library')
    expect(library).toHaveAttribute('target', '_blank')
    const field = within(card).getByLabelText('Download a model')
    const download = within(card).getByRole('button', { name: 'Download' })
    expect(download).toBeDisabled()
    await user.type(field, 'bad name!')
    expect(download).toBeDisabled()
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(within(card).getByText(/Not a model name/)).toBeInTheDocument()
    // The link stays while the name is being fixed.
    expect(within(card).getByRole('link', { name: /See the available models on ollama\.com/ })).toBeInTheDocument()
    await user.clear(field)
    await user.type(field, ' qwen3:8b {Enter}')
    expect(await server.calls('POST /api/engines/ollama/models/pull')[0].json()).toEqual({ name: 'qwen3:8b' })
    const bar = await within(card).findByRole('progressbar', { name: 'Downloading qwen3:8b' })
    emit('progress', { seq: 1, status: 'pulling sha256:def', digest: 'sha256:def', total: 200, completed: 100 })
    expect(bar).toHaveAttribute('aria-valuenow', '50')
    const before = server.calls('GET /api/engines/ollama/models').length
    emit('finished', { seq: 2, status: 'succeeded', message: 'Downloaded qwen3:8b.' })
    expect(await within(card).findByText(/qwen3:8b is downloaded/)).toBeInTheDocument()
    await waitFor(() => expect(server.calls('GET /api/engines/ollama/models').length).toBeGreaterThan(before))
    // Another download can start right away.
    expect(within(card).getByLabelText('Download a model')).toHaveValue('')
  })

  it('shows why a download could not start', async () => {
    healths = { ollama: ['ok'] }
    setup({
      'GET /api/engines/ollama/models/recommended': { ...recommended, installed: true },
      'POST /api/engines/ollama/models/pull': () => jsonResponse(409, { error: { code: 'pull_running', message: 'gemma4:e4b is already downloading' } }),
    })
    const { card, user } = await openCard('ollama')
    await user.type(await within(card).findByLabelText('Download a model'), 'llama3.2:3b')
    await user.click(within(card).getByRole('button', { name: 'Download' }))
    expect(await within(card).findByText('gemma4:e4b is already downloading')).toBeInTheDocument()
    expect(within(card).getByLabelText('Download a model')).toBeInTheDocument()
  })
})

describe('Start Ollama', () => {
  const stopped = healthOut('ollama', 'error', 'Ollama is installed (/usr/local/bin/ollama) but not running.', 'Start Ollama, then check again.', true)
  const started = { engine: 'ollama', started: true, command: '/usr/local/bin/ollama serve', message: 'Ollama is starting.' }
  const recommendedModel = { name: 'gemma4:e4b', size: '6.6 GB', description: 'Gemma 4 E4B by Google.', installed: false }
  const fresh = () => server.calls('GET /api/engines/ollama/health').filter((r) => r.url.includes('fresh=true')).length

  it('starts Ollama when it is installed but not running, then waits until it answers', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    healths = { ollama: [stopped, stopped, healthOut('ollama', 'error', 'Ollama is running, but no model is installed.')] }
    setup({ 'POST /api/engines/ollama/start': started, 'GET /api/engines/ollama/models/recommended': recommendedModel })
    const { card, user } = await openCard('ollama')
    expect(within(card).getByText(/The app can open it for you/)).toBeInTheDocument()
    expect(within(card).queryByRole('button', { name: 'Install…' })).toBeNull()
    expect(within(card).queryByLabelText('Download a model')).toBeNull()

    await user.click(within(card).getByRole('button', { name: 'Start Ollama' }))
    expect(await within(card).findByText('Starting Ollama…')).toBeInTheDocument()
    expect(server.calls('POST /api/engines/ollama/start')).toHaveLength(1)
    await act(() => vi.advanceTimersByTimeAsync(START_POLL_MS))
    expect(fresh()).toBe(1)
    expect(within(card).getByText('Starting Ollama…')).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(START_POLL_MS))

    expect(await screen.findByText('Ollama is running.')).toBeInTheDocument()
    expect(await within(card).findByRole('button', { name: 'Download gemma4:e4b' })).toBeInTheDocument()
    expect(within(card).queryByRole('button', { name: 'Start Ollama' })).toBeNull()
    await act(() => vi.advanceTimersByTimeAsync(START_POLL_MS * 5))
    expect(fresh()).toBe(2)
  })

  it('shows the command when the app cannot start it', async () => {
    healths = { ollama: [stopped] }
    setup({
      'POST /api/engines/ollama/start': {
        engine: 'ollama',
        started: false,
        command: 'sudo systemctl start ollama',
        message: 'Ollama runs as a system service here. Start it in a terminal with this command (it asks for your password).',
      },
    })
    const { card, user } = await openCard('ollama')
    await user.click(within(card).getByRole('button', { name: 'Start Ollama' }))
    expect(await within(card).findByText(/Ollama runs as a system service here/)).toBeInTheDocument()
    expect(within(card).getByLabelText('Command to start Ollama')).toHaveTextContent('sudo systemctl start ollama')
    expect(within(card).queryByText('Starting Ollama…')).toBeNull()
    expect(fresh()).toBe(0)
  })

  it('gives up after 30 seconds, and Check again asks at once', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    healths = { ollama: [stopped] }
    setup({ 'POST /api/engines/ollama/start': started, 'GET /api/engines/ollama/models/recommended': recommendedModel })
    const { card, user } = await openCard('ollama')
    await user.click(within(card).getByRole('button', { name: 'Start Ollama' }))
    await within(card).findByText('Starting Ollama…')
    await act(() => vi.advanceTimersByTimeAsync(START_LIMIT_MS))
    expect(await within(card).findByText(/Ollama did not answer within 30 seconds/)).toBeInTheDocument()

    healths.ollama = [healthOut('ollama', 'ok', 'Ollama is running.')]
    const group = within(card).getByRole('group', { name: 'Start Ollama' })
    await user.click(within(group).getByRole('button', { name: 'Check again' }))
    await waitFor(() => expect(within(card).getByTestId('engine-health')).toHaveTextContent('Ready'))
  })

  it('says why Ollama could not be started', async () => {
    healths = { ollama: [stopped] }
    setup({
      'POST /api/engines/ollama/start': () =>
        jsonResponse(409, { error: { code: 'engine_not_installed', message: '`ollama` was not found; install it first' } }),
    })
    const { card, user } = await openCard('ollama')
    await user.click(within(card).getByRole('button', { name: 'Start Ollama' }))
    expect(await within(card).findByText('`ollama` was not found; install it first')).toBeInTheDocument()
    expect(toast.error).not.toHaveBeenCalled()
  })
})
