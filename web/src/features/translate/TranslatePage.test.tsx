import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ANALYSIS_POLL_MS } from '@/features/book/useAnalysis'
import { useLocale } from '@/i18n'
import type { EngineOut, JobEvent, JobOut, ProjectOut } from '@/lib/api/types'
import { AUTO_RESUME_KEY } from '@/lib/run'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { analysisDone, analysisRun, config, counts, job, jsonResponse, project, summary } from '@/lib/testing/fixtures'
import { MockEventSource } from '@/lib/testing/mockEventSource'
import { useServer } from '@/stores/server'
import { useUi } from '@/stores/ui'

const SLUG = 'three-fables'
const BASE = `/api/projects/${SLUG}`

const engine = (id: string, name: string, overrides: Partial<EngineOut> = {}): EngineOut => ({
  id,
  display_name: name,
  subscription_based: false,
  setup_hint: `Install ${name}.`,
  capabilities: { structured_output: true, reports_usage: true, supports_effort: true, subscription_based: false, review_scope: 'findings' },
  configured: true,
  ...overrides,
})

const ENGINES = [
  engine('claude-subscription', 'Claude subscription', { subscription_based: true, setup_hint: 'Run `claude`, then `/login`.' }),
  engine('fake', 'Fake engine', {
    capabilities: { structured_output: true, reports_usage: false, supports_effort: false, subscription_based: false, review_scope: 'findings' },
  }),
]

const MODELS = {
  'claude-subscription': {
    engine: 'claude-subscription',
    models: [
      { id: 'claude-opus-5-5', display_name: 'Claude Opus 5.5', default: true },
      { id: 'claude-haiku-5-5', display_name: 'Claude Haiku 5.5', default: false },
    ],
  },
  fake: { engine: 'fake', models: [{ id: 'm', display_name: 'Fake model', default: true }] },
}

let seq = 0
const event = (type: JobEvent['type'], data: Record<string, unknown> = {}, at = '2026-12-04T10:00:00Z'): JobEvent => ({
  seq: ++seq,
  type,
  project: SLUG,
  job_id: 1,
  at,
  data,
})

/** Deliver an event on the job's stream, with an SSE id. */
function emit(e: JobEvent) {
  act(() => MockEventSource.last.emit(e.type, e, `run-${e.seq}`))
}

function snapshot(j: JobOut, progress = { done: 4, failed: 0, pending: 6, total: 10 }) {
  act(() => {
    MockEventSource.last.open()
    MockEventSource.last.emit('snapshot', { project: SLUG, job: j, progress, running: j.status === 'running' })
  })
}

function api(overrides: Record<string, unknown> = {}, book: ProjectOut = project({ latest_job: job() })) {
  return mockApi({
    'GET /api/projects': [summary()],
    'GET /api/health': { status: 'ok', version: '1.0.0', engine_override: null },
    [`GET ${BASE}`]: book,
    [`GET ${BASE}/pipeline`]: config({ engine: { id: 'fake', model: 'm', effort: 'medium', concurrency: 1 } }),
    'GET /api/engines': ENGINES,
    'GET /api/engines/claude-subscription/models': MODELS['claude-subscription'],
    'GET /api/engines/fake/models': MODELS.fake,
    ...overrides,
  })
}

/** Open the screen and wait for its job stream. */
async function open(path = `/books/${SLUG}`) {
  const view = renderApp(path)
  await screen.findByRole('heading', { level: 2, name: 'Three Fables' })
  return view
}

const bookBar = () => screen.getByRole('progressbar', { name: 'Book translated' })
const reviewBar = () => screen.getByRole('progressbar', { name: 'Book reviewed' })

/** The book with every paragraph translated (its latest job still running, e.g. in review). */
const translatedBook = (overrides: Partial<ProjectOut> = {}) =>
  project({
    latest_job: job(),
    tokens_done: 1000,
    progress: counts({ pending: 0, done: 10 }),
    documents: project().documents.map((d) => ({ ...d, progress: { ...d.progress, pending: 0, done: d.progress.total } })),
    ...overrides,
  })

const RUSSIAN = {
  title: 'Преступление и наказание',
  authors: ['Фёдор Достоевский'],
  translated_title: 'Crime e Castigo',
  translated_authors: ['Fiódor Dostoiévski'],
}

beforeEach(() => {
  resetStores()
  MockEventSource.reset()
  vi.stubGlobal('EventSource', MockEventSource)
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
  seq = 0
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('Translate screen', () => {
  it('shows the book, its chapters and the start button', async () => {
    const server = api({}, project())
    await open()
    expect(screen.getByRole('heading', { level: 1, name: 'Translate' })).toBeInTheDocument()
    expect(screen.getByText(/^English → /)).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'One' })).toHaveAttribute('aria-valuenow', '40')
    expect(screen.getByTestId('run-count')).toHaveTextContent('4 of 10 paragraphs')
    expect(screen.getByTestId('run-status')).toHaveTextContent('Stopped')
    // No job: no stream.
    expect(MockEventSource.instances).toHaveLength(0)

    server.fetch.mockClear()
    const started = api({ [`POST ${BASE}/jobs`]: job({ id: 7 }) }, project())
    fireEvent.click(screen.getByRole('button', { name: 'Continue translation' }))
    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1))
    expect(MockEventSource.last.url).toBe(`${BASE}/jobs/7/events`)
    expect(await started.calls(`POST ${BASE}/jobs`)[0].json()).toEqual({ scope: null })
  })

  it('keeps the translation from starting while the analysis runs', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      let run = analysisRun()
      const server = api({ [`GET ${BASE}/analysis`]: () => run }, project({ analysis: run, progress: counts({ done: 0, pending: 10 }) }))
      await open()
      const start = screen.getByRole('button', { name: 'Start translation' })
      expect(start).toBeDisabled()
      expect(screen.getByTestId('analysis-status')).toHaveTextContent('Analyzing the book…')

      run = analysisDone()
      await act(() => vi.advanceTimersByTimeAsync(ANALYSIS_POLL_MS))
      await waitFor(() => expect(screen.getByRole('button', { name: 'Start translation' })).toBeEnabled())
      expect(server.calls(`POST ${BASE}/jobs`)).toHaveLength(0)
    } finally {
      vi.useRealTimers()
    }
  })

  it('catches up with a run that ended before its stream connected', async () => {
    api({}, project())
    await open()
    api({ [`POST ${BASE}/jobs`]: job({ id: 7 }) }, project())
    fireEvent.click(screen.getByRole('button', { name: 'Continue translation' }))
    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1))

    // The whole run happened before the stream opened: its snapshot is all there is.
    const done = { pending: 0, in_progress: 0, done: 10, failed: 0, edited: 0, total: 10 }
    const finished = job({ id: 7, status: 'completed', finished_at: '2026-12-04T10:00:05Z' })
    const server = api(
      {},
      project({
        latest_job: finished,
        progress: done,
        documents: project().documents.map((d) => ({ ...d, progress: { ...d.progress, pending: 0, done: d.progress.total } })),
      }),
    )
    snapshot(finished, { done: 10, failed: 0, pending: 0, total: 10 })

    // The project is fetched again, so the chapters and the banner show the finished book.
    await waitFor(() => expect(screen.getByTestId('run-status')).toHaveTextContent('Translated'))
    expect(server.calls(`GET ${BASE}`).length).toBeGreaterThan(0)
    expect(screen.getByRole('region', { name: 'Translated' })).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'One' })).toHaveAttribute('aria-valuenow', '100')
    expect(within(screen.getByRole('list', { name: 'Activity' })).getByText('Translation finished')).toBeInTheDocument()
  })

  it('follows the job on its event stream: progress, time left, speed and activity', async () => {
    api()
    await open()
    expect(MockEventSource.last.url).toBe(`${BASE}/jobs/1/events`)
    snapshot(job())
    expect(screen.getByTestId('run-status')).toHaveTextContent('Translating One')
    expect(screen.getByTestId('time-left')).toHaveTextContent('Estimating time left…')

    // Three chunks a minute apart: 200 tokens and 4 paragraphs over two minutes.
    const chunk = (ids: string[], at: string) => emit(event('chunk.completed', { block_ids: ids, tokens: 100, usage: null, model: 'm' }, at))
    chunk(['0000-00003', '0000-00004'], '2026-12-04T10:00:00Z')
    chunk(['0000-00005', '0001-00001'], '2026-12-04T10:01:00Z')
    chunk(['0001-00002', '0001-00003'], '2026-12-04T10:02:00Z')
    emit(event('job.progress', { done: 8, failed: 0, pending: 2, total: 10 }))

    expect(bookBar()).toHaveAttribute('aria-valuenow', '80')
    expect(screen.getByTestId('run-count')).toHaveTextContent('8 of 10 paragraphs')
    // 600 tokens left (the project's tokens - tokens_done) at 100 tokens a minute.
    expect(screen.getByTestId('time-left')).toHaveTextContent('About 6 min left')
    expect(screen.getByTestId('time-left')).toHaveTextContent(/Done around/)
    expect(screen.getByText('2 paragraphs a minute')).toBeInTheDocument()
    const feed = screen.getByRole('list', { name: 'Activity' })
    expect(within(feed).getAllByText('One: 2 paragraphs')).toHaveLength(2)
    expect(within(feed).getByText('Two: 2 paragraphs')).toBeInTheDocument()
  })

  it('keeps the sidebar’s "In progress" entry on the same live counts as the screen', async () => {
    api({ 'GET /api/projects': [summary({ progress: counts({ done: 1, pending: 9 }), latest_job: job() })] })
    await open()
    snapshot(job())
    const nav = screen.getByRole('navigation', { name: 'Main' })
    const entry = () => within(nav).getByRole('link', { name: /^Three Fables/ })
    await waitFor(() => expect(entry()).toHaveTextContent('40%'))
    emit(event('job.progress', { done: 7, failed: 0, pending: 3, total: 10 }))
    expect(screen.getByTestId('run-count')).toHaveTextContent('7 of 10 paragraphs')
    expect(entry()).toHaveTextContent('70%')
  })

  it('counts paragraphs with open findings in the sidebar’s Review badge', async () => {
    api(
      {},
      project({ latest_job: job(), progress: counts({ done: 8, failed: 1, pending: 1 }), findings: { total: 3, blocks: 2, by_check: {}, by_severity: {} } }),
    )
    await open()
    const group = screen.getByRole('group', { name: 'This book' })
    expect(within(group).getByRole('link', { name: /Review/ })).toHaveTextContent('3')
  })

  it('shows the title in the target language, with the original in parentheses', async () => {
    api({}, project(RUSSIAN))
    renderApp(`/books/${SLUG}`)
    const heading = await screen.findByRole('heading', { level: 2, name: /^Crime e Castigo/ })
    expect(within(heading).getByTestId('original-title')).toHaveTextContent('(Преступление и наказание)')
    expect(within(heading).getByTestId('original-title')).toHaveAttribute('lang', 'en')
    const authors = screen.getByTestId('original-authors')
    expect(authors).toHaveTextContent('(Фёдор Достоевский)')
    expect(authors.parentElement).toHaveTextContent(/^Fiódor Dostoiévski\s*\(Фёдор Достоевский\)$/)
    expect(screen.getByRole('heading', { level: 1, name: 'Translate' }).parentElement).toHaveTextContent('Crime e Castigo')
  })

  it('shows no original when the title is not translated or reads the same', async () => {
    api({}, project({ title: 'Dracula', authors: ['Bram Stoker'], translated_title: 'Drácula', translated_authors: ['Bram Stoker'] }))
    renderApp(`/books/${SLUG}`)
    await screen.findByRole('heading', { level: 2, name: /^Drácula/ })
    expect(screen.getByTestId('original-title')).toHaveTextContent('(Dracula)')
    expect(screen.queryByTestId('original-authors')).not.toBeInTheDocument()
  })

  it('shows the title a run suggests once it is saved', async () => {
    const server = api()
    await open()
    expect(screen.queryByTestId('original-title')).not.toBeInTheDocument()
    snapshot(job())
    api({}, project({ latest_job: job(), translated_title: 'Três Fábulas', translated_authors: ['Esopo'] }))
    emit(event('stage.completed', { stage: 'metadata', title: 'Três Fábulas', authors: ['Esopo'], saved: true }))
    expect(await screen.findByRole('heading', { level: 2, name: /^Três Fábulas/ })).toHaveTextContent('(Three Fables)')
    expect(server.calls(`GET ${BASE}`)).toHaveLength(1)
  })

  it('shows the quality stages and the findings', async () => {
    api({}, project({ latest_job: job(), findings: { total: 3, blocks: 2, by_check: { length_ratio: 2, glossary: 1 }, by_severity: {} } }))
    await open()
    snapshot(job())
    emit(event('stage.started', { stage: 'review', llm_pass: true }))
    const quality = screen.getByRole('region', { name: 'Quality' })
    expect(within(quality).getByRole('status')).toHaveTextContent('Reviewing the translation…')
    expect(within(quality).getByText(/3 findings to look at: Length 2, Glossary 1\./)).toBeInTheDocument()
    expect(within(quality).getByRole('link', { name: 'Review them' })).toHaveAttribute('href', `/books/${SLUG}/review`)
  })

  it('follows the review on a bar of its own, with its time left and speed', async () => {
    api({}, translatedBook())
    await open()
    snapshot(job(), { done: 10, failed: 0, pending: 0, total: 10 })
    emit(event('stage.started', { stage: 'review', llm_pass: true }))

    // The checks first: a bar with no value yet, and the translation's line says what runs.
    const review = screen.getByTestId('review-progress')
    expect(review).toHaveTextContent('Checking the translation…')
    expect(reviewBar()).not.toHaveAttribute('aria-valuenow')
    expect(screen.getByTestId('run-status')).toHaveTextContent('Translated · reviewing')
    expect(screen.queryByTestId('time-left')).not.toBeInTheDocument()

    // Then the LLM pass: 10 paragraphs in two minutes, 10 left.
    const progress = (done: number, blocks: number, at: string, corrected = 0) => emit(event('review.progress', { done, total: 20, blocks, corrected }, at))
    progress(0, 0, '2026-12-04T10:00:00Z')
    progress(5, 5, '2026-12-04T10:01:00Z')
    emit(event('chunk.revised', { block_ids: ['0000-00001'] }))
    progress(10, 5, '2026-12-04T10:02:00Z', 1)

    expect(reviewBar()).toHaveAttribute('aria-valuenow', '50')
    expect(review).toHaveTextContent('Review · 50%')
    expect(review).toHaveTextContent('10 of 20 paragraphs reviewed · 1 corrected')
    expect(screen.getByTestId('review-time-left')).toHaveTextContent('About 2 min left')
    expect(screen.getByTestId('review-time-left')).toHaveTextContent(/Done around/)
    expect(screen.getByText('Review speed').nextSibling).toHaveTextContent('5 paragraphs a minute')

    emit(event('stage.completed', { stage: 'review', llm_pass: true, revised: 2, findings: 0 }))
    expect(reviewBar()).toHaveAttribute('aria-valuenow', '100')
    expect(review).toHaveTextContent('Review done · 2 corrected')
    expect(screen.queryByTestId('review-time-left')).not.toBeInTheDocument()
  })

  it('gets the review back from the snapshot of a reopened screen', async () => {
    api({}, translatedBook())
    await open()
    act(() => {
      MockEventSource.last.open()
      MockEventSource.last.emit('snapshot', {
        project: SLUG,
        job: job(),
        progress: { done: 10, failed: 0, pending: 0, total: 10 },
        running: true,
        recent_events: [
          event('stage.started', { stage: 'review', llm_pass: true }),
          event('review.progress', { done: 0, total: 8, blocks: 0, corrected: 0 }, '2026-12-04T10:00:00Z'),
          event('review.progress', { done: 2, total: 8, blocks: 2, corrected: 0 }, '2026-12-04T10:01:00Z'),
          event('review.progress', { done: 4, total: 8, blocks: 2, corrected: 1 }, '2026-12-04T10:02:00Z'),
        ],
      })
    })
    expect(reviewBar()).toHaveAttribute('aria-valuenow', '50')
    expect(screen.getByTestId('review-progress')).toHaveTextContent('4 of 8 paragraphs reviewed · 1 corrected')
    expect(screen.getByTestId('review-time-left')).toHaveTextContent('About 2 min left')
  })

  it('shows how long the translation, the review and the whole took, the running stage counting', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'], now: new Date('2026-12-04T11:30:00Z') })
    const durations = {
      analyze_ms: 120_000,
      translate_ms: 72 * 60_000,
      review_ms: 0,
      current_stage: 'review' as const,
      current_started_at: '2026-12-04T11:28:30Z',
    }
    api({}, translatedBook({ durations }))
    await open()

    const times = screen.getByRole('group', { name: 'Time spent' })
    expect(times).toHaveTextContent('Translation1 h 12 min')
    expect(times).toHaveTextContent('Review1 min')
    expect(times).toHaveTextContent('Total1 h 15 min (includes 2 min of preparation)')
    // The stream has not said anything yet: the book says the review runs.
    expect(screen.getByTestId('review-progress')).toHaveTextContent('Checking the translation…')

    act(() => vi.advanceTimersByTime(60_000))
    expect(times).toHaveTextContent('Review2 min')
    expect(times).toHaveTextContent('Total1 h 16 min')
  })

  it('shows no times for a book translated before they were recorded', async () => {
    api({}, translatedBook())
    await open()
    expect(screen.queryByTestId('stage-times')).not.toBeInTheDocument()
    expect(screen.queryByTestId('review-progress')).not.toBeInTheDocument()
  })

  it('waits for job.paused before it offers Resume, and for job.resumed after it', async () => {
    const server = api({
      [`POST ${BASE}/jobs/1/pause`]: job(),
      [`POST ${BASE}/jobs/1/resume`]: job({ status: 'paused' }),
    })
    await open()
    snapshot(job())

    fireEvent.click(screen.getByRole('button', { name: 'Pause' }))
    await waitFor(() => expect(server.calls(`POST ${BASE}/jobs/1/pause`)).toHaveLength(1))
    // The answer is the job before the pause: still running, buttons held.
    expect(screen.getByRole('button', { name: 'Pause' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Stop' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Resume' })).not.toBeInTheDocument()

    emit(event('job.paused', { reason: 'user', resume_after: null, done: 5, failed: 0, pending: 5, total: 10 }))
    expect(screen.getByRole('button', { name: 'Resume' })).toBeEnabled()
    expect(screen.getByRole('region', { name: 'Paused' })).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Activity' })).toHaveTextContent('Paused')

    fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
    await waitFor(() => expect(server.calls(`POST ${BASE}/jobs/1/resume`)).toHaveLength(1))
    expect(screen.getByRole('button', { name: 'Resume' })).toBeDisabled()
    emit(event('job.resumed', { done: 5, failed: 0, pending: 5, total: 10 }))
    expect(screen.getByRole('button', { name: 'Pause' })).toBeEnabled()
  })

  it('waits for job.cancelled after Stop', async () => {
    const server = api({ [`POST ${BASE}/jobs/1/cancel`]: job() })
    await open()
    snapshot(job())
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    await waitFor(() => expect(server.calls(`POST ${BASE}/jobs/1/cancel`)).toHaveLength(1))
    expect(screen.getByRole('button', { name: 'Pause' })).toBeDisabled()
    emit(event('job.cancelled', { done: 5, failed: 0, pending: 5, total: 10 }))
    expect(await screen.findByRole('button', { name: 'Continue translation' })).toBeEnabled()
    expect(screen.getByRole('list', { name: 'Activity' })).toHaveTextContent('Stopped. Finished paragraphs are kept.')
  })

  it('counts down a rate limit and resumes on its own when auto-resume is on', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'], now: new Date('2026-12-04T10:00:00Z') })
    const server = api({ [`POST ${BASE}/jobs/1/resume`]: job({ status: 'paused' }) })
    await open()
    const resumeAfter = new Date(Date.now() + 65_000).toISOString()
    snapshot(job({ status: 'paused', reason: 'rate_limited', resume_after: resumeAfter }))

    const banner = screen.getByRole('region', { name: 'Rate limit' })
    expect(within(banner).getByTestId('countdown')).toHaveTextContent('1:05')
    expect(screen.getByTestId('run-status')).toHaveTextContent('Waiting for the rate limit')

    act(() => vi.advanceTimersByTime(30_000))
    expect(within(banner).getByTestId('countdown')).toHaveTextContent('0:35')
    expect(server.calls(`POST ${BASE}/jobs/1/resume`)).toHaveLength(0)

    // Auto-resume is kept for this book.
    fireEvent.click(within(banner).getByRole('switch', { name: 'Resume automatically' }))
    expect(localStorage.getItem(AUTO_RESUME_KEY(SLUG))).toBe('1')
    expect(banner).toHaveTextContent('Translation resumes on its own in 0:35')

    act(() => vi.advanceTimersByTime(35_000))
    await waitFor(() => expect(server.calls(`POST ${BASE}/jobs/1/resume`)).toHaveLength(1))
    act(() => vi.advanceTimersByTime(5_000))
    expect(server.calls(`POST ${BASE}/jobs/1/resume`)).toHaveLength(1)
  })

  it('remembers auto-resume per book', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'], now: new Date('2026-12-04T10:00:00Z') })
    localStorage.setItem(AUTO_RESUME_KEY(SLUG), '1')
    const server = api({ [`POST ${BASE}/jobs/1/resume`]: job({ status: 'paused' }) })
    await open()
    snapshot(job({ status: 'paused', reason: 'rate_limited', resume_after: new Date(Date.now() + 3_000).toISOString() }))
    expect(screen.getByRole('switch', { name: 'Resume automatically' })).toBeChecked()
    act(() => vi.advanceTimersByTime(3_000))
    await waitFor(() => expect(server.calls(`POST ${BASE}/jobs/1/resume`)).toHaveLength(1))
  })

  it('does not resume on its own with auto-resume off', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'], now: new Date('2026-12-04T10:00:00Z') })
    const server = api({ [`POST ${BASE}/jobs/1/resume`]: job({ status: 'paused' }) })
    await open()
    snapshot(job({ status: 'paused', reason: 'rate_limited', resume_after: new Date(Date.now() + 3_000).toISOString() }))
    act(() => vi.advanceTimersByTime(5_000))
    const banner = screen.getByRole('region', { name: 'Rate limit' })
    expect(banner).toHaveTextContent('The limit should be lifted now.')
    expect(server.calls(`POST ${BASE}/jobs/1/resume`)).toHaveLength(0)
    fireEvent.click(within(banner).getByRole('button', { name: 'Resume now' }))
    await waitFor(() => expect(server.calls(`POST ${BASE}/jobs/1/resume`)).toHaveLength(1))
  })

  it('shows the sign-in banner with the engine’s hint', async () => {
    api()
    await open()
    snapshot(job())
    emit(event('job.paused', { reason: 'auth_required', message: 'The claude CLI is not logged in.', hint: 'Run `claude`, then `/login`.' }))
    const banner = screen.getByRole('region', { name: 'Sign-in needed' })
    expect(banner).toHaveTextContent('The claude CLI is not logged in.')
    expect(within(banner).getByText('claude', { selector: 'code' })).toBeInTheDocument()
    expect(within(banner).getByRole('button', { name: 'Resume' })).toBeEnabled()
  })

  it('lists failed paragraphs and retries them once the run is over', async () => {
    const withFailure = (status: JobOut['status']) =>
      project({
        latest_job: job({ status }),
        progress: { pending: 0, in_progress: 0, done: 9, failed: 1, edited: 0, total: 10 },
        documents: project().documents.map((d) => ({
          ...d,
          progress: d.idx === 1 ? { ...d.progress, pending: 0, done: 4, failed: 1 } : { ...d.progress, pending: 0, done: 5 },
        })),
      })
    const failedBlock = { id: '0001-00002', document_idx: 1, error: 'The reply was not valid JSON', status: 'failed' }
    let book = project({ latest_job: job() })
    const server = api({
      [`GET ${BASE}`]: () => book,
      [`GET ${BASE}/documents/1/blocks`]: { items: [failedBlock], total: 1, offset: 0, limit: 500 },
      [`POST ${BASE}/blocks/0001-00002/retranslate`]: { job: job({ id: 2, status: 'completed' }), done: ['0001-00002'], failed: [] },
    })
    await open()
    snapshot(job())

    // The server stores the failure before it reports it.
    book = withFailure('running')
    emit(event('chunk.failed', { block_ids: ['0001-00002'], error: 'The reply was not valid JSON', kind: 'InvalidOutput' }))
    expect(screen.getByRole('list', { name: 'Activity' })).toHaveTextContent('Two: 1 paragraph failed. The reply was not valid JSON.')
    const failed = screen.getByRole('region', { name: 'Could not translate' })
    // A run is going: retry waits.
    expect(within(failed).getByRole('button', { name: 'Retry Two, 1 paragraph' })).toBeDisabled()

    book = withFailure('completed')
    emit(event('job.completed', { done: 9, failed: 1, pending: 0, total: 10 }))
    await screen.findByRole('region', { name: 'Failed paragraphs' })
    const retry = await within(screen.getByRole('region', { name: 'Could not translate' })).findByRole('button', { name: 'Retry Two, 1 paragraph' })
    await waitFor(() => expect(retry).toBeEnabled())

    book = project({ latest_job: job({ status: 'completed' }), progress: { pending: 0, in_progress: 0, done: 10, failed: 0, edited: 0, total: 10 } })
    fireEvent.click(retry)
    await waitFor(() => expect(server.calls(`POST ${BASE}/blocks/0001-00002/retranslate`)).toHaveLength(1))
    expect(await server.calls(`POST ${BASE}/blocks/0001-00002/retranslate`)[0].json()).toEqual({ force: false })
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Could not translate' })).not.toBeInTheDocument())
  })

  it('drops a failure from the list once a later chunk translates it', async () => {
    let book = project({ latest_job: job() })
    api({ [`GET ${BASE}`]: () => book })
    await open()
    snapshot(job())
    emit(event('chunk.failed', { block_ids: ['0001-00002'], error: 'timeout', kind: 'EngineUnavailable' }))
    expect(screen.getByRole('region', { name: 'Could not translate' })).toBeInTheDocument()
    // The run retried it (no failed paragraph is stored any more) and finished.
    book = project({ latest_job: job({ status: 'completed' }), progress: { pending: 0, in_progress: 0, done: 10, failed: 0, edited: 0, total: 10 } })
    emit(event('job.completed', { done: 10, failed: 0, pending: 0, total: 10 }))
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Could not translate' })).not.toBeInTheDocument())
    expect(screen.getByRole('region', { name: 'Translated' })).toBeInTheDocument()
  })

  it('shows the server’s message when a control fails', async () => {
    api({ [`POST ${BASE}/jobs`]: () => jsonResponse(409, { error: { code: 'project_locked', message: 'Another process is using this book.' } }) }, project())
    await open()
    fireEvent.click(screen.getByRole('button', { name: 'Continue translation' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Another process is using this book.', undefined))
    expect(screen.getByRole('button', { name: 'Continue translation' })).toBeEnabled()
  })
})

describe('Translate screen in other languages', () => {
  it('follows a change of language while open', async () => {
    api({}, project())
    await open()
    expect(screen.getByRole('button', { name: 'Continue translation' })).toBeInTheDocument()

    act(() => useLocale.setState({ locale: 'pt' }))
    expect(screen.getByRole('heading', { level: 1, name: 'Traduzir' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continuar tradução' })).toBeInTheDocument()
    expect(screen.getByTestId('run-count')).toHaveTextContent('4 de 10 parágrafos')
    expect(screen.getByTestId('run-status')).toHaveTextContent('Parada')
    expect(screen.getByRole('progressbar', { name: 'Livro traduzido' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Capítulos' })).toBeInTheDocument()
  })

  it('writes the run, the activity and the banners in Spanish', async () => {
    useLocale.setState({ locale: 'es' })
    api()
    await open()
    snapshot(job())
    expect(screen.getByRole('button', { name: /Pausar/ })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Medio' })).toBeInTheDocument()
    emit(event('chunk.completed', { block_ids: ['0001-00001', '0001-00002'], tokens: 40, usage: null, model: 'm' }))
    expect(within(screen.getByRole('region', { name: 'Progreso' })).getByText('Velocidad')).toBeInTheDocument()
    const feed = screen.getByRole('list', { name: 'Actividad' })
    expect(within(feed).getByText('Two: 2 párrafos')).toBeInTheDocument()

    emit(event('job.paused', { reason: 'user' }))
    expect(await screen.findByRole('region', { name: 'En pausa' })).toHaveTextContent(/No se envía nada al motor/)
    expect(within(feed).getByText('En pausa')).toBeInTheDocument()
  })
})

/** A response the test releases when it wants (a slow health check). */
function deferred<T>() {
  let resolve: (value: T) => void = () => undefined
  const promise = new Promise<T>((r) => {
    resolve = r
  })
  return { promise, resolve }
}

describe('Engine and model select', () => {
  it('never lists an engine that is not set up, not even while its check runs, and links to the engine settings', async () => {
    const claudeHealth = deferred<unknown>()
    const server = api({
      'GET /api/engines': [{ ...ENGINES[0], configured: false }, ENGINES[1]],
      'GET /api/engines/claude-subscription/health': () => claudeHealth.promise,
      'GET /api/engines/fake/health': { engine: 'fake', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false },
    })
    const { user } = await open()
    snapshot(job({ status: 'completed' }))
    const trigger = await screen.findByRole('combobox', { name: 'Engine and model' })
    await waitFor(() => expect(trigger).toBeEnabled())
    expect(trigger).toHaveTextContent('Fake engine')
    await waitFor(() => expect(trigger).toHaveTextContent('Fake model'))

    await user.click(trigger)
    // At once, with its check still running: the engine that is not set up is not there.
    const listbox = screen.getByRole('listbox')
    expect(screen.queryByRole('option', { name: /Claude Opus 5\.5/ })).not.toBeInTheDocument()
    expect(within(listbox).queryByText('Claude subscription')).not.toBeInTheDocument()
    expect(screen.getByRole('option', { name: /Fake model/ })).not.toHaveAttribute('aria-disabled')
    expect(server.calls('GET /api/engines/claude-subscription/health')).toHaveLength(1)

    // Its check answers that it is not signed in: still not there, and no message about it.
    claudeHealth.resolve({
      engine: 'claude-subscription',
      status: 'auth_required',
      message: 'Not logged in.',
      hint: 'Run `claude`, then `/login`.',
      checked_at: '2026-12-04T10:00:00Z',
      cached: false,
    })
    await waitFor(() => expect(server.calls('GET /api/engines')).toHaveLength(2))
    await act(async () => {
      await claudeHealth.promise
    })
    expect(screen.queryByRole('option', { name: /Claude Opus 5\.5/ })).not.toBeInTheDocument()
    expect(within(listbox).queryByText('Not logged in.')).not.toBeInTheDocument()

    await user.click(screen.getByRole('option', { name: 'Set up another engine…' }))
    expect(await screen.findByRole('dialog', { name: 'Settings' })).toBeInTheDocument()
    expect(useUi.getState().settingsSection).toBe('engines')
    expect(server.calls(`PUT ${BASE}/pipeline`)).toHaveLength(0)
  })

  it('lists a configured engine with its models from the first render, before its check answers', async () => {
    const claudeHealth = deferred<unknown>()
    api({
      'GET /api/engines/claude-subscription/health': () => claudeHealth.promise,
      'GET /api/engines/fake/health': { engine: 'fake', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false },
    })
    const { user } = await open()
    snapshot(job({ status: 'completed' }))
    const trigger = await screen.findByRole('combobox', { name: 'Engine and model' })
    await waitFor(() => expect(trigger).toBeEnabled())

    await user.click(trigger)
    const opus = screen.getByRole('option', { name: /Claude Opus 5\.5/ })
    expect(opus).not.toHaveAttribute('aria-disabled')
    expect(within(screen.getByRole('listbox')).getByLabelText('Checking')).toBeInTheDocument()
    claudeHealth.resolve({ engine: 'claude-subscription', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false })
    await waitFor(() => expect(within(screen.getByRole('listbox')).queryByLabelText('Checking')).not.toBeInTheDocument())
    expect(screen.getByRole('option', { name: /Claude Opus 5\.5/ })).toBeInTheDocument()
  })

  it('shows an engine the server cannot tell about as checking, without models, until its check answers', async () => {
    const claudeHealth = deferred<unknown>()
    api({
      'GET /api/engines': [{ ...ENGINES[0], configured: null }, ENGINES[1]],
      'GET /api/engines/claude-subscription/health': () => claudeHealth.promise,
      'GET /api/engines/fake/health': { engine: 'fake', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false },
    })
    const { user } = await open()
    snapshot(job({ status: 'completed' }))
    const trigger = await screen.findByRole('combobox', { name: 'Engine and model' })
    await waitFor(() => expect(trigger).toBeEnabled())

    await user.click(trigger)
    const listbox = screen.getByRole('listbox')
    expect(within(listbox).getByText('Claude subscription')).toBeInTheDocument()
    expect(within(listbox).getByText('Checking whether it is set up…')).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /Claude Opus 5\.5/ })).not.toBeInTheDocument()

    claudeHealth.resolve({ engine: 'claude-subscription', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false })
    expect(await screen.findByRole('option', { name: /Claude Opus 5\.5/ })).not.toHaveAttribute('aria-disabled')
    expect(within(listbox).queryByText('Checking whether it is set up…')).not.toBeInTheDocument()
  })

  it('keeps the book’s own engine listed with what is wrong', async () => {
    api({
      [`GET ${BASE}/pipeline`]: config({ engine: { id: 'claude-subscription', model: 'claude-opus-5-5', effort: 'medium', concurrency: 1 } }),
      'GET /api/engines/claude-subscription/health': {
        engine: 'claude-subscription',
        status: 'auth_required',
        message: 'Not logged in.',
        hint: 'Run `claude`, then `/login`.',
        checked_at: '2026-12-04T10:00:00Z',
        cached: false,
      },
      'GET /api/engines/fake/health': { engine: 'fake', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false },
    })
    const { user } = await open()
    snapshot(job({ status: 'completed' }))
    const trigger = await screen.findByRole('combobox', { name: 'Engine and model' })
    await waitFor(() => expect(trigger).toBeEnabled())

    await user.click(trigger)
    const listbox = await screen.findByRole('listbox')
    await waitFor(() => expect(within(listbox).getByText('Needs setup')).toBeInTheDocument())
    expect(within(listbox).getByText('Not logged in.')).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /Claude Opus 5\.5/ })).not.toHaveAttribute('aria-disabled')
    expect(screen.getByRole('option', { name: /Claude Haiku 5\.5/ })).not.toHaveAttribute('aria-disabled')
    expect(screen.queryByRole('option', { name: 'Set up another engine…' })).not.toBeInTheDocument()
  })

  it('leaves the fake engine out unless the book uses it', async () => {
    api({
      [`GET ${BASE}/pipeline`]: config({ engine: { id: 'claude-subscription', model: 'claude-opus-5-5', effort: 'medium', concurrency: 1 } }),
      'GET /api/engines/claude-subscription/health': { engine: 'claude-subscription', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false },
      'GET /api/engines/fake/health': { engine: 'fake', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false },
    })
    const { user } = await open()
    snapshot(job({ status: 'completed' }))
    const trigger = await screen.findByRole('combobox', { name: 'Engine and model' })
    await waitFor(() => expect(trigger).toHaveTextContent('Claude subscription'))
    await waitFor(() => expect(trigger).toBeEnabled())

    await user.click(trigger)
    expect(await screen.findByRole('option', { name: /Claude Opus 5\.5/ })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /Fake model/ })).not.toBeInTheDocument()
    expect(screen.queryByText('Fake engine')).not.toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Set up another engine…' })).not.toBeInTheDocument()
  })

  it('offers to start an Ollama that is installed but stopped', async () => {
    const success = vi.spyOn(toast, 'success').mockImplementation(() => 1)
    vi.spyOn(toast, 'loading').mockImplementation(() => 1)
    let running = false
    const ollamaHealth = () =>
      running
        ? { engine: 'ollama', status: 'ok', message: 'Ollama is running.', can_start: false, checked_at: '2026-12-04T10:00:00Z', cached: false }
        : {
            engine: 'ollama',
            status: 'error',
            message: 'Ollama is installed but not running.',
            can_start: true,
            checked_at: '2026-12-04T10:00:00Z',
            cached: false,
          }
    const server = api({
      'GET /api/engines': [...ENGINES, engine('ollama', 'Ollama')],
      'GET /api/engines/ollama/models': () =>
        running
          ? { engine: 'ollama', models: [{ id: 'gemma4:e4b', display_name: 'gemma4:e4b', default: false }] }
          : { engine: 'ollama', models: [], unavailable_reason: 'Ollama is not reachable.' },
      'GET /api/engines/ollama/health': ollamaHealth,
      'POST /api/engines/ollama/start': () => {
        running = true
        return { engine: 'ollama', started: true, command: 'ollama app.exe', message: 'Ollama is starting.' }
      },
      'GET /api/engines/claude-subscription/health': { engine: 'claude-subscription', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false },
      'GET /api/engines/fake/health': { engine: 'fake', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false },
    })
    const { user } = await open()
    snapshot(job({ status: 'completed' }))
    const trigger = await screen.findByRole('combobox', { name: 'Engine and model' })
    await waitFor(() => expect(trigger).toBeEnabled())

    await user.click(trigger)
    const start = await screen.findByRole('option', { name: 'Start Ollama' })
    expect(screen.getByText(/Installed, but not running/)).toBeInTheDocument()
    expect(screen.queryByText('Ollama is not reachable.')).not.toBeInTheDocument()
    await user.click(start)

    await waitFor(
      () => expect(success).toHaveBeenCalledWith('Ollama is running.', expect.objectContaining({ description: 'Pick one of its models in the engine list.' })),
      {
        timeout: 3000,
      },
    )
    expect(server.calls('POST /api/engines/ollama/start')).toHaveLength(1)
    expect(server.calls(`PUT ${BASE}/pipeline`)).toHaveLength(0)
    await user.click(trigger)
    expect(await screen.findByRole('option', { name: 'gemma4:e4b' })).not.toHaveAttribute('aria-disabled')
    expect(screen.queryByRole('option', { name: 'Start Ollama' })).not.toBeInTheDocument()
  })

  it('saves a new model in the book’s pipeline', async () => {
    const server = api({
      'GET /api/engines/claude-subscription/health': { engine: 'claude-subscription', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false },
      'GET /api/engines/fake/health': { engine: 'fake', status: 'ok', checked_at: '2026-12-04T10:00:00Z', cached: false },
      [`PUT ${BASE}/pipeline`]: async (r: Request) => (await r.json()) as unknown,
    })
    const { user } = await open()
    snapshot(job({ status: 'completed' }))
    const trigger = await screen.findByRole('combobox', { name: 'Engine and model' })
    await waitFor(() => expect(trigger).toBeEnabled())
    await user.click(trigger)
    await user.click(await screen.findByRole('option', { name: /Claude Haiku 5\.5/ }))
    await waitFor(() => expect(server.calls(`PUT ${BASE}/pipeline`)).toHaveLength(1))
    const body = (await server.calls(`PUT ${BASE}/pipeline`)[0].json()) as ReturnType<typeof config>
    expect(body.engine).toEqual({ id: 'claude-subscription', model: 'claude-haiku-5-5', effort: 'medium', concurrency: 1 })
  })

  it('checks no health under the fake-engine override', async () => {
    const server = api({ 'GET /api/health': { status: 'ok', version: '1.0.0', engine_override: 'fake' } })
    const { user } = await open()
    await waitFor(() => expect(useServer.getState().health?.engine_override).toBe('fake'))
    snapshot(job({ status: 'completed' }))
    const trigger = await screen.findByRole('combobox', { name: 'Engine and model' })
    await waitFor(() => expect(trigger).toBeEnabled())
    await user.click(trigger)
    expect(await screen.findByText(/Demo mode: every job runs on the fake engine/)).toBeInTheDocument()
    expect(server.calls('GET /api/engines/claude-subscription/health')).toHaveLength(0)
    expect(screen.getByRole('option', { name: /Claude Opus 5\.5/ })).not.toHaveAttribute('aria-disabled')
    expect(screen.getByRole('option', { name: /Fake model/ })).toBeInTheDocument()
  })

  it('disables effort for an engine without it', async () => {
    api()
    await open()
    snapshot(job({ status: 'completed' }))
    await waitFor(() => expect(screen.getByRole('radio', { name: 'Medium' })).toBeDisabled())
  })
})
