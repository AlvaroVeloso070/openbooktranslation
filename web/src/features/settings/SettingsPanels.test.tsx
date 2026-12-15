import { act, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useLocale } from '@/i18n'
import { jsonResponse } from '@/lib/testing/fixtures'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { credential, ENGINES, settingsOut, settingsRoutes } from '@/lib/testing/settings'
import { useUi, type SettingsSection } from '@/stores/ui'
import type { SettingsOut } from './settingsApi'

let state: { settings: SettingsOut }
let server: ReturnType<typeof mockApi>

function setup(settings: Partial<SettingsOut> = {}, routes: Record<string, unknown> = {}) {
  state = { settings: settingsOut(settings) }
  server = mockApi({
    'GET /api/projects': [],
    'GET /api/health': { status: 'ok', version: '1.4.0', engine_override: null },
    'GET /api/engines/anthropic-api/credential': credential(),
    ...settingsRoutes(state),
    ...routes,
  })
}

async function openAt(section: SettingsSection, engine?: string) {
  const app = renderApp('/')
  await screen.findByText('No books here yet')
  act(() => useUi.getState().openSettings(section, engine))
  const dialog = await screen.findByRole('dialog', { name: 'Settings' })
  return { ...app, dialog }
}

/** The bodies sent with `PUT /api/settings`, in order. */
const puts = () => Promise.all(server.calls('PUT /api/settings').map((r) => r.clone().json() as Promise<Record<string, unknown>>))

async function pick(user: ReturnType<typeof renderApp>['user'], trigger: HTMLElement, option: string) {
  await user.click(trigger)
  await user.click(await screen.findByRole('option', { name: option }))
}

beforeEach(() => {
  resetStores()
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
})
afterEach(() => vi.unstubAllGlobals())

describe('Appearance', () => {
  it('switches the interface language, and the window follows at once', async () => {
    setup()
    const { dialog, user } = await openAt('appearance')
    await user.click(await within(dialog).findByRole('radio', { name: 'Español' }))
    expect(useLocale.getState().locale).toBe('es')
    expect(within(dialog).getByRole('heading', { level: 2, name: 'Apariencia' })).toBeInTheDocument()
    expect(within(dialog).getByText('Tamaño de la interfaz')).toBeInTheDocument()
    expect(within(dialog).getByRole('radio', { name: 'Igual que el sistema' })).toBeInTheDocument()
    expect(within(dialog).getByRole('navigation', { name: 'Secciones de la configuración' })).toHaveTextContent('Motores')
    expect(screen.getByRole('dialog', { name: 'Configuración' })).toBe(dialog)
    expect(within(dialog).queryByText('Interface size')).toBeNull()
  })
})

describe('Translation defaults', () => {
  it('shows the values new books get and saves changes to the settings', async () => {
    setup({ default_target_language: 'de' })
    const { dialog, user } = await openAt('translation')
    expect(await within(dialog).findByRole('combobox', { name: 'Translate into' })).toHaveTextContent('German')
    // From the "fast" preset until changed.
    expect(within(dialog).getByRole('radio', { name: 'Low' })).toHaveAttribute('aria-checked', 'true')
    expect(within(dialog).getByText(/follow the “Quick” approach/)).toBeInTheDocument()

    await user.click(within(dialog).getByRole('radio', { name: 'High' }))
    await waitFor(async () => expect(await puts()).toEqual([{ pipeline_defaults: { engine: { effort: 'high' } } }]))
    expect(within(dialog).getByRole('radio', { name: 'High' })).toHaveAttribute('aria-checked', 'true')

    await user.click(within(dialog).getByRole('radio', { name: 'Careful' }))
    await waitFor(async () => expect((await puts())[1]).toEqual({ default_preset: 'quality' }))

    // Back to the approach's values.
    await user.click(within(dialog).getByRole('button', { name: /Use the approach’s values/ }))
    await waitFor(async () => expect((await puts())[2]).toEqual({ pipeline_defaults: {} }))
    expect(within(dialog).getByRole('radio', { name: 'High' })).toHaveAttribute('aria-checked', 'true') // the "quality" preset's effort
  })

  it('checks numbers against the pipeline schema and shows the server’s field errors', async () => {
    setup(
      {},
      {
        'PUT /api/settings': () =>
          jsonResponse(422, {
            error: {
              code: 'validation_error',
              message: 'invalid settings',
              fields: [{ path: 'pipeline_defaults.stages.translate.chunk_tokens', message: 'must fit the model’s context', type: 'value_error' }],
            },
          }),
      },
    )
    const { dialog, user } = await openAt('translation')
    const chunk = await within(dialog).findByLabelText('Chunk size')
    expect(chunk).toHaveValue(1500) // the preset's
    await user.clear(chunk)
    await user.type(chunk, '0{Enter}')
    expect(await within(dialog).findByText('Enter a number from 1 to 200,000.')).toBeInTheDocument()
    expect(server.calls('PUT /api/settings')).toHaveLength(0)

    await user.clear(chunk)
    await user.type(chunk, '150000{Enter}')
    expect(await within(dialog).findByText('must fit the model’s context')).toBeInTheDocument()
    expect(await puts()).toEqual([{ pipeline_defaults: { stages: { translate: { chunk_tokens: 150000 } } } }])
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('saves the style instructions new books get, and removes them when emptied', async () => {
    setup()
    const { dialog, user } = await openAt('translation')
    const style = await within(dialog).findByLabelText('Style instructions')
    expect(style).toHaveValue('archaic') // the test presets'
    await user.clear(style)
    await user.type(style, '  Plain modern prose. ')
    await user.tab()
    await waitFor(async () => expect(await puts()).toEqual([{ pipeline_defaults: { stages: { translate: { style_prompt: 'Plain modern prose.' } } } }]))
    expect(style).toHaveValue('Plain modern prose.')
    // Not one of the approach's values: "Use the approach's values" leaves it alone.
    expect(within(dialog).getByText(/follow the “Quick” approach/)).toBeInTheDocument()

    // Leaving the field unchanged saves nothing.
    await user.click(style)
    await user.tab()
    expect(server.calls('PUT /api/settings')).toHaveLength(1)

    await user.clear(style)
    await user.tab()
    await waitFor(async () => expect(await puts()).toHaveLength(2))
    expect((await puts())[1]).toEqual({ pipeline_defaults: {} })
    await waitFor(() => expect(style).toHaveValue('archaic')) // the approach's again
  })

  it('shows the engine and model new books translate with, and links to Models', async () => {
    setup({ default_engine: 'anthropic-api', default_model: 'claude-sonnet-5-5' })
    const { dialog, user } = await openAt('translation')
    const summary = await within(dialog).findByTestId('engine-summary')
    await waitFor(() => expect(summary).toHaveTextContent('Anthropic API Claude Sonnet 5.5'))
    // First in the panel, before the target language.
    const target = within(dialog).getByRole('combobox', { name: 'Translate into' })
    expect(summary.compareDocumentPosition(target) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    // The choice itself is made in Models.
    expect(within(dialog).queryByRole('combobox', { name: 'Engine and model' })).toBeNull()
    await user.click(within(dialog).getByRole('button', { name: 'Change in Models' }))
    expect(await within(dialog).findByRole('heading', { level: 2, name: 'Models' })).toBeInTheDocument()
  })
})

describe('Models', () => {
  const quality = { pipeline_defaults: { stages: { analyze: { enabled: true }, review: { enabled: true, llm_pass: true } } } }
  const group = (dialog: HTMLElement, name: string) => within(dialog).getByRole('radiogroup', { name })

  it('picks the translation engine and model, saves them at once, and lists only engines that are set up', async () => {
    setup(
      { default_engine: 'anthropic-api', default_model: 'claude-sonnet-5-5' },
      { 'GET /api/engines': ENGINES.map((e) => (e.id === 'ollama' ? { ...e, configured: false } : e)) },
    )
    const { dialog, user } = await openAt('models')
    const select = await within(dialog).findByRole('combobox', { name: 'Translation model' })
    await waitFor(() => expect(select).toHaveTextContent('Claude Sonnet 5.5'))
    expect(select).toHaveTextContent('Anthropic API')

    await user.click(select)
    const listbox = await screen.findByRole('listbox')
    // Ollama is not set up: never offered, not even before its check answers.
    expect(within(listbox).queryByText('Ollama (local models)')).toBeNull()
    const claude = listbox.querySelector<HTMLElement>('[data-engine="claude-subscription"]')!
    await user.click(within(claude).getByRole('option', { name: /Claude Opus 5\.5/ }))

    await waitFor(async () => expect(await puts()).toEqual([{ default_engine: 'claude-subscription', default_model: 'claude-opus-5-5' }]))
    expect(await screen.findByText('New books will use Claude (your subscription)')).toBeInTheDocument()
    await waitFor(() => expect(select).toHaveTextContent('Claude (your subscription)'))
    expect(select).toHaveTextContent('Claude Opus 5.5')

    await user.click(within(dialog).getByRole('button', { name: 'Set up more engines' }))
    expect(await within(dialog).findByRole('heading', { level: 2, name: 'Engines' })).toBeInTheDocument()
  })

  it('shows three rows, the analysis and the review with “Same as translation” first', async () => {
    setup(quality)
    const { dialog } = await openAt('models')
    await within(dialog).findByRole('combobox', { name: 'Translation model' })
    expect(within(dialog).getByText('Translation', { selector: 'label' })).toBeInTheDocument()
    expect(within(dialog).getByText('Analysis', { selector: 'label' })).toBeInTheDocument()
    expect(within(dialog).getByText('Review', { selector: 'label' })).toBeInTheDocument()
    for (const name of ['Analysis model', 'Review model']) {
      expect(within(group(dialog, name)).getByRole('radio', { name: 'Same as translation' })).toHaveAttribute('aria-checked', 'true')
      expect(within(dialog).queryByRole('combobox', { name })).toBeNull()
    }
    expect(within(dialog).getByText(/follow the “Quick” approach/)).toBeInTheDocument()
  })

  it('saves another model for the review, starting from the translation model, and clears it with “Same as translation”', async () => {
    setup({ ...quality, default_engine: 'anthropic-api', default_model: 'claude-sonnet-5-5' })
    const { dialog, user } = await openAt('models')
    await within(dialog).findByRole('combobox', { name: 'Translation model' })
    await user.click(within(group(dialog, 'Review model')).getByRole('radio', { name: 'Another model' }))
    const stages = { analyze: { enabled: true }, review: { enabled: true, llm_pass: true, engine: { id: 'anthropic-api', model: 'claude-sonnet-5-5' } } }
    await waitFor(async () => expect(await puts()).toEqual([{ pipeline_defaults: { stages } }]))

    const select = await within(dialog).findByRole('combobox', { name: 'Review model' })
    await waitFor(() => expect(select).toHaveTextContent('Claude Sonnet 5.5'))
    await user.click(select)
    const claude = (await screen.findByRole('listbox')).querySelector<HTMLElement>('[data-engine="claude-subscription"]')!
    await user.click(within(claude).getByRole('option', { name: /Claude Opus 5\.5/ }))
    await waitFor(async () => expect(await puts()).toHaveLength(2))
    expect((await puts())[1]).toEqual({
      pipeline_defaults: { stages: { ...stages, review: { ...stages.review, engine: { id: 'claude-subscription', model: 'claude-opus-5-5' } } } },
    })
    // The translation row is untouched.
    expect(within(dialog).getByRole('combobox', { name: 'Translation model' })).toHaveTextContent('Anthropic API')

    await user.click(within(group(dialog, 'Review model')).getByRole('radio', { name: 'Same as translation' }))
    await waitFor(async () => expect(await puts()).toHaveLength(3))
    expect((await puts())[2]).toEqual({ pipeline_defaults: { stages: { analyze: { enabled: true }, review: { enabled: true, llm_pass: true } } } })
    expect(within(dialog).queryByRole('combobox', { name: 'Review model' })).toBeNull()
  })

  it('saves another model for the analysis too', async () => {
    setup(quality)
    const { dialog, user } = await openAt('models')
    await within(dialog).findByRole('combobox', { name: 'Translation model' })
    await user.click(within(group(dialog, 'Analysis model')).getByRole('radio', { name: 'Another model' }))
    await waitFor(async () => expect(await puts()).toHaveLength(1))
    const sent = (await puts())[0] as { pipeline_defaults: { stages: { analyze: { engine: unknown } } } }
    // The preset's engine and model (no default engine saved).
    expect(sent.pipeline_defaults.stages.analyze.engine).toEqual({ id: 'claude-subscription', model: 'claude-opus-5-5' })
  })

  it('shows a row disabled, with where to turn it on, when its stage is off', async () => {
    setup({ pipeline_defaults: { stages: { review: { enabled: true, llm_pass: false } } } })
    const { dialog, user } = await openAt('models')
    await within(dialog).findByRole('combobox', { name: 'Translation model' })
    for (const name of ['Analysis model', 'Review model']) {
      for (const radio of within(group(dialog, name)).getAllByRole('radio')) expect(radio).toBeDisabled()
    }
    expect(within(dialog).getByText(/The analysis is turned off\./)).toBeInTheDocument()
    expect(within(dialog).getByText(/The review is turned off\./)).toBeInTheDocument()
    expect(within(dialog).getByRole('combobox', { name: 'Translation model' })).toBeEnabled()
    await user.click(within(dialog).getAllByRole('button', { name: 'Turn it on in Quality checks' })[0])
    expect(await within(dialog).findByRole('heading', { level: 2, name: 'Quality checks' })).toBeInTheDocument()
  })

  it('resets the two stages to the translation model', async () => {
    setup({
      pipeline_defaults: {
        stages: { analyze: { enabled: true, engine: { id: 'claude-subscription', model: 'claude-opus-5-5' } }, review: { enabled: true, llm_pass: true } },
      },
    })
    const { dialog, user } = await openAt('models')
    expect(await within(dialog).findByRole('combobox', { name: 'Analysis model' })).toHaveTextContent('Claude Opus 5.5')
    await user.click(within(dialog).getByRole('button', { name: /Use the approach’s values/ }))
    await waitFor(async () =>
      expect(await puts()).toEqual([{ pipeline_defaults: { stages: { analyze: { enabled: true }, review: { enabled: true, llm_pass: true } } } }]),
    )
    await waitFor(() => expect(within(dialog).queryByRole('combobox', { name: 'Analysis model' })).toBeNull())
  })

  it('shows the server’s error under the row, and none on top of the panel', async () => {
    setup(quality, {
      'PUT /api/settings': () =>
        jsonResponse(422, {
          error: {
            code: 'validation_error',
            message: 'invalid settings',
            fields: [{ path: 'pipeline_defaults.stages.review.engine.model', message: 'Ollama needs a model.', type: 'value_error' }],
          },
        }),
    })
    const { dialog, user } = await openAt('models')
    await within(dialog).findByRole('combobox', { name: 'Translation model' })
    await user.click(within(group(dialog, 'Review model')).getByRole('radio', { name: 'Another model' }))
    expect(await within(dialog).findByText('Ollama needs a model.')).toBeInTheDocument()
    expect(within(dialog).getAllByRole('alert')).toHaveLength(1)
  })

  it('shows its text in Portuguese and Spanish', async () => {
    setup(quality)
    const { dialog } = await openAt('models')
    await within(dialog).findByRole('combobox', { name: 'Translation model' })
    act(() => useLocale.setState({ locale: 'pt' }))
    expect(within(dialog).getByRole('heading', { level: 2, name: 'Modelos' })).toBeInTheDocument()
    expect(within(group(dialog, 'Modelo da revisão')).getByRole('radio', { name: 'Igual à tradução' })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Configurar mais mecanismos' })).toBeInTheDocument()
    act(() => useLocale.setState({ locale: 'es' }))
    expect(within(dialog).getByRole('heading', { level: 2, name: 'Modelos' })).toBeInTheDocument()
    expect(within(group(dialog, 'Modelo de la revisión')).getByRole('radio', { name: 'Igual que la traducción' })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Configurar más motores' })).toBeInTheDocument()
  })
})

describe('Quality and e-readers', () => {
  it('saves the quality checks into pipeline_defaults', async () => {
    setup({ pipeline_defaults: { output: { ereader: { chars_per_page: 2000 } } } })
    const { dialog, user } = await openAt('quality')
    const analyze = await within(dialog).findByRole('switch', { name: /Read the book first/ })
    expect(analyze).not.toBeChecked()
    expect(within(dialog).getByRole('switch', { name: /Let the engine fix/ })).toBeDisabled()
    await user.click(analyze)
    await waitFor(async () =>
      expect(await puts()).toEqual([{ pipeline_defaults: { output: { ereader: { chars_per_page: 2000 } }, stages: { analyze: { enabled: true } } } }]),
    )
    expect(analyze).toBeChecked()
  })

  it('lets the engine choose the paragraphs of the second pass by default', async () => {
    setup({ pipeline_defaults: { stages: { review: { enabled: true, llm_pass: true } } } })
    const { dialog, user } = await openAt('quality')
    const scope = await within(dialog).findByRole('combobox', { name: 'Second pass covers' })
    expect(scope).toHaveTextContent('Automatic (every paragraph with a local model)')
    await user.click(scope)
    await user.click(await screen.findByRole('option', { name: 'Flagged paragraphs' }))
    await waitFor(async () =>
      expect(await puts()).toEqual([{ pipeline_defaults: { stages: { review: { enabled: true, llm_pass: true, llm_scope: 'findings' } } } }]),
    )
  })

  it('saves the e-reader options into pipeline_defaults.output.ereader', async () => {
    setup()
    const { dialog, user } = await openAt('ereaders')
    const pages = await within(dialog).findByRole('switch', { name: /Add page numbers/ })
    expect(pages).toBeChecked()
    await user.click(pages)
    await waitFor(async () => expect(await puts()).toEqual([{ pipeline_defaults: { output: { ereader: { page_numbers: 'off' } } } }]))
    expect(within(dialog).getByLabelText('Characters per page')).toBeDisabled()
    await user.click(within(dialog).getByRole('switch', { name: /Prepare EPUBs for Kindle and Kobo/ }))
    await waitFor(async () => expect((await puts())[1]).toEqual({ pipeline_defaults: { output: { ereader: { page_numbers: 'off', enabled: false } } } }))
  })
})

describe('Advanced', () => {
  it('shows where the folder and address come from, and saves the log level and upload limit', async () => {
    setup({ data_dir: { value: '/tmp/obt', source: 'env' } })
    const { dialog, user } = await openAt('advanced')
    expect(await within(dialog).findByTestId('data-dir')).toHaveTextContent('/tmp/obt')
    const sources = within(dialog).getAllByTestId('setting-source')
    expect(sources[0]).toHaveTextContent('set by an environment variable (OBT_DATA_DIR)')
    expect(within(dialog).getByTestId('address')).toHaveTextContent('127.0.0.1:8765')
    expect(within(dialog).getByText(/Port: set by a command-line option/)).toBeInTheDocument()

    await pick(user, within(dialog).getByRole('combobox', { name: 'Log detail' }), 'Everything')
    await waitFor(async () => expect(await puts()).toEqual([{ log_level: 'DEBUG' }]))

    const upload = within(dialog).getByLabelText('Largest book to add')
    await user.clear(upload)
    await user.type(upload, '500{Enter}')
    await waitFor(async () => expect((await puts())[1]).toEqual({ max_upload_mb: 500 }))
  })

  it('chooses where the app opens: its own window or a browser tab (ADR 0018)', async () => {
    setup()
    const { dialog, user } = await openAt('advanced')
    const own = await within(dialog).findByRole('radio', { name: 'Its own window' })
    const openIn = own.parentElement!
    expect(openIn).toHaveAttribute('aria-label', 'Open the app in')
    expect(own).toBeChecked()
    expect(within(dialog).getByText(/Closing the window quits the app/)).toBeInTheDocument()

    await user.click(within(openIn).getByRole('radio', { name: 'A browser tab' }))
    await waitFor(async () => expect(await puts()).toEqual([{ window: 'browser' }]))
    await waitFor(() => expect(within(openIn).getByRole('radio', { name: 'A browser tab' })).toBeChecked())
  })

  const addons = (canRestart: boolean) => ({ can_install: false, can_restart: canRestart, addons: [] })

  it('restarts the app in one click when a change needs it (ADR 0019)', async () => {
    setup({ restart_required: true }, { 'GET /api/system/addons': addons(true), 'POST /api/system/restart': () => jsonResponse(202, { status: 'restarting' }) })
    const { dialog, user } = await openAt('advanced')
    expect(await within(dialog).findByText('The change applies after the app restarts.')).toBeInTheDocument()
    expect(dialog).not.toHaveTextContent('obt serve')

    await user.click(await within(dialog).findByRole('button', { name: 'Restart now' }))
    expect(await screen.findByRole('heading', { name: 'Restarting…' })).toBeInTheDocument()
    expect(server.calls('POST /api/system/restart')).toHaveLength(1)
    expect(useUi.getState().stopped).toEqual({ reason: 'restart' })
  })

  it('says in words how to apply the change when the app cannot restart itself', async () => {
    setup({ restart_required: true }, { 'GET /api/system/addons': addons(false) })
    const { dialog } = await openAt('advanced')
    expect(await within(dialog).findByText('Close the app and open it again for the change to apply.')).toBeInTheDocument()
    expect(within(dialog).queryByRole('button', { name: 'Restart now' })).toBeNull()
  })
})

describe('Engines', () => {
  it('lists the engines with on-demand checks, models and the sign-in steps', async () => {
    setup(
      {},
      {
        'GET /api/engines/claude-subscription/health': {
          engine: 'claude-subscription',
          status: 'auth_required',
          message: 'The claude CLI is not logged in.',
          hint: 'Run `claude`, then `/login`.',
          checked_at: '2026-12-05T10:00:00Z',
          cached: false,
        },
      },
    )
    const { dialog, user } = await openAt('engines')
    // The default engine (from the preset) is open; nothing is checked on its own.
    const claude = await within(dialog).findByTestId('engine-card-claude-subscription')
    expect(claude).toHaveTextContent('Default')
    expect(within(claude).getByTestId('engine-health')).toHaveTextContent('Not checked')
    expect(server.calls('GET /api/engines/claude-subscription/health')).toHaveLength(0)
    expect(within(claude).getByText('Not checked yet.')).toBeInTheDocument()
    // The commands stay available as text ("Show command"); no credential field for a subscription engine.
    await user.click(within(claude).getByRole('button', { name: 'Show command' }))
    expect(within(within(claude).getByTestId('setup-fallback')).getAllByText('claude', { selector: 'code' }).length).toBeGreaterThan(0)
    expect(within(claude).queryByLabelText('Anthropic API key')).toBeNull()
    // The fake engine is only listed when it is in use.
    expect(within(dialog).queryByTestId('engine-card-fake')).toBeNull()

    await user.click(within(claude).getByRole('button', { name: 'Check now' }))
    expect(await within(claude).findByText('The claude CLI is not logged in.')).toBeInTheDocument()
    expect(within(claude).getByTestId('engine-health')).toHaveTextContent('Needs sign-in')
    // Needs sign-in: the matching action, and the server's hint as the fallback text.
    expect(within(claude).getByRole('button', { name: 'Open sign-in window' })).toBeInTheDocument()
    expect(within(claude).getByTestId('setup-fallback')).toHaveTextContent('Run claude, then /login.')

    await pick(user, within(claude).getByRole('combobox', { name: 'Model for new books' }), 'Claude Sonnet 5.5')
    await waitFor(async () => expect(await puts()).toEqual([{ default_engine: 'claude-subscription', default_model: 'claude-sonnet-5-5' }]))
  })

  it('speaks Portuguese: the cards, the status words and the setup actions', async () => {
    setup()
    const { dialog } = await openAt('engines')
    const claude = await within(dialog).findByTestId('engine-card-claude-subscription')
    await within(claude).findByRole('button', { name: 'Check now' })
    act(() => useLocale.setState({ locale: 'pt' }))
    expect(claude).toHaveTextContent('Padrão')
    expect(claude).toHaveTextContent('Usa sua assinatura')
    expect(within(claude).getByTestId('engine-health')).toHaveTextContent('Não verificado')
    expect(within(claude).getByText('Ainda não verificado.')).toBeInTheDocument()
    expect(within(claude).getByRole('button', { name: 'Verificar agora' })).toBeInTheDocument()
    expect(within(claude).getByRole('button', { name: 'Mostrar comando' })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Configurar um mecanismo…' })).toBeInTheDocument()
  })

  it('sets where a command-line tool is, checks the engine again, and goes back to finding it', async () => {
    let checks = 0
    setup(
      {},
      {
        'GET /api/engines/claude-subscription/health': () => {
          checks += 1
          return { engine: 'claude-subscription', status: 'ok', message: null, hint: null, checked_at: '2026-12-05T10:00:00Z', cached: false }
        },
      },
    )
    const { dialog, user } = await openAt('engines')
    const claude = await within(dialog).findByTestId('engine-card-claude-subscription')
    // Only engines that run a command-line tool offer it.
    expect(within(dialog).getByTestId('engine-card-ollama')).not.toHaveTextContent('Use a different location')

    await user.click(within(claude).getByRole('button', { name: 'Use a different location…' }))
    const field = within(claude).getByLabelText('Location of claude')
    await user.type(field, 'bin/claude')
    await user.click(within(claude).getByRole('button', { name: 'Save' }))
    expect(within(claude).getByRole('alert')).toHaveTextContent('Enter the full path')
    expect(server.calls('PUT /api/settings')).toHaveLength(0)

    await user.clear(field)
    await user.type(field, '/opt/claude/bin/claude{Enter}')
    await waitFor(async () => expect(await puts()).toEqual([{ engines: { 'claude-subscription': { cli_path: '/opt/claude/bin/claude' } } }]))
    await waitFor(() => expect(within(claude).getByTestId('engine-health')).toHaveTextContent('Ready'))
    expect(checks).toBe(1)
    expect(field).toHaveValue('/opt/claude/bin/claude')

    await user.click(within(claude).getByRole('button', { name: 'Find it automatically' }))
    await waitFor(async () => expect((await puts())[1]).toEqual({ engines: { 'claude-subscription': { cli_path: null } } }))
    expect(await within(claude).findByRole('button', { name: 'Use a different location…' })).toBeInTheDocument()
    expect(state.settings.engines).toEqual({})
  })

  it('shows a saved location open, and the server’s error for it', async () => {
    setup(
      { engines: { 'claude-subscription': { cli_path: '/opt/claude' } } },
      {
        'PUT /api/settings': () =>
          jsonResponse(422, {
            error: {
              code: 'validation_error',
              message: 'invalid settings',
              fields: [{ path: 'engines.claude-subscription.cli_path', message: 'must be an absolute path', type: 'value_error' }],
            },
          }),
      },
    )
    const { dialog, user } = await openAt('engines')
    const claude = await within(dialog).findByTestId('engine-card-claude-subscription')
    const field = within(claude).getByLabelText('Location of claude')
    expect(field).toHaveValue('/opt/claude')
    expect(within(claude).getByRole('button', { name: 'Save' })).toBeDisabled()

    await user.type(field, '/bin{Enter}')
    expect(await within(claude).findByRole('alert')).toHaveTextContent('must be an absolute path')
  })

  it('shows the default engine’s model in its card’s header, with the card closed', async () => {
    setup({ default_engine: 'anthropic-api', default_model: 'claude-sonnet-5-5' })
    const { dialog, user } = await openAt('engines')
    const api = await within(dialog).findByTestId('engine-card-anthropic-api')
    const header = within(api).getAllByRole('button')[0]
    await user.click(header) // close it
    expect(header).toHaveAttribute('aria-expanded', 'false')
    expect(within(header).getByText('Default')).toBeInTheDocument()
    expect(await within(header).findByTestId('engine-default-model')).toHaveTextContent('Claude Sonnet 5.5')
    // Only the default engine shows one.
    expect(within(within(dialog).getByTestId('engine-card-claude-subscription')).queryByTestId('engine-default-model')).toBeNull()
  })

  it('shows the engine’s own default model in the header when none is saved', async () => {
    setup({ default_engine: 'anthropic-api', default_model: null })
    const { dialog } = await openAt('engines')
    const api = await within(dialog).findByTestId('engine-card-anthropic-api')
    expect(await within(api).findByTestId('engine-default-model')).toHaveTextContent('Claude Opus 5.5')
  })

  it('makes another engine the default, and shows why Ollama has no models', async () => {
    setup()
    const { dialog, user } = await openAt('engines')
    const ollama = await within(dialog).findByTestId('engine-card-ollama')
    await user.click(within(ollama).getByRole('button', { name: /Ollama/ }))
    expect(await within(ollama).findByText('Ollama is not running at http://127.0.0.1:11434.')).toBeInTheDocument()
    await user.type(within(ollama).getByLabelText('Model'), 'gemma3')
    await user.click(within(ollama).getByRole('button', { name: 'Use for new books' }))
    await waitFor(async () => expect(await puts()).toEqual([{ default_engine: 'ollama', default_model: 'gemma3' }]))
    expect(await within(dialog).findByTestId('engine-card-ollama')).toHaveTextContent('Default')
  })

  it('shows the default engine in the sidebar footer, with its last check', async () => {
    setup(
      { default_engine: 'anthropic-api', default_model: 'claude-opus-5-5' },
      {
        'GET /api/engines/anthropic-api/health': {
          engine: 'anthropic-api',
          status: 'ok',
          message: null,
          hint: null,
          checked_at: '2026-12-05T10:00:00Z',
          cached: false,
        },
      },
    )
    const { user, dialog } = await openAt('engines', 'anthropic-api')
    const footer = within(document.querySelector('aside')!).getByRole('button', { name: /Anthropic API/, hidden: true })
    expect(footer).toHaveTextContent(/^Anthropic API$/)
    await user.click(await within(dialog).findByRole('button', { name: 'Test connection' }))
    await waitFor(() => expect(footer).toHaveTextContent('Anthropic API · Ready'))
  })
})
