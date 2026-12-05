import { describe, expect, it } from 'vitest'
import { checkBlock } from '@/lib/checks'
import { blockId, countsByDocument, CHAPTER_TITLES, FABLES_CHECKS, fablesBlocks, referenceTranslation } from './review'

describe('the Fables review data', () => {
  const blocks = fablesBlocks(Date.parse('2026-12-04T12:00:00Z'))
  const byId = (doc: number, seq: number) => blocks.find((b) => b.id === blockId(doc, seq))!

  it('has a clean reference translation for every block', () => {
    for (const b of blocks) {
      const reference = referenceTranslation(b.id)!
      expect(checkBlock({ source: b.source, translation: reference, spans: b.spans }, FABLES_CHECKS)).toEqual([])
    }
  })

  it('spoils one block for each check', () => {
    expect(byId(0, 2).findings.map((f) => f.check)).toEqual(['glossary'])
    expect(byId(1, 3).findings.map((f) => f.check)).toContain('length_ratio')
    expect(byId(2, 3).findings.map((f) => f.check)).toContain('untranslated')
    expect(byId(4, 4).findings.map((f) => f.check)).toEqual(['placeholders'])
    expect(byId(6, 2).findings.map((f) => f.check)).toEqual(['artifacts'])
  })

  it('has a failed block, corrections and edits', () => {
    expect(byId(5, 3)).toMatchObject({ status: 'failed', translation: null, findings: [] })
    expect(blocks.filter((b) => b.revision).map((b) => b.id)).toEqual([blockId(3, 3), blockId(7, 4)])
    expect(blocks.filter((b) => b.status === 'edited')).toHaveLength(2)
  })

  it('counts blocks per chapter for the library', () => {
    const counts = countsByDocument(blocks, CHAPTER_TITLES.length)
    expect(counts).toHaveLength(8)
    expect(counts.reduce((n, c) => n + c.total, 0)).toBe(blocks.length)
    expect(counts[5]).toMatchObject({ failed: 1 })
    expect(counts[4]).toMatchObject({ edited: 2 })
  })
})
