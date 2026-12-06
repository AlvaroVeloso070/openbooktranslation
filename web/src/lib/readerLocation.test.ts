import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import { chapterAt, chapterForPlace, formatMinutes, itemAtFraction, readerPosition, samePath, startFractions } from './readerLocation'

describe('readerPosition', () => {
  it('prefers the page list', () => {
    const p = readerPosition({ fraction: 0.5, location: { current: 3, total: 40 }, pageItem: { label: ' 12 ' }, tocItem: { label: 'IV. Wolf' } }, 86)
    expect(p).toMatchObject({ page: '12', pageTotal: 86, pageSource: 'page-list', percent: 50, chapter: 'IV. Wolf' })
  })

  it('falls back to locations when the book has no page list', () => {
    const p = readerPosition({ fraction: 0.1234, location: { current: 0, total: 40 } }, 0)
    expect(p).toMatchObject({ page: '1', pageTotal: 40, pageSource: 'location', percent: 12.3 })
  })

  it('uses locations when the page list has no entry for this page', () => {
    const p = readerPosition({ fraction: 0.02, location: { current: 0, total: 40 }, pageItem: null }, 86)
    expect(p).toMatchObject({ page: '1', pageTotal: 40, pageSource: 'location' })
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

describe('samePath', () => {
  it.each([
    ['OEBPS/fable1.xhtml', 'OEBPS/fable1.xhtml', true],
    ['OEBPS/fable1.xhtml', 'fable1.xhtml', true],
    ['./OEBPS/Fable%20One.xhtml', 'OEBPS/Fable One.xhtml', true],
    ['OEBPS/fable1.xhtml#top', 'OEBPS/fable1.xhtml', true],
    ['OEBPS/fable1.xhtml', 'OEBPS/fable10.xhtml', false],
    ['OEBPS/afable1.xhtml', 'fable1.xhtml', false],
    [null, 'fable1.xhtml', false],
  ])('%s ~ %s: %s', (a, b, same) => {
    expect(samePath(a, b)).toBe(same)
  })
})

describe('fractions', () => {
  it('turns sizes into start fractions', () => {
    expect(startFractions([1, 1, 2])).toEqual([0, 0.25, 0.5])
    expect(startFractions([0, 0])).toEqual([0, 0])
  })

  it('finds the item and how far into it', () => {
    const starts = startFractions([1, 1, 2])
    expect(itemAtFraction(starts, 0)).toEqual({ index: 0, within: 0 })
    expect(itemAtFraction(starts, 0.375)).toEqual({ index: 1, within: 0.5 })
    expect(itemAtFraction(starts, 1)).toEqual({ index: 2, within: 1 })
    expect(itemAtFraction([], 0.5)).toEqual({ index: 0, within: 0 })
  })

  it('skips empty items', () => {
    // The second item is empty: it starts where the third does.
    expect(itemAtFraction(startFractions([1, 0, 1]), 0.6).index).toBe(2)
  })
})

describe('chapterForPlace', () => {
  const chapters = [{ href: 'OEBPS/title.xhtml' }, { href: 'OEBPS/fable1.xhtml' }, { href: 'OEBPS/fable2.xhtml' }]
  const starts = [0, 0.1, 0.55]

  it('opens the chapter with the same file, as far into it', () => {
    expect(chapterForPlace(chapters, starts, { href: 'OEBPS/fable1.xhtml', within: 0.4, fraction: 0.9 })).toEqual({ chapter: 1, within: 0.4 })
  })

  it('keeps the chapter at its last page (the end of a two-page spread)', () => {
    // The paginator reports 1 on a chapter's last page: still that chapter, not the next one.
    expect(chapterForPlace(chapters, starts, { href: 'OEBPS/fable1.xhtml', within: 1, fraction: 0.55 })).toEqual({ chapter: 1, within: 1 })
  })

  it('falls back to the fraction of the book', () => {
    expect(chapterForPlace(chapters, starts, { href: 'OEBPS/cover.xhtml', within: 0.2, fraction: 0.775 })).toEqual({ chapter: 2, within: 0.5 })
    expect(chapterForPlace(chapters, starts, { href: null, within: 0, fraction: 0 })).toEqual({ chapter: 0, within: 0 })
  })
})

describe('chapterAt', () => {
  it('names the chapter that starts at or before the fraction', () => {
    const toc = [
      { label: 'One', fraction: 0 },
      { label: 'Two', fraction: 0.5 },
    ]
    expect(chapterAt(toc, 0.49)).toBe('One')
    expect(chapterAt(toc, 0.5)).toBe('Two')
    expect(chapterAt([], 0.5)).toBe('')
  })
})

describe('formatMinutes in other languages', () => {
  afterEach(() => useLocale.setState({ locale: 'en' }))

  it('speaks Portuguese and Spanish', () => {
    useLocale.setState({ locale: 'pt' })
    expect(formatMinutes(0, 'chapter')).toBe('Última página do capítulo')
    expect(formatMinutes(61, 'book')).toBe('Faltam 1 h 1 min no livro')
    useLocale.setState({ locale: 'es' })
    expect(formatMinutes(7, 'chapter')).toBe('Quedan 7 min del capítulo')
    expect(formatMinutes(0, 'book')).toBe('Casi terminado')
  })
})
