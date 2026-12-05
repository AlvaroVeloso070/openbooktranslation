/** The prototype's library: public-domain books in different states. */
import type { BookFormat, DocumentOut, Effort, EngineId, JobOut, ProjectOut, StatusCounts } from '@/api/types'
import { CHAPTER_TITLES, countsByDocument, fablesBlocks } from './review'

interface Seed {
  slug: string
  title: string
  authors: string[]
  format: BookFormat
  from: string
  to: string
  chapters: string[]
  /** Share translated, 0–1. */
  done: number
  failed?: number
  job: JobOut['status'] | null
  pauseReason?: 'user' | 'rate_limit'
  engine: EngineId
  model: string
  cover?: string
  /** Days ago it was added / last touched. */
  added: number
  touched: number
  /** Real sample files for the reader (original, translation). */
  sample?: { original: string; translation: string }
  /** Real block counts per chapter (books with review data). */
  counts?: StatusCounts[]
}

const numbered = (n: number, word = 'Chapter', start = 1) => Array.from({ length: n }, (_, i) => `${word} ${i + start}`)

const roman = (n: number): string => {
  const map: [number, string][] = [
    [1000, 'M'],
    [900, 'CM'],
    [500, 'D'],
    [400, 'CD'],
    [100, 'C'],
    [90, 'XC'],
    [50, 'L'],
    [40, 'XL'],
    [10, 'X'],
    [9, 'IX'],
    [5, 'V'],
    [4, 'IV'],
    [1, 'I'],
  ]
  let out = ''
  for (const [v, s] of map)
    while (n >= v) {
      out += s
      n -= v
    }
  return out
}

const SEEDS: Seed[] = [
  {
    slug: 'pride-and-prejudice',
    title: 'Pride and Prejudice',
    authors: ['Jane Austen'],
    format: 'epub',
    from: 'en',
    to: 'pt-BR',
    chapters: Array.from({ length: 61 }, (_, i) => `Chapter ${roman(i + 1)}`),
    done: 0.62,
    job: 'running',
    engine: 'claude-subscription',
    model: 'claude-opus-5-5',
    added: 3,
    touched: 0,
  },
  {
    slug: 'fables-retold',
    title: 'Fables Retold',
    authors: ['Aesop'],
    format: 'epub',
    from: 'en',
    to: 'pt-BR',
    chapters: CHAPTER_TITLES,
    counts: countsByDocument(fablesBlocks(), CHAPTER_TITLES.length),
    done: 1,
    job: 'completed',
    engine: 'claude-subscription',
    model: 'claude-sonnet-5-5',
    cover: '/sample/cover.svg',
    added: 9,
    touched: 1,
    sample: { original: '/sample/fables-en.epub', translation: '/sample/fables-pt-BR.epub' },
  },
  {
    slug: 'moby-dick',
    title: 'Moby-Dick; or, The Whale',
    authors: ['Herman Melville'],
    format: 'epub',
    from: 'en',
    to: 'es',
    chapters: [
      'Loomings',
      'The Carpet-Bag',
      'The Spouter-Inn',
      'The Counterpane',
      'Breakfast',
      'The Street',
      'The Chapel',
      'The Pulpit',
      'The Sermon',
      'A Bosom Friend',
      'Nightgown',
      'Biographical',
      ...numbered(123, 'Chapter', 13),
    ],
    done: 0.34,
    job: 'paused',
    pauseReason: 'rate_limit',
    engine: 'anthropic-api',
    model: 'claude-sonnet-5-5',
    added: 6,
    touched: 0,
  },
  {
    slug: 'the-metamorphosis',
    title: 'The Metamorphosis',
    authors: ['Franz Kafka'],
    format: 'epub',
    from: 'de',
    to: 'pt-BR',
    chapters: ['I', 'II', 'III'],
    done: 1,
    job: 'completed',
    engine: 'claude-subscription',
    model: 'claude-opus-5-5',
    added: 21,
    touched: 14,
  },
  {
    slug: 'frankenstein',
    title: 'Frankenstein',
    authors: ['Mary Shelley'],
    format: 'docx',
    from: 'en',
    to: 'fr',
    chapters: [...numbered(4, 'Letter'), ...numbered(24)],
    done: 0.96,
    failed: 7,
    job: 'completed',
    engine: 'gemini-cli',
    model: 'pro',
    added: 12,
    touched: 2,
  },
  {
    slug: 'meditations',
    title: 'Meditations',
    authors: ['Marcus Aurelius'],
    format: 'txt',
    from: 'en',
    to: 'pt-BR',
    chapters: numbered(12, 'Book'),
    done: 0.12,
    job: 'paused',
    pauseReason: 'user',
    engine: 'ollama',
    model: 'qwen3:14b',
    added: 4,
    touched: 3,
  },
  {
    slug: 'dom-casmurro',
    title: 'Dom Casmurro',
    authors: ['Machado de Assis'],
    format: 'epub',
    from: 'pt-BR',
    to: 'en',
    chapters: Array.from({ length: 148 }, (_, i) => `Chapter ${roman(i + 1)}`),
    done: 0,
    job: null,
    engine: 'claude-subscription',
    model: 'claude-opus-5-5',
    added: 1,
    touched: 1,
  },
  {
    slug: 'the-art-of-war',
    title: 'The Art of War',
    authors: ['Sun Tzu'],
    format: 'md',
    from: 'en',
    to: 'it',
    chapters: [
      'Laying Plans',
      'Waging War',
      'Attack by Stratagem',
      'Tactical Dispositions',
      'Energy',
      'Weak Points and Strong',
      'Maneuvering',
      'Variation in Tactics',
      'The Army on the March',
      'Terrain',
      'The Nine Situations',
      'The Attack by Fire',
      'The Use of Spies',
    ],
    done: 1,
    job: 'completed',
    engine: 'codex-cli',
    model: 'default',
    added: 30,
    touched: 27,
  },
  {
    slug: 'les-miserables-fantine',
    title: 'Les Misérables I: Fantine',
    authors: ['Victor Hugo'],
    format: 'pdf',
    from: 'fr',
    to: 'pt-BR',
    chapters: [
      'Un juste',
      'La chute',
      'En l’année 1817',
      'Confier, c’est quelquefois livrer',
      'La descente',
      'Javert',
      'L’affaire Champmathieu',
      'Contre-coup',
    ],
    done: 0,
    job: null,
    engine: 'claude-subscription',
    model: 'claude-opus-5-5',
    added: 0,
    touched: 0,
  },
]

/** Deterministic pseudo-random numbers, so the library looks the same on every load. */
export function seeded(seed: string): () => number {
  let h = 2166136261
  for (const c of seed) h = Math.imul(h ^ c.charCodeAt(0), 16777619)
  return () => {
    h = Math.imul(h ^ (h >>> 15), 2246822507)
    h = Math.imul(h ^ (h >>> 13), 3266489909)
    h ^= h >>> 16
    return (h >>> 0) / 4294967296
  }
}

export function sumCounts(items: StatusCounts[]): StatusCounts {
  return items.reduce(
    (a, c) => ({
      pending: a.pending + c.pending,
      in_progress: a.in_progress + c.in_progress,
      done: a.done + c.done,
      failed: a.failed + c.failed,
      edited: a.edited + c.edited,
      total: a.total + c.total,
    }),
    { pending: 0, in_progress: 0, done: 0, failed: 0, edited: 0, total: 0 },
  )
}

const DAY = 86_400_000

function build(seed: Seed, now: number): ProjectOut {
  const rand = seeded(seed.slug)
  const short = seed.chapters.length <= 13
  const docs: DocumentOut[] = seed.chapters.map((title, idx) => {
    const blocks = seed.counts?.[idx].total ?? (short ? 40 + Math.floor(rand() * 140) : 18 + Math.floor(rand() * 60))
    const tokens = Math.round(blocks * (70 + rand() * 70))
    return {
      idx,
      href: `text/part${String(idx + 1).padStart(4, '0')}.xhtml`,
      title,
      blocks,
      tokens,
      progress: { pending: blocks, in_progress: 0, done: 0, failed: 0, edited: 0, total: blocks },
    }
  })
  // Translate in reading order up to the seed's share; spread failures over the translated part.
  const total = docs.reduce((n, d) => n + d.blocks, 0)
  let left = Math.round(total * seed.done)
  for (const d of docs) {
    const take = Math.min(d.blocks, left)
    left -= take
    d.progress = { ...d.progress, done: take, pending: d.blocks - take }
  }
  if (seed.counts) docs.forEach((d, i) => (d.progress = { ...seed.counts![i] }))
  let failed = seed.failed ?? 0
  for (let i = docs.length - 1; failed > 0 && i >= 0; i--) {
    const d = docs[i]
    const n = Math.min(failed, d.progress.done, 3)
    d.progress = { ...d.progress, done: d.progress.done - n, failed: d.progress.failed + n }
    failed -= n
  }
  if (seed.done >= 1 && !seed.failed && !seed.counts) {
    // A few hand edits on finished books, as people do in the review screen.
    const d = docs[Math.floor(docs.length / 2)]
    d.progress = { ...d.progress, done: d.progress.done - 4, edited: 4 }
  }
  const progress = sumCounts(docs.map((d) => d.progress))
  const touched = new Date(now - seed.touched * DAY - rand() * 3_600_000 * 6).toISOString()
  const job: JobOut | null = seed.job
    ? {
        id: 1 + Math.floor(rand() * 6),
        status: seed.job,
        reason: seed.pauseReason ?? null,
        resume_after: seed.pauseReason === 'rate_limit' ? new Date(now + 95_000).toISOString() : null,
        started_at: touched,
        finished_at: seed.job === 'completed' ? touched : null,
        engine: seed.engine,
        model: seed.model,
      }
    : null
  const tokens = docs.reduce((n, d) => n + (d.tokens * (d.progress.done + d.progress.failed)) / d.blocks, 0)
  const effort: Effort = 'medium'
  return {
    slug: seed.slug,
    title: seed.title,
    authors: seed.authors,
    source_format: seed.format,
    original_filename: `${seed.slug}.${seed.format}`,
    source_language: seed.from,
    target_language: seed.to,
    book_language: seed.from,
    created_at: new Date(now - seed.added * DAY - 7_200_000).toISOString(),
    updated_at: touched,
    progress,
    latest_job: job,
    cover_url: seed.cover ?? null,
    chapters: docs.length,
    engine: { id: seed.engine, model: seed.model, effort, concurrency: 4 },
    output_formats: [],
    documents: docs,
    usage: {
      calls: Math.round(tokens / 900),
      input_tokens: Math.round(tokens * 2.3),
      output_tokens: Math.round(tokens * 1.15),
      cache_read_tokens: Math.round(tokens * 1.6),
      cache_write_tokens: Math.round(tokens * 0.2),
      cost_usd: seed.engine === 'anthropic-api' ? Math.round(tokens * 0.000012 * 100) / 100 : null,
    },
  }
}

export function initialProjects(now = Date.now()): ProjectOut[] {
  return SEEDS.map((s) => build(s, now))
}

export function sampleFor(slug: string): Seed['sample'] | undefined {
  return SEEDS.find((s) => s.slug === slug)?.sample
}

/** A new book from an imported file: chapters and sizes made up from the file name. */
export function importedProject(fileName: string, target: string, now = Date.now()): ProjectOut {
  const base = fileName.replace(/\.[^.]+$/, '')
  const ext = (fileName.split('.').pop() ?? 'epub').toLowerCase()
  const format: BookFormat = (['epub', 'pdf', 'docx', 'md', 'txt'] as const).find((f) => f === ext) ?? 'epub'
  const title = base
    .replace(/[-_]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\b\w/g, (c) => c.toUpperCase())
  const slug = `${
    base
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '') || 'book'
  }-${Math.floor(now % 10000)}`
  return build(
    {
      slug,
      title: title || 'Untitled book',
      authors: ['Unknown author'],
      format,
      from: 'en',
      to: target,
      chapters: numbered(18),
      done: 0,
      job: null,
      engine: 'claude-subscription',
      model: 'claude-opus-5-5',
      added: 0,
      touched: 0,
    },
    now,
  )
}
