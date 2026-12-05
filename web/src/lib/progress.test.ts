import { describe, expect, it } from 'vitest'
import type { JobOut, StatusCounts } from '@/lib/api/types'
import { bookStatus, percent, percentLabel } from './progress'

const emptyCounts = (total = 0): StatusCounts => ({ pending: total, in_progress: 0, done: 0, failed: 0, edited: 0, total })

const job = (status: JobOut['status']): JobOut => ({
  id: 1,
  status,
  reason: null,
  resume_after: null,
  started_at: '',
  finished_at: null,
  scope: null,
  blocks: null,
  engine: null,
  model: null,
})

describe('percent', () => {
  it('counts edited blocks as translated', () => {
    expect(percent({ ...emptyCounts(10), done: 3, edited: 2 })).toBe(50)
  })
  it('is 0 for an empty book', () => {
    expect(percent(emptyCounts(0))).toBe(0)
  })
  it('label never rounds up to 100', () => {
    expect(percentLabel({ ...emptyCounts(1000), done: 999 })).toBe('99%')
    expect(percentLabel({ ...emptyCounts(4), done: 4 })).toBe('100%')
  })
})

describe('bookStatus', () => {
  const half = { ...emptyCounts(10), done: 5, pending: 5 }
  it('follows the running or paused job first', () => {
    expect(bookStatus(half, job('running'))).toBe('translating')
    expect(bookStatus(half, job('paused'))).toBe('paused')
  })
  it('flags failed blocks', () => {
    expect(bookStatus({ ...half, failed: 1 }, job('completed'))).toBe('attention')
  })
  it('knows new and finished books', () => {
    expect(bookStatus(emptyCounts(10), null)).toBe('new')
    expect(bookStatus({ ...emptyCounts(10), done: 10, pending: 0 }, job('completed'))).toBe('done')
  })
  it('treats a partly translated book without a job as paused', () => {
    expect(bookStatus(half, job('cancelled'))).toBe('paused')
  })
})
