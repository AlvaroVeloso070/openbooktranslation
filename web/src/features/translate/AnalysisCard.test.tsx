import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useLocale } from '@/i18n'
import type { GlossaryEntry, PipelineConfig, ProjectOut } from '@/lib/api/types'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { config, job, project, summary } from '@/lib/testing/fixtures'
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
afterEach(() => vi.unstubAllGlobals())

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

  it('runs the analysis and follows its result', async () => {
    let entries: GlossaryEntry[] = []
    let book = project()
    const server = api({
      [`GET ${BASE}`]: () => book,
      [`GET ${BASE}/glossary`]: () => ({ entries }),
      [`POST ${BASE}/analyze`]: () => {
        entries = [GLOSSARY[0]]
        book = project({ analyzed_at: '2026-12-05T14:32:00Z' })
        return { added: [GLOSSARY[0]], proposed: 1, style_notes: '', sampled_blocks: 4, sampled_tokens: 300, batches: 1 }
      },
    })
    const { card } = await openCard()
    fireEvent.click(await within(card).findByRole('button', { name: 'Run analysis' }))
    await waitFor(() => expect(server.calls(`POST ${BASE}/analyze`)).toHaveLength(1))
    expect(await screen.findByText('Analysis done: 1 new glossary entry')).toBeInTheDocument()
    await waitFor(() => expect(status()).toHaveTextContent(/^1 term \(1 from the analysis\) · No style notes · Analyzed /))
    expect(within(card).getByRole('button', { name: 'Analyze again' })).toBeEnabled()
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
