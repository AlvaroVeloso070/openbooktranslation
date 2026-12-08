/**
 * Component-test helpers: a fake API behind `fetch`, and the whole app (shell + routes) rendered
 * at a path with an in-memory router.
 *
 *     const server = mockApi({ 'GET /api/projects': [summary()] })
 *     renderApp('/')
 *     expect(server.calls('DELETE /api/projects/three-fables')).toHaveLength(1)
 */
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { vi } from 'vitest'
import { routes } from '@/app/router'
import { PAGE_SIZE, useReviewStore } from '@/features/review/reviewStore'
import { useLocale } from '@/i18n'
import { useAnalysisRuns } from '@/stores/analysis'
import { useAppearance } from '@/stores/appearance'
import { useAppSettings } from '@/stores/appSettings'
import { useEngines } from '@/stores/engines'
import { useLibrary } from '@/stores/library'
import { useReaderPrefs } from '@/stores/reader'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'
import { jsonResponse } from './fixtures'

type Handler = unknown | ((request: Request) => Response | unknown | Promise<Response | unknown>)

/** Answers `fetch` from a table of `"METHOD /path"` → body (200) or handler. Unknown routes get 404. */
export function mockApi(table: Record<string, Handler>) {
  const requests: Request[] = []
  const fetch = vi.fn(async (input: Request) => {
    const request = input
    requests.push(request.clone())
    const url = new URL(request.url)
    const key = `${request.method} ${url.pathname}`
    if (!(key in table)) return jsonResponse(404, { error: { code: 'not_found', message: `no mock for ${key}` } })
    const handler = table[key]
    const result = typeof handler === 'function' ? await (handler as (r: Request) => unknown)(request) : handler
    return result instanceof Response ? result : jsonResponse(200, result)
  })
  vi.stubGlobal('fetch', fetch)
  return {
    fetch,
    /** The requests made to `"METHOD /path"`. */
    calls: (key: string) => requests.filter((r) => `${r.method} ${new URL(r.url).pathname}` === key),
  }
}

/** Put every store back to its first state (between tests). */
export function resetStores() {
  useLibrary.getState().reset()
  useServer.setState({ health: null, offline: false })
  useUi.setState({
    settingsOpen: false,
    settingsSection: 'appearance',
    settingsEngine: null,
    paletteOpen: false,
    importFile: null,
    quitConfirmOpen: false,
    stopped: null,
    onboardingOpen: false,
  })
  useAppSettings.getState().reset()
  useEngines.getState().reset()
  useReaderPrefs.getState().reset()
  // `generation` moves on, so answers to a test that has ended are dropped.
  useReviewStore.setState((s) => ({
    slug: null,
    filter: 'all',
    query: '',
    pageSize: PAGE_SIZE,
    chapters: {},
    issues: null,
    busy: {},
    generation: s.generation + 1,
  }))
  useAppearance.getState().reset()
  useAnalysisRuns.getState().reset()
  // The tests read the English text.
  useLocale.setState({ locale: 'en', chosen: false })
  // Transitions are not what these tests look at.
  useAppearance.setState({ reduceMotion: true })
}

/** Render the app at `path`; returns the router (for `router.state.location`) and a user-event instance. */
export function renderApp(path = '/') {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const user = userEvent.setup()
  const view = render(<RouterProvider router={router} />)
  return { ...view, router, user }
}
