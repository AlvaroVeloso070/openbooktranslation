import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ANALYSIS_POLL_MS } from '@/features/book/useAnalysis'
import { useLocale } from '@/i18n'
import type { GlossaryEntry, PipelineConfig, ProjectOut } from '@/lib/api/types'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { analysisDone, analysisRun, config, job, jsonResponse, project, summary } from '@/lib/testing/fixtures'
import { MockEventSource } from '@/lib/testing/mockEventSource'

const SLUG = 'three-fables'
const BASE = `/api/projects/${SLUG}`

const GLOSSARY: GlossaryEntry[] = [
  { term: 'Fox', translation: 'Raposa', note: '', kind: 'name', source: 'analyze' },
  { term: 'grapes', translation: 'uvas', note: '', kind: null, source: 'user' },
]

const withNotes = (notes: string, enabled = false): PipelineConfig =>
  config({ stages: { ...config().stages, analyze: { ...config().stages.analyze, enabled, style_notes: notes } } })

function api(overrides: Record<string, unknown> = {}, book: ProjectOut = project()) {
  return mockApi({
    'GET /api/projects': [summary()],
    [`GET ${BASE}`]: book,
    [`GET ${BASE}/pipeline`]: withNotes(''),
    [`GET ${BASE}/glossary`]: { entries: [] },
    'GET /api/engines': [],
    ...overrides,
  })
}

async function openCard() {
  const view = renderApp(`/books/${SLUG}`)
  const card = await screen.findByRole('region', { name: 'Glossary and style' })
  return { ...view, card }
}

const status = () => screen.getByTestId('analysis-status')

beforeEach(() => {
  resetStores()
  MockEventSource.reset()
  vi.stubGlobal('EventSource', MockEventSource)
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('Glossary and style card', () => {
  it('says what the analysis does before the first one', async () => {
    api()
    const { card } = await openCard()
    await waitFor(() => expect(status()).toHaveTextContent(/^Not analyzed yet\. The analysis reads the headings/))
    expect(status()).not.toHaveTextContent('It runs on its own')
    expect(within(card).getByRole('button', { name: 'Run analysis' })).toBeEnabled()
    expect(within(card).getByRole('button', { name: 'Edit glossary' })).toBeEnabled()
  })

  it('says when the analysis will run on its own', async () => {
    api({ [`GET ${BASE}/pipeline`]: withNotes('', true) })
    await openCard()
    await waitFor(() => expect(status()).toHaveTextContent('It runs on its own before the first translation.'))
  })

  it('sums up the glossary, the style notes and the last analysis', async () => {
    api(
      { [`GET ${BASE}/glossary`]: { entries: GLOSSARY }, [`GET ${BASE}/pipeline`]: withNotes('A wry narrator.') },
      project({ analyzed_at: '2026-12-05T14:32:00Z' }),
    )
    const { card } = await openCard()
    await waitFor(() => expect(status()).toHaveTextContent(/^2 terms \(1 from the analysis\) · With style notes · Analyzed /))
    expect(within(card).getByRole('button', { name: 'Analyze again' })).toBeInTheDocument()

    act(() => useLocale.setState({ locale: 'pt' }))
    expect(screen.getByRole('region', { name: 'Glossário e estilo' })).toBe(card)
    expect(status()).toHaveTextContent(/^2 termos \(1 da análise\) · Com notas de estilo · Analisado em /)
  })

  it('counts a glossary kept by hand, without an analysis', async () => {
    api({ [`GET ${BASE}/glossary`]: { entries: [GLOSSARY[1]] } })
    await openCard()
    await waitFor(() => expect(status()).toHaveTextContent('1 term · No style notes · Not analyzed yet'))
  })

  /** A server whose analysis runs until `finish()` (or `fail()`); the book follows it like the real one. */
  function analyzingServer(overrides: Record<string, unknown> = {}, first: ProjectOut = project()) {
    let entries: GlossaryEntry[] = []
    let book = first
    let current = analysisRun()
    const server = api({
      [`GET ${BASE}`]: () => book,
      [`GET ${BASE}/glossary`]: () => ({ entries }),
      [`POST ${BASE}/analyze`]: () => {
        book = { ...book, analysis: current }
        return jsonResponse(202, current)
      },
      [`GET ${BASE}/analysis`]: () => current,
      ...overrides,
    })
    return {
      ...server,
      /** The analysis ends with `added` new entries (each test its own number: toasts of earlier tests may still be on screen). */
      finish: (added = 1) => {
        entries = [GLOSSARY[0]]
        current = analysisDone({ added: Array.from({ length: added }, () => GLOSSARY[0]), proposed: added })
        book = project({ analyzed_at: '2026-12-05T14:32:00Z', analysis: current })
      },
      fail: () => {
        current = analysisRun({
          status: 'failed',
          finished_at: '2026-12-05T14:31:00Z',
          error: 'Authentication required',
          kind: 'AuthRequired',
          hint: 'Run claude and /login.',
        })
        book = { ...book, analysis: current }
      },
    }
  }

  const poll = () => act(() => vi.advanceTimersByTimeAsync(ANALYSIS_POLL_MS))
  const doneToasts = (added: number) =>
    screen.queryAllByText(added === 1 ? 'Analysis done: 1 new glossary entry' : `Analysis done: ${added} new glossary entries`).length

  it('runs the analysis in the background and follows it to its end', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const server = analyzingServer()
    const { card } = await openCard()
    fireEvent.click(await within(card).findByRole('button', { name: 'Run analysis' }))
    await waitFor(() => expect(server.calls(`POST ${BASE}/analyze`)).toHaveLength(1))
    await waitFor(() => expect(status()).toHaveTextContent('Analyzing the book…'))
    expect(within(card).getByRole('button', { name: 'Run analysis' })).toBeDisabled()
    // Nothing else can start meanwhile.
    expect(screen.getByRole('button', { name: 'Continue translation' })).toBeDisabled()

    await poll()
    expect(server.calls(`GET ${BASE}/analysis`)).toHaveLength(1)
    expect(status()).toHaveTextContent('Analyzing the book…')

    server.finish(1)
    await poll()
    await waitFor(() => expect(doneToasts(1)).toBe(1))
    await waitFor(() => expect(status()).toHaveTextContent(/^1 term \(1 from the analysis\) · No style notes · Analyzed /))
    expect(within(card).getByRole('button', { name: 'Analyze again' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Continue translation' })).toBeEnabled()
    // Once: no more checks, no second toast.
    const checks = server.calls(`GET ${BASE}/analysis`).length
    await poll()
    expect(server.calls(`GET ${BASE}/analysis`)).toHaveLength(checks)
    expect(doneToasts(1)).toBe(1)
  })

  it('still shows the analysis after leaving the screen and coming back', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    // The book loaded before the run does not know of it: what this tab started is kept.
    const server = analyzingServer({ [`GET ${BASE}`]: project() })
    const { card, router } = await openCard()
    fireEvent.click(within(card).getByRole('button', { name: 'Run analysis' }))
    await waitFor(() => expect(status()).toHaveTextContent('Analyzing the book…'))

    await act(() => router.navigate(`/books/${SLUG}/export`))
    await waitFor(() => expect(screen.queryByTestId('analysis-status')).toBeNull(), { timeout: 5000 })
    await act(() => router.navigate(`/books/${SLUG}`))
    const again = await screen.findByRole('region', { name: 'Glossary and style' })
    expect(status()).toHaveTextContent('Analyzing the book…')
    expect(within(again).getByRole('button', { name: 'Run analysis' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Continue translation' })).toBeDisabled()

    const glossaryLoads = server.calls(`GET ${BASE}/glossary`).length
    server.finish(2)
    await poll()
    await waitFor(() => expect(doneToasts(2)).toBe(1))
    await waitFor(() => expect(server.calls(`GET ${BASE}/glossary`).length).toBeGreaterThan(glossaryLoads))
    await waitFor(() => expect(status()).toHaveTextContent(/^1 term \(1 from the analysis\)/))
    expect(doneToasts(2)).toBe(1)
  })

  it('announces an analysis that ended while the screen was closed', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const server = analyzingServer()
    const { card, router } = await openCard()
    fireEvent.click(within(card).getByRole('button', { name: 'Run analysis' }))
    await waitFor(() => expect(status()).toHaveTextContent('Analyzing the book…'))
    await act(() => router.navigate(`/books/${SLUG}/export`))
    await waitFor(() => expect(screen.queryByTestId('analysis-status')).toBeNull(), { timeout: 5000 })

    server.finish(3)
    await act(() => router.navigate(`/books/${SLUG}`))
    await screen.findByRole('region', { name: 'Glossary and style' })
    await poll()
    await waitFor(() => expect(doneToasts(3)).toBe(1))
    await waitFor(() => expect(status()).toHaveTextContent(/^1 term \(1 from the analysis\)/))
  })

  it('follows an analysis that started before the screen opened', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const server = analyzingServer({}, project({ analysis: analysisRun() }))
    const { card } = await openCard()
    await waitFor(() => expect(status()).toHaveTextContent('Analyzing the book…'))
    expect(within(card).getByRole('button', { name: 'Run analysis' })).toBeDisabled()

    server.finish(4)
    await poll()
    await waitFor(() => expect(doneToasts(4)).toBe(1))
    expect(server.calls(`POST ${BASE}/analyze`)).toHaveLength(0)
  })

  it('says why the analysis failed', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const server = analyzingServer()
    const { card } = await openCard()
    fireEvent.click(within(card).getByRole('button', { name: 'Run analysis' }))
    await waitFor(() => expect(status()).toHaveTextContent('Analyzing the book…'))

    server.fail()
    await poll()
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('The analysis failed', { description: 'Authentication required Run claude and /login.' }))
    await waitFor(() => expect(status()).toHaveTextContent('Not analyzed yet'))
    expect(within(card).getByRole('button', { name: 'Run analysis' })).toBeEnabled()
  })

  it('does not show a book an earlier server knew as analyzing', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let book = project({ analysis: analysisRun() })
    const server = api({
      [`GET ${BASE}`]: () => book,
      [`GET ${BASE}/analysis`]: () => {
        // The server restarted: the run is gone.
        book = project()
        return jsonResponse(404, { error: { code: 'analysis_not_found', message: 'no analysis was started' } })
      },
    })
    const { card } = await openCard()
    await waitFor(() => expect(status()).toHaveTextContent('Analyzing the book…'))
    await poll()
    await waitFor(() => expect(within(card).getByRole('button', { name: 'Run analysis' })).toBeEnabled())
    expect(server.calls(`GET ${BASE}/analysis`)).toHaveLength(1)
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('keeps the analysis off when it cannot start', async () => {
    const server = api({ [`POST ${BASE}/analyze`]: jsonResponse(409, { error: { code: 'job_running', message: 'a job runs' } }) })
    const { card } = await openCard()
    fireEvent.click(within(card).getByRole('button', { name: 'Run analysis' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(server.calls(`POST ${BASE}/analyze`)).toHaveLength(1)
    expect(within(card).getByRole('button', { name: 'Run analysis' })).toBeEnabled()
    expect(server.calls(`GET ${BASE}/analysis`)).toHaveLength(0)
  })

  it('waits while the translation runs', async () => {
    api({}, project({ latest_job: job() }))
    const { card } = await openCard()
    act(() => {
      MockEventSource.last.open()
      MockEventSource.last.emit('snapshot', { project: SLUG, job: job(), progress: { done: 4, failed: 0, pending: 6, total: 10 }, running: true })
    })
    expect(within(card).getByRole('button', { name: 'Run analysis' })).toBeDisabled()
    expect(within(card).getByRole('button', { name: 'Edit glossary' })).toBeEnabled()
  })

  it('reloads the glossary when a run’s analysis is done', async () => {
    let entries: GlossaryEntry[] = []
    const server = api({ [`GET ${BASE}/glossary`]: () => ({ entries }) }, project({ latest_job: job() }))
    await openCard()
    act(() => {
      MockEventSource.last.open()
      MockEventSource.last.emit('snapshot', { project: SLUG, job: job(), progress: { done: 0, failed: 0, pending: 10, total: 10 }, running: true })
    })
    const before = server.calls(`GET ${BASE}/glossary`).length
    entries = GLOSSARY
    const event = (seq: number, type: string) => ({ seq, type, project: SLUG, job_id: 1, at: '2026-12-04T10:00:00Z', data: { stage: 'analyze' } })
    act(() => MockEventSource.last.emit('stage.started', event(1, 'stage.started'), 'run-1'))
    act(() => MockEventSource.last.emit('stage.completed', event(2, 'stage.completed'), 'run-2'))
    await waitFor(() => expect(server.calls(`GET ${BASE}/glossary`).length).toBe(before + 1))
    await waitFor(() => expect(status()).toHaveTextContent(/^2 terms \(1 from the analysis\)/))
  })

  it('opens the Glossary and style sheet', async () => {
    api()
    const { card } = await openCard()
    fireEvent.click(within(card).getByRole('button', { name: 'Edit glossary' }))
    const sheet = await screen.findByRole('dialog', { name: 'Glossary and style' })
    expect(await within(sheet).findByLabelText('Style notes')).toHaveValue('')
    expect(within(sheet).getByText(/No terms yet\./)).toBeInTheDocument()
  })
})
