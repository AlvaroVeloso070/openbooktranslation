import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import {
  blockDocument,
  formatBytes,
  formatCompact,
  formatCountdown,
  formatDate,
  formatLabel,
  formatNumber,
  formatRelative,
  formatUsd,
  hue,
  langCode,
  langName,
  BOOK_FORMAT_LABEL,
  OUTPUT_FORMAT_LABEL,
  PDF_PAGE_SIZE_LABEL,
  validOutputFormats,
} from './format'

afterEach(() => useLocale.setState({ locale: 'en' }))

describe('format', () => {
  it('names formats and knows which outputs a source allows', () => {
    expect(formatLabel('bilingual-epub')).toBe('Bilingual EPUB')
    expect(formatLabel('epub')).toBe('EPUB')
    expect(formatLabel('odt')).toBe('ODT')
    expect(formatLabel('pdf')).toBe('PDF')
    expect(validOutputFormats('epub')).toEqual(['epub', 'bilingual-epub', 'pdf'])
    expect(validOutputFormats('pdf')).toEqual(['epub', 'bilingual-epub', 'pdf'])
    expect(validOutputFormats('docx')).toEqual(['docx', 'epub', 'pdf'])
    expect(validOutputFormats('md')).toEqual(['md', 'pdf'])
    expect(validOutputFormats('txt')).toEqual(['txt', 'pdf'])
  })

  it('formats numbers, sizes and money', () => {
    expect(formatNumber(1234.6)).toBe('1,235')
    expect(formatCompact(1_250_000)).toBe('1.3M')
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(2048)).toBe('2.0 KB')
    expect(formatBytes(3 * 1024 * 1024)).toBe('3.0 MB')
    expect(formatBytes(1.5 * 1024 * 1024 * 1024)).toBe('1.5 GB')
    expect(formatUsd(null)).toBe('Included in your plan')
    expect(formatUsd(1.5)).toBe('$1.50')
    expect(formatCountdown(75)).toBe('1:15')
  })

  it('formats relative times', () => {
    const now = Date.parse('2026-12-04T12:00:00Z')
    expect(formatRelative('2026-12-04T11:59:40Z', now)).toBe('Just now')
    expect(formatRelative('2026-12-04T11:48:00Z', now)).toBe('12 min ago')
    expect(formatRelative('2026-12-04T09:00:00Z', now)).toBe('3 h ago')
    expect(formatRelative('2026-12-03T12:00:00Z', now)).toBe('Yesterday')
    expect(formatRelative('2026-11-30T12:00:00Z', now)).toBe('4 days ago')
    expect(formatRelative('2026-10-01T12:00:00Z', now)).toBe(formatDate('2026-10-01T12:00:00Z'))
    expect(formatRelative('not a date', now)).toBe('not a date')
  })

  it('names languages', () => {
    expect(langCode('pt-BR')).toBe('PT-BR')
    expect(langCode(null)).toBe('Auto')
    expect(langName('auto')).toBe('Detected language')
    expect(langName('de')).toBe('German')
  })

  it('reads block ids and hashes text to a hue', () => {
    expect(blockDocument('0003-00012')).toBe(3)
    expect(hue('Three Fables')).toBe(hue('Three Fables'))
    expect(hue('Three Fables')).toBeGreaterThanOrEqual(0)
    expect(hue('Three Fables')).toBeLessThan(360)
  })

  it('follows the interface language', () => {
    const now = Date.parse('2026-12-04T12:00:00Z')
    useLocale.setState({ locale: 'pt' })
    expect(formatNumber(1_234_567)).toBe('1.234.567')
    expect(formatBytes(2048)).toBe('2,0 KB')
    expect(formatUsd(null)).toBe('Incluído no seu plano')
    expect(formatDate('2026-10-01T12:00:00Z')).toBe('1 de out. de 2026')
    expect(formatRelative('2026-12-04T11:48:00Z', now)).toBe('há 12 min')
    expect(formatRelative('2026-12-03T12:00:00Z', now)).toBe('Ontem')
    expect(langName(null)).toBe('Idioma detectado')
    expect(langName('de')).toBe('alemão')
    expect(BOOK_FORMAT_LABEL.txt).toBe('Texto simples')
    expect(formatLabel('bilingual-epub')).toBe('EPUB bilíngue')

    useLocale.setState({ locale: 'es' })
    expect(formatRelative('2026-11-30T12:00:00Z', now)).toBe('hace 4 días')
    expect(formatUsd(null)).toBe('Incluido en tu plan')
    expect(OUTPUT_FORMAT_LABEL.docx).toBe('Documento de Word')
    expect(PDF_PAGE_SIZE_LABEL['us-letter']).toBe('Carta (EE. UU.)')
    expect(Object.keys(PDF_PAGE_SIZE_LABEL)).toEqual(['a5', 'a4', 'us-letter', '6x9in'])
  })
})
