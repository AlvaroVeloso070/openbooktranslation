import { describe, expect, it } from 'vitest'
import type { BlockOut } from '@/api/types'
import { filterCounts, matchesFilter, matchesQuery, needsAttention, nextIssue, step } from './reviewFilter'

const block = (id: string, patch: Partial<BlockOut> = {}): BlockOut => ({
  id,
  document_idx: 0,
  seq: 0,
  kind: 'paragraph',
  locator: '',
  source: 'The ⟦1⟧fox⟦/1⟧ ran.',
  spans: [],
  translation: 'A raposa correu.',
  status: 'done',
  error: null,
  attempts: 1,
  engine: null,
  model: null,
  updated_at: null,
  findings: [],
  revision: null,
  ...patch,
})
const finding = (check: 'glossary' | 'length_ratio') => ({
  id: 1,
  block_id: 'x',
  document_idx: 0,
  check,
  severity: 'warning' as const,
  message: '',
  created_at: '',
})

const blocks = [
  block('a'),
  block('b', { findings: [finding('glossary')] }),
  block('c', { status: 'failed', translation: null }),
  block('d', { status: 'edited' }),
  block('e', { revision: { old_text: '', new_text: '', job_id: 1, engine: null, model: null, created_at: '' } }),
]

describe('the review filter', () => {
  it('counts each filter', () => {
    expect(filterCounts(blocks, {})).toEqual({ all: 5, attention: 2, corrected: 1, edited: 1 })
  })

  it('stops showing a finding once it is marked as fine', () => {
    expect(needsAttention(blocks[1], { b: ['glossary'] })).toBe(false)
    expect(needsAttention(blocks[1], { b: ['length_ratio'] })).toBe(true)
    expect(filterCounts(blocks, { b: ['glossary'] }).attention).toBe(1)
  })

  it('matches each filter', () => {
    expect(blocks.filter((b) => matchesFilter(b, 'attention', {})).map((b) => b.id)).toEqual(['b', 'c'])
    expect(blocks.filter((b) => matchesFilter(b, 'edited', {})).map((b) => b.id)).toEqual(['d'])
    expect(blocks.filter((b) => matchesFilter(b, 'corrected', {})).map((b) => b.id)).toEqual(['e'])
  })

  it('searches both texts, ignoring case, accents and markers', () => {
    expect(matchesQuery(blocks[0], 'FOX')).toBe(true)
    expect(matchesQuery(blocks[0], 'the fox ran')).toBe(true)
    expect(matchesQuery(block('x', { translation: 'Não comia.' }), 'nao')).toBe(true)
    expect(matchesQuery(blocks[2], 'raposa')).toBe(false)
    expect(matchesQuery(blocks[2], '  ')).toBe(true)
  })
})

describe('moving between blocks', () => {
  const ids = ['a', 'b', 'c']
  it('steps and stops at the ends', () => {
    expect(step(ids, 'a', 1)).toBe('b')
    expect(step(ids, 'c', 1)).toBe('c')
    expect(step(ids, 'a', -1)).toBe('a')
    expect(step(ids, null, 1)).toBe('a')
    expect(step(ids, null, -1)).toBe('c')
    expect(step(ids, 'gone', 1)).toBe('a')
    expect(step([], null, 1)).toBeNull()
  })

  it('jumps to the next block that needs attention, wrapping around', () => {
    expect(nextIssue(blocks, 'a', 1, {})).toBe('b')
    expect(nextIssue(blocks, 'b', 1, {})).toBe('c')
    expect(nextIssue(blocks, 'c', 1, {})).toBe('b')
    expect(nextIssue(blocks, 'a', -1, {})).toBe('c')
    expect(nextIssue(blocks, null, 1, {})).toBe('b')
    expect(nextIssue([blocks[0]], null, 1, {})).toBeNull()
  })
})
