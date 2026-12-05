import { describe, expect, it } from 'vitest'
import { formatMinutes, readerPosition } from './readerLocation'

describe('readerPosition', () => {
  it('prefers the page list', () => {
    const p = readerPosition({ fraction: 0.5, location: { current: 3, total: 40 }, pageItem: { label: ' 12 ' }, tocItem: { label: 'IV. Wolf' } }, 86)
    expect(p).toMatchObject({ page: '12', pageTotal: 86, pageSource: 'page-list', percent: 50, chapter: 'IV. Wolf' })
  })

  it('falls back to locations when the book has no page list', () => {
    const p = readerPosition({ fraction: 0.1234, location: { current: 0, total: 40 } }, 0)
    expect(p).toMatchObject({ page: '1', pageTotal: 40, pageSource: 'location', percent: 12.3 })
  })

  it('has no page when neither is known', () => {
    const p = readerPosition({}, 0)
    expect(p).toMatchObject({ page: null, pageTotal: null, pageSource: null, percent: 0, chapter: null })
  })

  it('rounds reading time and clamps the fraction', () => {
    const p = readerPosition({ fraction: 1.4, time: { section: 2.6, total: 61.2 } }, 0)
    expect(p.percent).toBe(100)
    expect(p.minutesLeftInChapter).toBe(3)
    expect(p.minutesLeftInBook).toBe(61)
  })
})

describe('formatMinutes', () => {
  it.each([
    [null, 'chapter', null],
    [0, 'chapter', 'Last page of the chapter'],
    [0, 'book', 'Almost done'],
    [7, 'chapter', '7 min left in chapter'],
    [61, 'book', '1 h 1 min left in book'],
    [120, 'book', '2 h left in book'],
  ] as const)('%s min (%s)', (min, where, text) => {
    expect(formatMinutes(min, where)).toBe(text)
  })
})
