import { describe, expect, it } from 'vitest'
import { block, counts, finding } from '@/lib/testing/fixtures'
import {
  chapterIssues,
  chapterMayMatch,
  filterQueries,
  indexFindings,
  matchesFilter,
  matchesQuery,
  mergeBySeq,
  needsAttention,
  nextIssue,
  reindex,
  step,
  worstSeverity,
  type ReviewFilter,
} from './reviewFilter'

const revision = { old_text: '', new_text: '', job_id: 1, engine: null, model: null, created_at: '', category: null, severity: null, reason: null }
const blocks = [
  block(0),
  block(1, { findings: [finding('0000-00001')] }),
  block(2, { status: 'failed', translation: null }),
  block(3, { status: 'edited' }),
  block(4, { revision }),
  block(5, { findings: [finding('0000-00005', { dismissed: true })] }),
]
const ids = (filter: ReviewFilter) => blocks.filter((b) => matchesFilter(b, filter)).map((b) => b.seq)

describe('the review filter', () => {
  it('matches each filter', () => {
    expect(ids('all')).toEqual([0, 1, 2, 3, 4, 5])
    expect(ids('attention')).toEqual([1, 2])
    expect(ids('corrected')).toEqual([4])
    expect(ids('edited')).toEqual([3])
    expect(ids('failed')).toEqual([2])
  })

  it('does not count a finding marked as fine', () => {
    expect(needsAttention(blocks[5])).toBe(false)
    expect(needsAttention(block(6, { findings: [finding('x', { dismissed: true }), finding('x', { check: 'length_ratio' })] }))).toBe(true)
  })

  it('asks the server for the same blocks', () => {
    expect(filterQueries('all')).toEqual([{}])
    expect(filterQueries('attention')).toEqual([{ check: 'any' }, { status: 'failed' }])
    expect(filterQueries('corrected')).toEqual([{ revised: true }])
    expect(filterQueries('edited')).toEqual([{ status: 'edited' }])
    expect(filterQueries('failed')).toEqual([{ status: 'failed' }])
  })

  it('merges listings once each, in reading order', () => {
    const merged = mergeBySeq([blocks[3], blocks[1]], [blocks[2], blocks[1]])
    expect(merged.map((b) => b.seq)).toEqual([1, 2, 3])
  })

  it('searches both texts, ignoring case, accents and markers', () => {
    expect(matchesQuery(blocks[0], 'FOX')).toBe(true)
    expect(matchesQuery(blocks[0], 'the fox ran')).toBe(true)
    expect(matchesQuery(block(9, { translation: 'Não comia.' }), 'nao')).toBe(true)
    expect(matchesQuery(blocks[2], 'raposa')).toBe(false)
    expect(matchesQuery(blocks[2], '  ')).toBe(true)
  })

  it('picks the most serious finding', () => {
    expect(worstSeverity([])).toBeNull()
    expect(worstSeverity([{ severity: 'info' }, { severity: 'error' }, { severity: 'warning' }])).toBe('error')
  })
})

describe('chapters with issues', () => {
  const doc = (idx: number, progress: Partial<ReturnType<typeof counts>> = {}, total = 10) => ({
    idx,
    blocks: total,
    progress: counts({ pending: 0, done: total, total, ...progress }),
  })

  it('indexes open findings per chapter, once per block', () => {
    const index = indexFindings([
      finding('0000-00001'),
      finding('0000-00001', { check: 'length_ratio' }),
      finding('0002-00007'),
      finding('0002-00008', { dismissed: true }),
    ])
    expect(index).toEqual({ 0: ['0000-00001'], 2: ['0002-00007'] })
    expect(chapterIssues(doc(0, { failed: 2 }), index)).toBe(3)
    expect(chapterIssues(doc(1), null)).toBe(0)
  })

  it('follows a block as it changes', () => {
    const index = indexFindings([finding('0000-00001')])
    const fixed = reindex(index, block(1, { findings: [finding('0000-00001', { dismissed: true })] }))
    expect(fixed).toEqual({ 0: [] })
    const flagged = reindex(fixed, block(1, { findings: [finding('0000-00001')] }))
    expect(flagged).toEqual({ 0: ['0000-00001'] })
    expect(reindex(flagged, block(1, { findings: [finding('0000-00001')] }))).toBe(flagged)
  })

  it('skips chapters the counts rule out', () => {
    const index = { 0: ['0000-00001'] }
    expect(chapterMayMatch(doc(0, {}, 0), 'all', null)).toBe(false)
    expect(chapterMayMatch(doc(0), 'all', null)).toBe(true)
    expect(chapterMayMatch(doc(0), 'attention', index)).toBe(true)
    expect(chapterMayMatch(doc(1), 'attention', index)).toBe(false)
    expect(chapterMayMatch(doc(1), 'attention', null)).toBe(true)
    expect(chapterMayMatch(doc(1, { failed: 1 }), 'failed', index)).toBe(true)
    expect(chapterMayMatch(doc(1), 'failed', index)).toBe(false)
    expect(chapterMayMatch(doc(1, { edited: 1 }), 'edited', index)).toBe(true)
    expect(chapterMayMatch(doc(1), 'edited', index)).toBe(false)
    expect(chapterMayMatch(doc(1, { done: 0, pending: 10 }), 'corrected', index)).toBe(false)
  })
})

describe('moving between blocks', () => {
  const list = ['a', 'b', 'c']
  it('steps and stops at the ends', () => {
    expect(step(list, 'a', 1)).toBe('b')
    expect(step(list, 'c', 1)).toBe('c')
    expect(step(list, 'a', -1)).toBe('a')
    expect(step(list, null, 1)).toBe('a')
    expect(step(list, null, -1)).toBe('c')
    expect(step(list, 'gone', 1)).toBe('a')
    expect(step([], null, 1)).toBeNull()
  })

  it('jumps to the next block that needs attention, wrapping around', () => {
    const id = (seq: number) => blocks[seq].id
    expect(nextIssue(blocks, id(0), 1)).toBe(id(1))
    expect(nextIssue(blocks, id(1), 1)).toBe(id(2))
    expect(nextIssue(blocks, id(2), 1)).toBe(id(1))
    expect(nextIssue(blocks, id(0), -1)).toBe(id(2))
    expect(nextIssue(blocks, null, 1)).toBe(id(1))
    expect(nextIssue(blocks, null, -1)).toBe(id(2))
    expect(nextIssue([blocks[0]], null, 1)).toBeNull()
    expect(nextIssue([], null, 1)).toBeNull()
  })
})
