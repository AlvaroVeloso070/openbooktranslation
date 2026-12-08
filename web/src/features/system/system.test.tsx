import { act, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SettingsOut } from '@/features/settings/settingsApi'
import { useLocale } from '@/i18n'
import { jsonResponse, job, summary } from '@/lib/testing/fixtures'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { settingsOut, settingsRoutes } from '@/lib/testing/settings'
import { useLibrary } from '@/stores/library'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import type { UpdateOut } from './systemApi'
import { AVAILABLE_KEY, NOTICE_KEY } from './updateNotice'

let state: { settings: SettingsOut; update: UpdateOut; latest: string | null; books: unknown[] }
let server: ReturnType<typeof mockApi>

function updateOut(overrides: Partial<UpdateOut> = {}): UpdateOut {
  return {
    current: '1.4.0',
    latest: null,
    method: 'uv-tool',
    auto: null,
    last_check: null,
    checked: false,
    error: null,
    can_apply: false,
    command: 'uv tool upgrade openbooktranslation',
    after_update: null,
    ...overrides,
  }
}

/** The fake server: `GET /api/system/update` asks "PyPI" (`state.latest`) only with `?check=true`. */
function setup(update: Partial<UpdateOut> = {}, routes: Record<string, unknown> = {}) {
  state = { settings: settingsOut(), update: updateOut(update), latest: null, books: [] }
  server = mockApi({
    'GET /api/projects': () => state.books,
    'GET /api/health': { status: 'ok', version: '1.4.0', engine_override: null },
    ...settingsRoutes(state),
    'GET /api/system/update': (request: Request) => {
      const check = new URL(request.url).searchParams.get('check') === 'true'
      const auto = state.settings.updates?.auto ?? state.update.auto
      if (check) {
        const latest = state.latest
        state.update = { ...state.update, latest, checked: true, last_check: '2026-12-05T10:00:00Z', can_apply: !!latest && state.update.method === 'uv-tool' }
      } else state.update = { ...state.update, checked: false }
      return { ...state.update, auto }
    },
    'POST /api/system/quit': () => jsonResponse(202, { status: 'stopping' }),
    'POST /api/system/update/apply': () => jsonResponse(202, { status: 'restarting' }),
    ...routes,
  })
}

const updateCalls = () => server.calls('GET /api/system/update').map((r) => new URL(r.url).search)

async function openAbout() {
  const app = renderApp('/')
  await screen.findByText('No books here yet')
  act(() => useUi.getState().openSettings('about'))
  const dialog = await screen.findByRole('dialog', { name: 'Settings' })
  const updates = await within(dialog).findByRole('region', { name: 'Updates' })
  return { ...app, dialog, updates }
}

beforeEach(() => {
  resetStores()
  localStorage.removeItem(NOTICE_KEY)
  localStorage.removeItem(AVAILABLE_KEY)
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
  vi.spyOn(toast, 'success').mockImplementation(() => 1)
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('About: updates (ADR 0011)', () => {
  it('asks before checking automatically, and checks nothing until then', async () => {
    setup()
    const { updates, user } = await openAbout()
    const question = await within(updates).findByRole('group', { name: 'Automatic update checks' })
    expect(within(question).getByText(/no identifier/)).toBeInTheDocument()
    expect(within(updates).getByText('Not checked yet.')).toBeInTheDocument()
    // Opening the app and the panel never asked PyPI.
    expect(updateCalls().every((q) => q === '')).toBe(true)

    await user.click(within(question).getByRole('button', { name: 'Yes, check daily' }))
    await waitFor(() => expect(server.calls('PUT /api/settings')).toHaveLength(1))
    expect(await server.calls('PUT /api/settings')[0].json()).toEqual({ updates: { auto: true } })
    expect(await within(updates).findByRole('switch', { name: 'Check for updates automatically' })).toBeChecked()
  })

  it('turns automatic checks off with the switch', async () => {
    setup({ auto: true, last_check: '2026-12-05T09:00:00Z' })
    const { updates, user } = await openAbout()
    const toggle = await within(updates).findByRole('switch', { name: 'Check for updates automatically' })
    await user.click(toggle)
    await waitFor(() => expect(server.calls('PUT /api/settings')).toHaveLength(1))
    expect(await server.calls('PUT /api/settings')[0].json()).toEqual({ updates: { auto: false } })
    await waitFor(() => expect(toggle).not.toBeChecked())
  })

  it('checks once when asked: up to date', async () => {
    setup({ auto: false })
    const { updates, user } = await openAbout()
    await user.click(await within(updates).findByRole('button', { name: 'Check now' }))
    expect(await within(updates).findByText('You have the latest version.')).toBeInTheDocument()
    expect(updateCalls().filter((q) => q === '?check=true')).toHaveLength(1)
  })

  it('offers "Update and restart" when the installer installed the app', async () => {
    setup({ auto: false })
    state.latest = '1.5.0'
    const { updates, user } = await openAbout()
    await user.click(await within(updates).findByRole('button', { name: 'Check now' }))
    expect(await within(updates).findByText('Version 1.5.0 is available.')).toBeInTheDocument()
    await user.click(within(updates).getByRole('button', { name: 'Update and restart' }))

    await waitFor(() => expect(server.calls('POST /api/system/update/apply')).toHaveLength(1))
    expect(await screen.findByRole('heading', { name: 'Updating to 1.5.0…' })).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Main' })).not.toBeInTheDocument()
  })

  it('does not update while a book is being translated', async () => {
    setup({ auto: true, latest: '1.5.0', can_apply: true })
    state.books = [summary({ latest_job: job({ status: 'running' }) })]
    renderApp('/')
    await screen.findByRole('list', { name: 'Books' })
    act(() => useUi.getState().openSettings('about'))
    const updates = await screen.findByRole('region', { name: 'Updates' })
    expect(await within(updates).findByRole('button', { name: 'Update and restart' })).toBeDisabled()
    expect(within(updates).getByText(/Pause the translation/)).toBeInTheDocument()
  })

  it('shows the command when the app cannot update itself', async () => {
    setup({ auto: false, method: 'uvx', command: 'uvx openbooktranslation@latest serve' })
    state.latest = '1.5.0'
    const { updates, user } = await openAbout()
    await user.click(await within(updates).findByRole('button', { name: 'Check now' }))
    expect(await within(updates).findByText('uvx openbooktranslation@latest serve')).toBeInTheDocument()
    expect(within(updates).queryByRole('button', { name: 'Update and restart' })).not.toBeInTheDocument()
  })

  it('says why a check failed', async () => {
    setup({ auto: false }, { 'GET /api/system/update': updateOut({ auto: false, checked: true, error: 'PyPI could not be reached' }) })
    const { updates } = await openAbout()
    expect(await within(updates).findByText(/Could not check for updates: PyPI could not be reached/)).toBeInTheDocument()
  })
})

describe('Quit', () => {
  it('quits from the sidebar menu and shows that the app stopped', async () => {
    setup()
    const { user } = renderApp('/')
    await screen.findByText('No books here yet')
    await user.click(screen.getByRole('button', { name: 'More' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Quit' }))
    await waitFor(() => expect(server.calls('POST /api/system/quit')).toHaveLength(1))
    expect(await screen.findByRole('heading', { name: 'OpenBookTranslation has stopped' })).toBeInTheDocument()
  })

  it('asks first from the command palette while a book is being translated', async () => {
    setup()
    state.books = [summary({ latest_job: job({ status: 'running' }) })]
    const { user } = renderApp('/')
    await screen.findByRole('list', { name: 'Books' })
    await user.keyboard('{Control>}k{/Control}')
    await user.click(await screen.findByRole('option', { name: /Quit OpenBookTranslation/ }))
    const confirm = await screen.findByRole('dialog', { name: 'Quit while a book is being translated?' })
    expect(server.calls('POST /api/system/quit')).toHaveLength(0)

    await user.click(within(confirm).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(server.calls('POST /api/system/quit')).toHaveLength(0)

    act(() => useUi.getState().set({ quitConfirmOpen: true }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Quit' }))
    expect(await screen.findByRole('heading', { name: 'OpenBookTranslation has stopped' })).toBeInTheDocument()
    expect(server.calls('POST /api/system/quit')).toHaveLength(1)
  })

  it('keeps the app when the server refuses', async () => {
    setup({}, { 'POST /api/system/quit': jsonResponse(409, { error: { code: 'quit_unavailable', message: 'cannot quit' } }) })
    const { user } = renderApp('/')
    await screen.findByText('No books here yet')
    await user.click(screen.getByRole('button', { name: 'More' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Quit' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(screen.getByRole('navigation', { name: 'Main' })).toBeInTheDocument()
  })
})

describe('In the app window (ADR 0018)', () => {
  const appWindow = { 'GET /api/health': { status: 'ok', version: '1.4.0', engine_override: null, app_window: true } }

  /** Dispatch `beforeunload` as the browser does when the window is about to close. */
  const closing = () => {
    const event = new Event('beforeunload', { cancelable: true }) as BeforeUnloadEvent
    window.dispatchEvent(event)
    return event.defaultPrevented
  }

  it('asks before the window closes while a book is being translated', async () => {
    setup({}, appWindow)
    state.books = [summary({ latest_job: job({ status: 'running' }) })]
    renderApp('/')
    await screen.findByRole('list', { name: 'Books' })
    await waitFor(() => expect(closing()).toBe(true))

    act(() => useLibrary.setState({ books: [summary({ latest_job: job({ status: 'completed' }) })] }))
    expect(closing()).toBe(false)
  })

  it('does not ask in a browser tab, where closing leaves the server running', async () => {
    setup()
    state.books = [summary({ latest_job: job({ status: 'running' }) })]
    renderApp('/')
    await screen.findByRole('list', { name: 'Books' })
    await waitFor(() => expect(server.calls('GET /api/health')).toHaveLength(1))
    expect(closing()).toBe(false)
  })

  it('closes the window after Quit, and stops asking', async () => {
    setup({}, appWindow)
    state.books = [summary({ latest_job: job({ status: 'running' }) })]
    const close = vi.spyOn(window, 'close').mockImplementation(() => {})
    const { user } = renderApp('/')
    await screen.findByRole('list', { name: 'Books' })
    await waitFor(() => expect(closing()).toBe(true))

    act(() => useUi.getState().set({ quitConfirmOpen: true }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Quit' }))

    expect(await screen.findByText(/You can close this window/)).toBeInTheDocument()
    expect(close).toHaveBeenCalledTimes(1)
    expect(closing()).toBe(false) // the server has stopped: nothing left to protect
  })

  it('does not close a browser tab after Quit', async () => {
    setup()
    const close = vi.spyOn(window, 'close').mockImplementation(() => {})
    const { user } = renderApp('/')
    await screen.findByText('No books here yet')
    await waitFor(() => expect(server.calls('GET /api/health')).toHaveLength(1))
    await user.click(screen.getByRole('button', { name: 'More' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Quit' }))

    expect(await screen.findByText(/You can close this tab/)).toBeInTheDocument()
    expect(screen.getByRole('main')).not.toHaveTextContent('obt launch') // never a command to run
    expect(close).not.toHaveBeenCalled()
  })

  it('says the app opens again by itself after an add-on install or a restart, in its own window too', async () => {
    setup()
    renderApp('/')
    await screen.findByText('No books here yet')
    act(() => useUi.getState().set({ stopped: { reason: 'restart' } }))
    expect(await screen.findByRole('heading', { name: 'Restarting…' })).toBeInTheDocument()
    expect(screen.getByText(/opens again in a new tab/)).toBeInTheDocument()

    act(() => useServer.setState({ health: { status: 'ok', version: '1.4.0', engine_override: null, app_window: true } }))
    act(() => useUi.getState().set({ stopped: { reason: 'addon', addon: 'pdf' } }))
    expect(await screen.findByRole('heading', { name: 'Installing the PDF add-on…' })).toBeInTheDocument()
    expect(screen.getByText(/opens again in a new window when it is done/)).toBeInTheDocument()
  })
})

describe('After an update', () => {
  const outcome = { ok: true, old_version: '1.3.0', new_version: '1.4.0', error: null, at: '2026-12-05T10:00:00Z', action: 'update' as const }

  it('says "Updated to X" once', async () => {
    setup({ after_update: outcome })
    renderApp('/')
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Updated to 1.4.0'))
    resetStores()
    renderApp('/')
    await screen.findAllByText('No books here yet')
    await waitFor(() => expect(updateCalls().length).toBeGreaterThanOrEqual(2))
    expect(toast.success).toHaveBeenCalledTimes(1)
  })

  it('says when the update failed', async () => {
    setup({ after_update: { ...outcome, ok: false, new_version: null, error: 'uv tool upgrade failed' } })
    renderApp('/')
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'The update did not work',
        expect.objectContaining({ description: expect.stringContaining('uv tool upgrade failed') }),
      ),
    )
  })

  it('says "The embed add-on is installed" after an add-on install', async () => {
    setup({ after_update: { ...outcome, new_version: '1.4.0', action: 'addon', addon: 'embed', at: '2026-12-08T10:00:00Z' } })
    renderApp('/')
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('The embed add-on is installed'))
  })

  it('says when an add-on could not be installed, and that the app works as before', async () => {
    setup({ after_update: { ...outcome, ok: false, new_version: null, error: 'no network', action: 'addon', addon: 'pdf', at: '2026-12-08T11:00:00Z' } })
    renderApp('/')
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'The PDF add-on could not be installed',
        expect.objectContaining({ description: expect.stringMatching(/^no network\. The app works as before;/) }),
      ),
    )
  })

  it('announces a release the app cannot install itself, once per version', async () => {
    setup({ auto: true, latest: '1.5.0', method: 'other', can_apply: false, command: 'pip install -U openbooktranslation' })
    renderApp('/')
    expect(await screen.findByText('OpenBookTranslation 1.5.0 is available')).toBeInTheDocument()
    expect(localStorage.getItem(AVAILABLE_KEY)).toBe('1.5.0')
  })
})

describe('In Spanish', () => {
  it('asks before quitting, quits and says so', async () => {
    setup()
    useLocale.setState({ locale: 'es' })
    const { user } = renderApp('/')
    await screen.findByRole('navigation', { name: 'Principal' })
    act(() => useUi.getState().set({ quitConfirmOpen: true }))
    const confirm = await screen.findByRole('dialog', { name: '¿Salir mientras se traduce un libro?' })
    expect(within(confirm).getByRole('button', { name: 'Cancelar' })).toBeInTheDocument()
    await user.click(within(confirm).getByRole('button', { name: 'Salir' }))
    expect(await screen.findByRole('heading', { name: 'OpenBookTranslation se ha detenido' })).toBeInTheDocument()
  })

  it('says how an update went', async () => {
    setup({ after_update: { ok: false, old_version: '1.3.0', new_version: null, error: null, at: '2026-12-05T11:00:00Z', action: 'update' } })
    useLocale.setState({ locale: 'es' })
    renderApp('/')
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'La actualización no funcionó',
        expect.objectContaining({ description: expect.stringMatching(/^Error desconocido\. Sigues en la versión 1\.4\.0;/) }),
      ),
    )
  })
})
