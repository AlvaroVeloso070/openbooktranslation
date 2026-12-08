import { act, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { SIGN_IN_POLL_MS } from '@/features/engineSetup/hooks'
import { useLocale } from '@/i18n'
import type { SettingsOut } from '@/features/settings/settingsApi'
import type { EngineHealthOut, HealthStatus } from '@/lib/api/types'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { jsonResponse } from '@/lib/testing/fixtures'
import { MockEventSource } from '@/lib/testing/mockEventSource'
import { credential, healthOut, installOut, installPlan, settingsOut, settingsRoutes } from '@/lib/testing/settings'
import { ADD_BOOK_INPUT_ID, useUi } from '@/stores/ui'

let server: ReturnType<typeof mockApi>
let state: { settings: SettingsOut }
let healths: Record<string, (HealthStatus | EngineHealthOut)[]>

function health(engine: string) {
  return () => {
    const list = healths[engine] ?? ['not_installed']
    const next = list.length > 1 ? list.shift()! : list[0]
    return typeof next === 'string' ? healthOut(engine, next, `${engine}: ${next}`) : next
  }
}

const notFound = (code: string) => () => jsonResponse(404, { error: { code, message: 'none' } })

function setup(settings: Partial<SettingsOut> = {}, routes: Record<string, unknown> = {}) {
  state = { settings: settingsOut({ onboarding_completed: false, updates: { auto: null, last_check: null }, ...settings }) }
  server = mockApi({
    'GET /api/projects': [],
    'GET /api/health': { status: 'ok', version: '1.4.0', engine_override: null },
    'GET /api/engines/anthropic-api/credential': credential(),
    'GET /api/engines/claude-subscription/health': health('claude-subscription'),
    'GET /api/engines/anthropic-api/health': health('anthropic-api'),
    'GET /api/engines/ollama/health': health('ollama'),
    'GET /api/engines/claude-subscription/install': notFound('install_not_found'),
    'GET /api/engines/ollama/models/pull': notFound('pull_not_found'),
    ...settingsRoutes(state),
    ...routes,
  })
}

/** The bodies sent with `PUT /api/settings`, in order. */
const puts = () => Promise.all(server.calls('PUT /api/settings').map((r) => r.clone().json() as Promise<Record<string, unknown>>))
const assistant = () => screen.findByRole('dialog', { name: 'Set up OpenBookTranslation' })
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

describe('first start', () => {
  it('opens on the first start and closing it counts as done', async () => {
    setup()
    const { user } = renderApp('/')
    const dialog = await assistant()
    expect(within(dialog).getByRole('heading', { name: 'Welcome to OpenBookTranslation' })).toBeInTheDocument()
    expect(within(dialog).getByRole('list', { name: 'Setup steps' })).toBeInTheDocument()
    expect(within(dialog).getByText('Step 1 of 7')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Not now' }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Set up OpenBookTranslation' })).toBeNull())
    await waitFor(async () => expect(await puts()).toEqual([{ onboarding_completed: true }]))
  })

  it('switches to the language picked on the welcome step at once', async () => {
    setup()
    const { user } = renderApp('/')
    const dialog = await assistant()
    await user.click(within(dialog).getByRole('radio', { name: 'Português' }))
    expect(useLocale.getState().locale).toBe('pt')
    expect(within(dialog).getByRole('heading', { name: 'Boas-vindas ao OpenBookTranslation' })).toBeInTheDocument()
    expect(within(dialog).getByText(/^Ele traduz livros inteiros/)).toBeInTheDocument()
    expect(within(dialog).getByRole('list', { name: 'Etapas da configuração' })).toBeInTheDocument()
    expect(within(dialog).getByText('Etapa 1 de 7')).toBeInTheDocument()
    expect(within(dialog).queryByRole('heading', { name: 'Welcome to OpenBookTranslation' })).toBeNull()
    expect(screen.getByRole('dialog', { name: 'Configurar o OpenBookTranslation' })).toBe(dialog)

    // The next step speaks Portuguese too, with the engines' statuses.
    await user.click(within(dialog).getByRole('button', { name: 'Começar' }))
    expect(await within(dialog).findByRole('heading', { name: 'Qual IA você já usa?' })).toBeInTheDocument()
    expect(within(dialog).getByRole('radio', { name: /^Claude Pro ou Max/ })).toBeInTheDocument()
    await waitFor(() => expect(within(dialog).getByTestId('choice-claude-subscription')).toHaveTextContent('Não instalado'))
    expect(within(dialog).getByRole('button', { name: 'Pular esta etapa' })).toBeInTheDocument()

    // And back to English.
    await user.click(within(dialog).getByRole('button', { name: 'Voltar' }))
    await user.click(await within(dialog).findByRole('radio', { name: 'English' }))
    expect(within(dialog).getByRole('heading', { name: 'Welcome to OpenBookTranslation' })).toBeInTheDocument()
  })

  it('does not open once onboarding is done, nor when the settings cannot be read', async () => {
    setup({ onboarding_completed: true })
    renderApp('/')
    await screen.findByText('No books here yet')
    await waitFor(() => expect(server.calls('GET /api/settings')).toHaveLength(1))
    expect(screen.queryByRole('dialog', { name: 'Set up OpenBookTranslation' })).toBeNull()

    resetStores()
    setup({}, { 'GET /api/settings': () => jsonResponse(500, { error: { code: 'internal', message: 'Boom' } }) })
    renderApp('/')
    await screen.findAllByText('No books here yet')
    await waitFor(() => expect(server.calls('GET /api/settings')).toHaveLength(1))
    expect(screen.queryByRole('dialog', { name: 'Set up OpenBookTranslation' })).toBeNull()
  })
})

describe('the steps', () => {
  it('walks through choosing, installing, signing in, the update question and done', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    healths = { 'claude-subscription': ['not_installed', 'auth_required', 'ok'], 'anthropic-api': ['auth_required'], ollama: ['not_installed'] }
    setup(
      {},
      {
        'GET /api/engines/claude-subscription/install-plan': installPlan(),
        'POST /api/engines/claude-subscription/install': () => jsonResponse(202, installOut()),
        'POST /api/engines/claude-subscription/login': {
          engine: 'claude-subscription',
          opened: true,
          command: 'claude',
          terminal: 'gnome-terminal',
          instructions: 'Type /login.',
        },
      },
    )
    const { user } = renderApp('/')
    const dialog = await assistant()
    await user.click(within(dialog).getByRole('button', { name: 'Get started' }))

    // 2. Live status on each card; nothing is ready, so nothing is preselected.
    expect(await within(dialog).findByRole('heading', { name: 'Which AI do you already use?' })).toHaveFocus()
    const claude = within(dialog).getByRole('radio', { name: /^Claude Pro or Max/ })
    await waitFor(() => expect(within(dialog).getByTestId('choice-claude-subscription')).toHaveTextContent('Not installed'))
    expect(within(dialog).getByTestId('choice-anthropic-api')).toHaveTextContent('Needs sign-in')
    expect(
      within(dialog)
        .getAllByRole('radio')
        .every((r) => !(r as HTMLInputElement).checked),
    ).toBe(true)
    expect(within(dialog).getByRole('button', { name: 'Skip this step' })).toBeEnabled()
    await user.click(claude)
    expect(claude).toBeChecked()
    await user.click(within(dialog).getByRole('button', { name: 'Continue' }))

    // 3. Install: the consent, then the live log.
    expect(await within(dialog).findByRole('heading', { name: 'Install Claude' })).toBeInTheDocument()
    expect(await within(dialog).findByLabelText('Install command')).toHaveTextContent('curl -fsSL https://claude.ai/install.sh | bash')
    expect(within(dialog).getByRole('button', { name: 'Skip this step' })).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Install claude' }))
    await within(dialog).findByText('Installing claude…')
    emit('line', { seq: 1, text: 'Installing Claude…' })
    expect(within(dialog).getByRole('log', { name: 'Installer output' })).toHaveTextContent('Installing Claude…')
    emit('finished', { seq: 2, status: 'succeeded', exit_code: 0, message: 'Installed.' })
    await user.click(await within(dialog).findByRole('button', { name: 'Continue' }))

    // 4. Sign in: the window, then the wait until the engine is ready.
    expect(await within(dialog).findByRole('heading', { name: 'Sign in to Claude' })).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Open sign-in window' }))
    expect(await within(dialog).findByText('Waiting for you to sign in…')).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(SIGN_IN_POLL_MS))
    expect(await within(dialog).findByText('Signed in. Claude is ready.')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Continue' }))

    // 5. Meaning checks: nothing is ready here (no answer from /api/embeddings), so nothing is preselected.
    expect(await within(dialog).findByRole('heading', { name: 'Also check the meaning?' })).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Skip this step' }))

    // 6. Updates.
    expect(await within(dialog).findByRole('heading', { name: 'Check for updates automatically?' })).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'No, only when I ask' }))
    await waitFor(async () => expect(await puts()).toEqual([{ updates: { auto: false } }]))

    // 7. Done: the engine becomes the default, with its default model.
    expect(await within(dialog).findByRole('heading', { name: 'You’re all set' })).toBeInTheDocument()
    expect(within(dialog).getByRole('switch', { name: 'Use Claude for new books' })).toBeChecked()
    expect(within(dialog).getByText('Step 7 of 7')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Finish' }))
    await waitFor(async () =>
      expect((await puts())[1]).toEqual({ onboarding_completed: true, default_engine: 'claude-subscription', default_model: 'claude-opus-5-5' }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Set up OpenBookTranslation' })).toBeNull())
  })

  it('preselects a ready engine and goes straight to the end; Back returns', async () => {
    healths = { 'claude-subscription': ['not_installed'], 'anthropic-api': ['ok'], ollama: ['not_installed'] }
    setup({ updates: { auto: true, last_check: null } })
    const { user } = renderApp('/')
    const dialog = await assistant()
    await user.click(within(dialog).getByRole('button', { name: 'Get started' }))
    const api = await within(dialog).findByRole('radio', { name: /^An Anthropic API key/ })
    await waitFor(() => expect(api).toBeChecked())
    expect(within(dialog).getByTestId('choice-anthropic-api')).toHaveTextContent('Ready')

    // Ready, and the update question was answered before: the meaning checks, then Done.
    await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
    expect(await within(dialog).findByRole('heading', { name: 'Also check the meaning?' })).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Skip this step' }))
    expect(await within(dialog).findByRole('heading', { name: 'You’re all set' })).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Back' }))
    await user.click(within(dialog).getByRole('button', { name: 'Back' }))
    expect(await within(dialog).findByRole('heading', { name: 'Which AI do you already use?' })).toBeInTheDocument()
    expect(within(dialog).getByRole('radio', { name: /^An Anthropic API key/ })).toBeChecked()
  })

  it('asks for the API key, or offers the Ollama model, as the sign-in step', async () => {
    healths = { 'claude-subscription': ['not_installed'], 'anthropic-api': ['auth_required'], ollama: [healthOut('ollama', 'error', 'No model.')] }
    setup(
      { updates: { auto: false, last_check: null } },
      { 'GET /api/engines/ollama/models/recommended': { name: 'gemma4:e4b', size: '6.6 GB', description: 'Small.', installed: true } },
    )
    const { user } = renderApp('/')
    const dialog = await assistant()
    await user.click(within(dialog).getByRole('button', { name: 'Get started' }))
    await user.click(await within(dialog).findByRole('radio', { name: /^An Anthropic API key/ }))
    await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Continue' })).toBeEnabled())
    await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
    expect(await within(dialog).findByRole('heading', { name: 'Add your API key' })).toBeInTheDocument()
    expect(await within(dialog).findByLabelText('Anthropic API key')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Back' }))
    await user.click(await within(dialog).findByRole('radio', { name: /^Free and offline/ }))
    await waitFor(() => expect(within(dialog).getByTestId('choice-ollama')).toHaveTextContent('Needs a model'))
    await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
    expect(await within(dialog).findByRole('heading', { name: 'Download a model' })).toBeInTheDocument()
    expect(await within(dialog).findByText(/gemma4:e4b is downloaded/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Skip this step' }))
    await user.click(await within(dialog).findByRole('button', { name: 'Skip this step' })) // meaning checks
    // The downloaded model becomes the default one with Ollama.
    expect(await within(dialog).findByText(/Ollama is not ready yet/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Finish' }))
    await waitFor(async () => expect(await puts()).toEqual([{ onboarding_completed: true, default_engine: 'ollama', default_model: 'gemma4:e4b' }]))
  })

  it('can skip everything, and Add a book opens the file picker', async () => {
    healths = { 'claude-subscription': ['not_installed'], 'anthropic-api': ['auth_required'], ollama: ['not_installed'] }
    setup()
    const { user } = renderApp('/')
    const dialog = await assistant()
    await user.click(within(dialog).getByRole('button', { name: 'Get started' }))
    await user.click(await within(dialog).findByRole('button', { name: 'Skip this step' }))
    expect(await within(dialog).findByRole('heading', { name: 'Check for updates automatically?' })).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Skip this step' }))
    expect(await within(dialog).findByText(/No engine was chosen/)).toBeInTheDocument()
    const picker = vi.spyOn(document.getElementById(ADD_BOOK_INPUT_ID)!, 'click').mockImplementation(() => {})
    await user.click(within(dialog).getByRole('button', { name: 'Add a book' }))
    expect(picker).toHaveBeenCalledTimes(1)
    await waitFor(async () => expect(await puts()).toEqual([{ onboarding_completed: true }]))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Set up OpenBookTranslation' })).toBeNull())
  })
})

describe('reopening', () => {
  it('opens from the command palette and from Settings → Engines', async () => {
    healths = { 'claude-subscription': ['not_installed'], 'anthropic-api': ['auth_required'], ollama: ['not_installed'] }
    setup({ onboarding_completed: true })
    const { user } = renderApp('/')
    await screen.findByText('No books here yet')
    act(() => useUi.getState().set({ paletteOpen: true }))
    await user.click(await screen.findByRole('option', { name: /Set up an engine/ }))
    let dialog = await assistant()
    // Closing it again writes nothing: it was done already.
    await user.click(within(dialog).getByRole('button', { name: 'Not now' }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Set up OpenBookTranslation' })).toBeNull())

    act(() => useUi.getState().openSettings('engines'))
    const settings = await screen.findByRole('dialog', { name: 'Settings' })
    await user.click(await within(settings).findByRole('button', { name: 'Set up an engine…' }))
    dialog = await assistant()
    expect(screen.queryByRole('dialog', { name: 'Settings' })).toBeNull()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Set up OpenBookTranslation' })).toBeNull())
    expect(server.calls('PUT /api/settings')).toHaveLength(0)
  })
})

describe('the meaning checks step', () => {
  const MB = 1024 * 1024
  const embeddings = (extraInstalled: boolean) => ({
    extra_installed: extraInstalled,
    models_dir: '/home/reader/.cache/openbooktranslation/models',
    onnx_models: [{ name: 'paraphrase-multilingual-minilm-l12-v2', license: 'Apache-2.0', size: 127 * MB, downloaded: false, default: true }],
    ollama_default: 'bge-m3',
    ollama_suggested: ['bge-m3'],
    ollama_models: ['bge-m3:latest'],
  })

  async function toMeaning(extraInstalled: boolean, routes: Record<string, unknown> = {}) {
    healths = { 'claude-subscription': ['not_installed'], 'anthropic-api': ['ok'], ollama: ['not_installed'] }
    setup({ updates: { auto: true, last_check: null } }, { 'GET /api/embeddings': embeddings(extraInstalled), ...routes })
    const { user } = renderApp('/')
    const dialog = await assistant()
    await user.click(within(dialog).getByRole('button', { name: 'Get started' }))
    await waitFor(() => expect(within(dialog).getByRole('radio', { name: /^An Anthropic API key/ })).toBeChecked())
    await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
    expect(await within(dialog).findByRole('heading', { name: 'Also check the meaning?' })).toBeInTheDocument()
    return { user, dialog }
  }

  it('suggests the in-app model, shows its download, and saves it with the free checks on', async () => {
    const { user, dialog } = await toMeaning(true)
    await waitFor(() => expect(within(dialog).getByRole('radio', { name: /^In the app/ })).toBeChecked())
    expect(within(dialog).getByTestId('meaning-model')).toHaveTextContent('Not downloaded yet · 127.0 MB · Apache-2.0')
    expect(within(dialog).getByRole('button', { name: 'Download' })).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
    await waitFor(async () =>
      expect(await puts()).toEqual([{ pipeline_defaults: { embeddings: { provider: 'onnx', model: null }, stages: { review: { enabled: true } } } }]),
    )
    expect(await within(dialog).findByRole('heading', { name: 'You’re all set' })).toBeInTheDocument()
  })

  it('suggests Ollama when it already has the model, and Not now saves nothing', async () => {
    const { user, dialog } = await toMeaning(false)
    await waitFor(() => expect(within(dialog).getByRole('radio', { name: /^In Ollama/ })).toBeChecked())
    expect(within(dialog).getByTestId('meaning-model')).toHaveTextContent('In Ollama and ready.')

    await user.click(within(dialog).getByRole('radio', { name: /^Not now/ }))
    expect(within(dialog).queryByTestId('meaning-model')).toBeNull()
    await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
    expect(await within(dialog).findByRole('heading', { name: 'You’re all set' })).toBeInTheDocument()
    expect(server.calls('PUT /api/settings')).toHaveLength(0)
  })

  describe('without the embed add-on', () => {
    const addons = (canInstall: boolean) => ({
      can_install: canInstall,
      can_restart: true,
      addons: [
        { name: 'embed', installed: false, size: 155 * MB },
        { name: 'pdf', installed: false, size: 1024 * MB },
      ],
    })
    const routes = (canInstall = true) => ({
      'GET /api/system/addons': addons(canInstall),
      'POST /api/system/addons/embed/install': () => jsonResponse(202, { status: 'restarting' }),
    })

    /** Pick the in-app model, which needs the add-on, and go on to the last step. */
    async function inAppToDone(canInstall = true) {
      const { user, dialog } = await toMeaning(false, routes(canInstall))
      await user.click(await within(dialog).findByRole('radio', { name: /^In the app/ }))
      expect(within(dialog).getByTestId('meaning-model')).toHaveTextContent('Running a model inside the app needs the embed add-on.')
      expect(within(dialog).getByTestId('meaning-model')).not.toHaveTextContent(/uv tool|openbooktranslation\[/)
      return { user, dialog }
    }

    it('queues the install, and runs it when the assistant finishes', async () => {
      const { user, dialog } = await inAppToDone()
      const queued = await within(dialog).findByRole('switch', { name: /Install the embed add-on when I finish/ })
      expect(queued).toBeChecked()
      expect(within(dialog).queryByRole('button', { name: 'Install add-on' })).toBeNull() // not at once
      await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
      expect(await within(dialog).findByRole('heading', { name: 'You’re all set' })).toBeInTheDocument()
      expect(server.calls('POST /api/system/addons/embed/install')).toHaveLength(0)

      const picker = vi.spyOn(document.getElementById(ADD_BOOK_INPUT_ID)!, 'click').mockImplementation(() => {})
      await user.click(within(dialog).getByRole('button', { name: 'Add a book' }))
      expect(await screen.findByRole('heading', { name: 'Installing the embed add-on…' })).toBeInTheDocument()
      expect(server.calls('POST /api/system/addons/embed/install')).toHaveLength(1)
      expect(picker).not.toHaveBeenCalled() // the app restarts: no book is picked now
      expect((await puts()).at(-1)).toMatchObject({ onboarding_completed: true }) // saved before the restart
    })

    it('waits for a model download before it installs', async () => {
      const download = {
        id: 'd1',
        name: 'paraphrase-multilingual-minilm-l12-v2',
        status: 'running',
        message: null,
        started_at: '2026-12-08T10:00:00Z',
        finished_at: null,
      }
      const { user, dialog } = await toMeaning(false, { ...routes(), 'POST /api/embeddings/models/download': () => jsonResponse(202, download) })
      await user.click(await within(dialog).findByRole('radio', { name: /^In the app/ }))
      await user.click(await within(dialog).findByRole('button', { name: 'Download' }))
      await waitFor(() => expect(MockEventSource.last.url).toBe('/api/embeddings/models/download/events'))
      await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
      await user.click(await within(dialog).findByRole('button', { name: 'Finish' }))
      await waitFor(async () => expect((await puts()).at(-1)).toMatchObject({ onboarding_completed: true }))
      expect(server.calls('POST /api/system/addons/embed/install')).toHaveLength(0)

      emit('finished', { seq: 1, status: 'succeeded', message: 'Downloaded.' })
      expect(await screen.findByRole('heading', { name: 'Installing the embed add-on…' }, { timeout: 3000 })).toBeInTheDocument()
      expect(server.calls('POST /api/system/addons/embed/install')).toHaveLength(1)
    })

    it('does not install when the switch is turned off', async () => {
      const { user, dialog } = await inAppToDone()
      await user.click(await within(dialog).findByRole('switch', { name: /Install the embed add-on when I finish/ }))
      await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
      await user.click(await within(dialog).findByRole('button', { name: 'Finish' }))
      await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Set up OpenBookTranslation' })).toBeNull())
      expect(server.calls('POST /api/system/addons/embed/install')).toHaveLength(0)
      expect(useUi.getState().stopped).toBeNull()
    })

    it('does not install when the assistant is closed', async () => {
      const { user, dialog } = await inAppToDone()
      await within(dialog).findByRole('switch', { name: /Install the embed add-on when I finish/ })
      await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
      await within(dialog).findByRole('heading', { name: 'You’re all set' })
      await user.keyboard('{Escape}')
      await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Set up OpenBookTranslation' })).toBeNull())
      expect(server.calls('POST /api/system/addons/embed/install')).toHaveLength(0)
    })

    it('says in words when this copy cannot add it, and finishes without installing', async () => {
      const { user, dialog } = await inAppToDone(false)
      expect(await within(dialog).findByText(/was not installed with the installer/)).toBeInTheDocument()
      expect(within(dialog).queryByRole('switch', { name: /Install the embed add-on/ })).toBeNull()
      await user.click(within(dialog).getByRole('button', { name: 'Continue' }))
      await user.click(await within(dialog).findByRole('button', { name: 'Finish' }))
      await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Set up OpenBookTranslation' })).toBeNull())
      expect(server.calls('POST /api/system/addons/embed/install')).toHaveLength(0)
    })
  })
})
