import { describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import { counts, job, summary } from '@/lib/testing/fixtures'
import { activeBooks, chaptersLabel, livePercent, matchesQuery, statusOf, visibleBooks } from './libraryView'

const fresh = summary({ slug: 'fresh', title: 'Zebra Tales', authors: ['Ann Lee'], updated_at: '2026-12-04T08:00:00Z' })
const running = summary({
  slug: 'running',
  title: 'moby dick',
  authors: ['Herman Melville'],
  progress: counts({ done: 3, pending: 7 }),
  latest_job: job({ status: 'running' }),
  updated_at: '2026-12-04T11:00:00Z',
})
const done = summary({
  slug: 'done',
  title: 'Anna Karenina',
  authors: ['Leo Tolstoy'],
  original_filename: 'karenina.epub',
  progress: counts({ done: 8, edited: 2, pending: 0 }),
  latest_job: job({ status: 'completed' }),
  updated_at: '2026-12-04T10:00:00Z',
})
const failed = summary({
  slug: 'failed',
  title: 'Dracula',
  authors: ['Bram Stoker'],
  progress: counts({ done: 5, failed: 1, pending: 4 }),
  latest_job: job({ status: 'paused' }),
  updated_at: '2026-12-04T09:00:00Z',
})
const books = [fresh, running, done, failed]
const slugs = (list: { slug: string }[]) => list.map((b) => b.slug)

describe('library view', () => {
  it('derives each book status', () => {
    expect(books.map(statusOf)).toEqual(['new', 'translating', 'done', 'paused'])
  })

  it('searches titles, authors and file names, word by word, ignoring case', () => {
    expect(matchesQuery(running, 'MOBY')).toBe(true)
    expect(matchesQuery(running, 'melville moby')).toBe(true)
    expect(matchesQuery(running, 'melville tolstoy')).toBe(false)
    expect(matchesQuery(done, 'karenina.epub')).toBe(true)
    expect(matchesQuery(done, '  ')).toBe(true)
  })

  it('searches and sorts by the title in the target language, and finds the original too', () => {
    const translated = summary({ slug: 'zz', title: 'Zebra', authors: ['Лев Толстой'], translated_title: 'Asas', translated_authors: ['Lev Tolstói'] })
    expect(matchesQuery(translated, 'asas tolstói')).toBe(true)
    expect(matchesQuery(translated, 'zebra толстой')).toBe(true)
    expect(slugs(visibleBooks([fresh, translated], { query: '', filter: 'all', sort: 'title' }))).toEqual(['zz', 'fresh'])
  })

  it('filters by status', () => {
    const view = (filter: 'all' | 'progress' | 'done' | 'new') => slugs(visibleBooks(books, { query: '', filter, sort: 'title' }))
    expect(view('all')).toEqual(['done', 'failed', 'running', 'fresh'])
    expect(view('progress')).toEqual(['failed', 'running'])
    expect(view('done')).toEqual(['done'])
    expect(view('new')).toEqual(['fresh'])
  })

  it('sorts by recent change, title or progress', () => {
    expect(slugs(visibleBooks(books, { query: '', filter: 'all', sort: 'recent' }))).toEqual(['running', 'done', 'failed', 'fresh'])
    expect(slugs(visibleBooks(books, { query: '', filter: 'all', sort: 'progress' }))).toEqual(['done', 'failed', 'running', 'fresh'])
  })

  it('does not change the list it is given', () => {
    const input = [...books]
    visibleBooks(input, { query: '', filter: 'all', sort: 'title' })
    expect(input).toEqual(books)
  })

  it('lists running and paused books as active', () => {
    expect(slugs(activeBooks(books))).toEqual(['running', 'failed'])
  })

  it('shows a running job’s live counts when they are further along than the stored ones', () => {
    expect(livePercent(running, undefined)).toBe(30)
    expect(livePercent(running, { done: 6, failed: 0, total: 10 })).toBe(60)
    // An older answer, or counts of another size (a job over part of the book), change nothing.
    expect(livePercent(running, { done: 2, failed: 0, total: 10 })).toBe(30)
    expect(livePercent(running, { done: 6, failed: 0, total: 12 })).toBe(30)
  })

  it('labels chapters, and says nothing for a book without any', () => {
    expect(chaptersLabel({ ...fresh, chapters: 0 })).toBeNull()
    expect(chaptersLabel({ ...fresh, chapters: 1 })).toBe('1 chapter')
    expect(chaptersLabel({ ...fresh, chapters: 12 })).toBe('12 chapters')
    useLocale.setState({ locale: 'pt' })
    try {
      expect(chaptersLabel({ ...fresh, chapters: 1 })).toBe('1 capítulo')
      expect(chaptersLabel({ ...fresh, chapters: 12 })).toBe('12 capítulos')
    } finally {
      useLocale.setState({ locale: 'en' })
    }
  })
})
