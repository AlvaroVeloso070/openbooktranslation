/**
 * The prototype's stand-in for the backend: projects, their translation runs and their exports.
 *
 * Runs are driven by a simulator that produces the same events the real SSE stream sends
 * (`chunk.completed`, `chunk.failed`, `job.paused`, ...). `reduce` applies them, so the screens
 * would read a real stream the same way. Simulated time runs faster than real time (`speed`), and
 * the time-left estimate is measured in simulated time.
 */
import { create } from 'zustand'
import type { DocumentOut, EngineId, Effort, ExportOut, JobEvent, OutputFormat, ProjectOut, StatusCounts } from '@/api/types'
import { createEta, pauseEta, recordChunk, resumeEta, type EtaState } from '@/lib/eta'
import { initialProjects, importedProject, sumCounts } from '@/mocks/books'
import type { Device } from './settings'

export interface FeedItem {
  id: number
  /** Simulated time of the event. */
  at: number
  kind: 'started' | 'chunk' | 'failed' | 'paused' | 'rate_limit' | 'resumed' | 'completed' | 'cancelled'
  doc?: number
  blocks?: number
  tokens?: number
  error?: string
}

export interface Run {
  status: 'running' | 'paused' | 'completed' | 'cancelled'
  reason: 'user' | 'rate_limit' | null
  /** Real time (ms) when a rate-limit pause ends. */
  resumeAfter: number | null
  /** Simulated clock (ms). */
  clock: number
  eta: EtaState
  feed: FeedItem[]
  chunks: number
  /** Blocks completed per simulated minute, smoothed. */
  blocksPerMinute: number | null
}

interface LibraryState {
  projects: ProjectOut[]
  runs: Record<string, Run>
  exports: Record<string, ExportOut[]>
  /** Simulated seconds per real second. */
  speed: number
  /** Chance that a chunk fails. */
  failRate: number

  start: (slug: string) => void
  pause: (slug: string) => void
  resume: (slug: string) => void
  cancel: (slug: string) => void
  rateLimit: (slug: string, seconds?: number) => void
  retryFailed: (slug: string) => void
  setEngine: (slug: string, engine: { id: EngineId; model: string; effort?: Effort; concurrency?: number }) => void
  setLanguages: (slug: string, from: string | null, to: string) => void
  importBook: (fileName: string, target: string) => string
  remove: (slug: string) => void
  setCover: (slug: string, url: string | null) => void
  addExport: (slug: string, file: ExportOut) => void
  /** New status counts per chapter, after blocks change on the Review screen. */
  setDocumentCounts: (slug: string, counts: StatusCounts[]) => void
  setSim: (patch: Partial<Pick<LibraryState, 'speed' | 'failRate'>>) => void
  tick: (realMs: number) => void
}

let feedId = 0
const FEED_LIMIT = 60
/** Simulated seconds one chunk takes; a chunk is a handful of paragraphs. */
const CHUNK_SECONDS: Record<Effort, number> = { low: 18, medium: 30, high: 46 }
const BLOCKS_PER_CHUNK = 6

const nowIso = () => new Date().toISOString()

function newRun(clock = Date.now()): Run {
  return { status: 'running', reason: null, resumeAfter: null, clock, eta: createEta(), feed: [], chunks: 0, blocksPerMinute: null }
}

function push(run: Run, item: Omit<FeedItem, 'id'>): FeedItem[] {
  return [{ ...item, id: ++feedId }, ...run.feed].slice(0, FEED_LIMIT)
}

function withDocs(p: ProjectOut, docs: DocumentOut[]): ProjectOut {
  return { ...p, documents: docs, progress: sumCounts(docs.map((d) => d.progress)), updated_at: nowIso() }
}

/** Source tokens still to translate (pending and failed blocks). */
export function remainingTokens(p: ProjectOut): number {
  return p.documents.reduce((n, d) => n + (d.tokens * (d.progress.pending + d.progress.failed)) / Math.max(1, d.blocks), 0)
}

/** Index of the chapter being translated (first with pending blocks), or -1. */
export function currentChapter(p: ProjectOut): number {
  return p.documents.findIndex((d) => d.progress.pending > 0)
}

function setJob(
  p: ProjectOut,
  status: NonNullable<ProjectOut['latest_job']>['status'],
  reason: string | null = null,
  resumeAfter: number | null = null,
): ProjectOut {
  const job = p.latest_job
  const started = status === 'running' && (!job || job.status === 'completed' || job.status === 'cancelled')
  return {
    ...p,
    latest_job: {
      id: started ? (job?.id ?? 0) + 1 : (job?.id ?? 1),
      status,
      reason,
      resume_after: resumeAfter ? new Date(resumeAfter).toISOString() : null,
      started_at: started || !job ? nowIso() : job.started_at,
      finished_at: status === 'completed' || status === 'cancelled' ? nowIso() : null,
      engine: p.engine.id,
      model: p.engine.model,
    },
  }
}

/** Apply one job event to a project and its run (what an SSE consumer would do). */
export function reduce(p: ProjectOut, run: Run, ev: JobEvent): [ProjectOut, Run] {
  switch (ev.type) {
    case 'chunk.completed':
    case 'chunk.failed': {
      const docs = p.documents.map((d) => {
        if (d.idx !== ev.data.document_idx) return d
        const n = Math.min(ev.data.blocks, d.progress.pending)
        return ev.type === 'chunk.completed'
          ? { ...d, progress: { ...d.progress, pending: d.progress.pending - n, done: d.progress.done + n } }
          : { ...d, progress: { ...d.progress, pending: d.progress.pending - n, failed: d.progress.failed + n } }
      })
      let next = withDocs(p, docs)
      if (ev.type === 'chunk.completed') {
        next = {
          ...next,
          usage: {
            ...next.usage,
            calls: next.usage.calls + 1,
            input_tokens: next.usage.input_tokens + Math.round(ev.data.tokens * 2.3),
            output_tokens: next.usage.output_tokens + ev.data.output_tokens,
            cache_read_tokens: next.usage.cache_read_tokens + Math.round(ev.data.tokens * 1.6),
            cost_usd: next.usage.cost_usd === null ? null : next.usage.cost_usd + ev.data.tokens * 0.000012,
          },
        }
        const elapsed = run.eta.window.length ? ev.at - run.eta.window[run.eta.window.length - 1].at : 0
        const instant = elapsed > 0 ? (ev.data.blocks / elapsed) * 60_000 : null
        return [
          next,
          {
            ...run,
            chunks: run.chunks + 1,
            eta: recordChunk(run.eta, { at: ev.at, tokens: ev.data.tokens }),
            blocksPerMinute: instant === null ? run.blocksPerMinute : run.blocksPerMinute === null ? instant : run.blocksPerMinute * 0.9 + instant * 0.1,
            feed: push(run, { at: ev.at, kind: 'chunk', doc: ev.data.document_idx, blocks: ev.data.blocks, tokens: ev.data.tokens }),
          },
        ]
      }
      return [next, { ...run, feed: push(run, { at: ev.at, kind: 'failed', doc: ev.data.document_idx, blocks: ev.data.blocks, error: ev.data.error }) }]
    }
    case 'job.paused': {
      const rl = ev.data.reason === 'rate_limit'
      return [
        setJob(p, 'paused', ev.data.reason, ev.data.resume_after),
        {
          ...run,
          status: 'paused',
          reason: ev.data.reason,
          resumeAfter: ev.data.resume_after,
          eta: pauseEta(run.eta, ev.at),
          feed: push(run, { at: ev.at, kind: rl ? 'rate_limit' : 'paused' }),
        },
      ]
    }
    case 'job.resumed':
      return [
        setJob(p, 'running'),
        { ...run, status: 'running', reason: null, resumeAfter: null, eta: resumeEta(run.eta, ev.at), feed: push(run, { at: ev.at, kind: 'resumed' }) },
      ]
    case 'job.started':
      return [setJob(p, 'running'), { ...run, status: 'running', feed: push(run, { at: ev.at, kind: 'started' }) }]
    case 'job.completed':
      return [setJob(p, 'completed'), { ...run, status: 'completed', feed: push(run, { at: ev.at, kind: 'completed' }) }]
    case 'job.cancelled':
      return [setJob(p, 'cancelled'), { ...run, status: 'cancelled', feed: push(run, { at: ev.at, kind: 'cancelled' }) }]
    case 'job.progress':
      return [p, run]
  }
}

/** Poisson-distributed count, for chunk completions in a tick. */
function poisson(lambda: number): number {
  const l = Math.exp(-lambda)
  let k = 0
  let prob = 1
  do {
    k++
    prob *= Math.random()
  } while (prob > l)
  return k - 1
}

const ERRORS = ['The reply was missing two placeholders', 'The engine took too long to answer', 'The reply was not valid JSON']

/** Events a running job produces over `realMs` of real time. */
function simulate(p: ProjectOut, run: Run, realMs: number, speed: number, failRate: number): JobEvent[] {
  const delta = realMs * speed
  const lambda = (delta / 1000) * (p.engine.concurrency / CHUNK_SECONDS[p.engine.effort])
  const events: JobEvent[] = []
  const pending = p.documents.map((d) => d.progress.pending)
  let n = poisson(lambda)
  let doc = pending.findIndex((x) => x > 0)
  while (n-- > 0 && doc >= 0) {
    const d = p.documents[doc]
    const blocks = Math.min(pending[doc], BLOCKS_PER_CHUNK - 2 + Math.floor(Math.random() * 5))
    pending[doc] -= blocks
    const at = run.clock + Math.random() * delta
    const tokens = Math.round((d.tokens / d.blocks) * blocks * (0.8 + Math.random() * 0.4))
    if (Math.random() < failRate) {
      events.push({ type: 'chunk.failed', at, data: { document_idx: doc, blocks, error: ERRORS[Math.floor(Math.random() * ERRORS.length)] } })
    } else {
      events.push({ type: 'chunk.completed', at, data: { document_idx: doc, blocks, tokens, output_tokens: Math.round(tokens * 1.15) } })
    }
    doc = pending.findIndex((x) => x > 0)
  }
  events.sort((a, b) => a.at - b.at)
  if (doc < 0) events.push({ type: 'job.completed', at: run.clock + delta })
  return events
}

export const useLibrary = create<LibraryState>()((set, get) => {
  const projects = initialProjects()
  const runs: Record<string, Run> = {}
  const now = Date.now()
  for (const p of projects) {
    const job = p.latest_job
    if (job?.status === 'running' || job?.status === 'paused') {
      const run = newRun(now)
      runs[p.slug] =
        job.status === 'paused'
          ? {
              ...run,
              status: 'paused',
              reason: job.reason === 'rate_limit' ? 'rate_limit' : 'user',
              resumeAfter: job.resume_after ? Date.parse(job.resume_after) : null,
            }
          : run
    }
  }

  const update = (slug: string, fn: (p: ProjectOut) => ProjectOut) => set((s) => ({ projects: s.projects.map((p) => (p.slug === slug ? fn(p) : p)) }))

  const dispatch = (slug: string, events: JobEvent[]) =>
    set((s) => {
      let p = s.projects.find((x) => x.slug === slug)
      let run = s.runs[slug] ?? newRun()
      if (!p) return s
      for (const ev of events) [p, run] = reduce(p, run, ev)
      const done = p
      return { projects: s.projects.map((x) => (x.slug === slug ? done : x)), runs: { ...s.runs, [slug]: run } }
    })

  return {
    projects,
    runs,
    exports: {
      'fables-retold': [
        {
          name: 'Fables Retold (pt-BR).epub',
          size: 9_812,
          modified_at: new Date(now - 86_400_000).toISOString(),
          url: '/sample/fables-pt-BR.epub',
          format: 'epub',
          total: 64,
          translated: 60,
          untranslated: 0,
          failed: 0,
          edited: 4,
          pages: 17,
          cover: 'found',
          warnings: [],
        },
      ],
      'the-metamorphosis': [
        {
          name: 'The Metamorphosis (pt-BR).epub',
          size: 241_220,
          modified_at: new Date(now - 13 * 86_400_000).toISOString(),
          url: '#',
          format: 'epub',
          total: 372,
          translated: 368,
          untranslated: 0,
          failed: 0,
          edited: 4,
          pages: 74,
          cover: 'none',
          warnings: [],
        },
      ],
    },
    speed: 10,
    failRate: 0.015,

    start: (slug) => {
      const s = get()
      const p = s.projects.find((x) => x.slug === slug)
      if (!p) return
      const prev = s.runs[slug]
      const run = { ...newRun(prev?.clock ?? Date.now()), feed: prev?.feed ?? [] }
      set({ runs: { ...s.runs, [slug]: run } })
      dispatch(slug, [{ type: 'job.started', at: run.clock }])
    },
    pause: (slug) => {
      const run = get().runs[slug]
      if (run?.status === 'running') dispatch(slug, [{ type: 'job.paused', at: run.clock, data: { reason: 'user', resume_after: null } }])
    },
    resume: (slug) => {
      const run = get().runs[slug]
      if (run?.status === 'paused') dispatch(slug, [{ type: 'job.resumed', at: run.clock }])
    },
    cancel: (slug) => {
      const run = get().runs[slug]
      if (run && (run.status === 'running' || run.status === 'paused')) dispatch(slug, [{ type: 'job.cancelled', at: run.clock }])
    },
    rateLimit: (slug, seconds = 45) => {
      const run = get().runs[slug]
      if (run?.status === 'running')
        dispatch(slug, [{ type: 'job.paused', at: run.clock, data: { reason: 'rate_limit', resume_after: Date.now() + seconds * 1000 } }])
    },
    retryFailed: (slug) => {
      update(slug, (p) =>
        withDocs(
          p,
          p.documents.map((d) => ({ ...d, progress: { ...d.progress, pending: d.progress.pending + d.progress.failed, failed: 0 } })),
        ),
      )
      const run = get().runs[slug]
      if (!run || run.status === 'completed' || run.status === 'cancelled') get().start(slug)
    },
    setEngine: (slug, engine) => update(slug, (p) => ({ ...p, engine: { ...p.engine, ...engine } })),
    setLanguages: (slug, from, to) => update(slug, (p) => ({ ...p, source_language: from, target_language: to })),
    importBook: (fileName, target) => {
      const p = importedProject(fileName, target)
      set((s) => ({ projects: [p, ...s.projects] }))
      return p.slug
    },
    remove: (slug) =>
      set((s) => {
        const runs = { ...s.runs }
        delete runs[slug]
        return { projects: s.projects.filter((p) => p.slug !== slug), runs }
      }),
    setCover: (slug, url) => update(slug, (p) => ({ ...p, cover_url: url })),
    addExport: (slug, file) => set((s) => ({ exports: { ...s.exports, [slug]: [file, ...(s.exports[slug] ?? [])] } })),
    setDocumentCounts: (slug, counts) =>
      update(slug, (p) =>
        withDocs(
          p,
          p.documents.map((d, i) => (counts[i] ? { ...d, progress: counts[i] } : d)),
        ),
      ),
    setSim: (patch) => set(patch),

    tick: (realMs) => {
      const s = get()
      const wall = Date.now()
      for (const [slug, run] of Object.entries(s.runs)) {
        if (run.status === 'paused' && run.reason === 'rate_limit' && run.resumeAfter !== null && wall >= run.resumeAfter) {
          dispatch(slug, [{ type: 'job.resumed', at: run.clock }])
          continue
        }
        if (run.status !== 'running') continue
        const p = s.projects.find((x) => x.slug === slug)
        if (!p) continue
        const events = simulate(p, run, realMs, s.speed, s.failRate)
        if (events.length) dispatch(slug, events)
        set((st) => ({ runs: { ...st.runs, [slug]: { ...st.runs[slug], clock: st.runs[slug].clock + realMs * st.speed } } }))
      }
    },
  }
})

let timer: number | undefined
export function startSimulator(): void {
  if (timer !== undefined) return
  let last = performance.now()
  timer = window.setInterval(() => {
    const t = performance.now()
    useLibrary.getState().tick(Math.min(1000, t - last))
    last = t
  }, 250)
}

export function useProject(slug: string | undefined): ProjectOut | undefined {
  return useLibrary((s) => s.projects.find((p) => p.slug === slug))
}

/** What an export of the project would report (mirrors `ExportOut`). */
export function buildExport(p: ProjectOut, format: OutputFormat, device: Device, pageNumbers: boolean, charsPerPage: number): ExportOut {
  const c = p.progress
  const untranslated = c.pending + c.in_progress
  const ext = format === 'bilingual-epub' ? 'epub' : format
  const lang = p.target_language
  const suffix = format === 'bilingual-epub' ? ` (${p.source_language ?? 'auto'}–${lang})` : ` (${lang})`
  const chars = p.documents.reduce((n, d) => n + d.tokens * 4.1, 0) * (format === 'bilingual-epub' ? 2 : 1)
  const isEpub = format === 'epub' || format === 'bilingual-epub'
  const warnings: string[] = []
  if (untranslated > 0) warnings.push(`${untranslated.toLocaleString('en')} blocks are not translated yet and keep the original text.`)
  if (c.failed > 0) warnings.push(`${c.failed} blocks failed and keep the original text. Retry them on the Translate screen.`)
  if (isEpub && device !== 'generic' && !p.cover_url) warnings.push('The book has no cover. Kindle and Kobo will show a plain title page in the library.')
  return {
    name: `${p.title}${suffix}${device !== 'generic' && isEpub ? ` – ${device === 'kindle' ? 'Kindle' : 'Kobo'}` : ''}.${ext}`,
    size: Math.round(chars * (ext === 'docx' ? 0.42 : ext === 'epub' ? 0.38 : 1) + 18_000),
    modified_at: nowIso(),
    url: p.slug === 'fables-retold' ? '/sample/fables-pt-BR.epub' : '#',
    format,
    total: c.total,
    translated: c.done,
    untranslated,
    failed: c.failed,
    edited: c.edited,
    pages: isEpub && pageNumbers ? Math.max(1, Math.round(chars / charsPerPage)) : null,
    cover: !isEpub ? null : p.cover_url ? (p.cover_url.startsWith('blob:') ? 'custom' : 'found') : 'none',
    warnings,
  }
}
