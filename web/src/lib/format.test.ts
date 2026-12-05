import { describe, expect, it } from 'vitest'
import {
  blockDocument,
  blockNumber,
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
  languagePair,
  statusText,
  statusTone,
  validOutputFormats,
} from './format'

describe('format', () => {
  it('names statuses and their tone', () => {
    expect(statusText('done')).toBe('Translated')
    expect(statusTone('failed')).toBe('danger')
    expect(statusText('mystery')).toBe('mystery')
    expect(statusTone('mystery')).toBe('neutral')
  })

  it('names formats and knows which outputs a source allows', () => {
    expect(formatLabel('bilingual-epub')).toBe('Bilingual EPUB')
    expect(formatLabel('epub')).toBe('EPUB')
    expect(formatLabel('odt')).toBe('ODT')
    expect(validOutputFormats('pdf')).toEqual(['epub', 'bilingual-epub'])
    expect(validOutputFormats('docx')).toEqual(['docx', 'epub'])
    expect(validOutputFormats('md')).toEqual(['md'])
    expect(validOutputFormats('txt')).toEqual(['txt'])
  })

  it('formats numbers, sizes and money', () => {
    expect(formatNumber(1234.6)).toBe('1,235')
    expect(formatCompact(1_250_000)).toBe('1.3M')
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(2048)).toBe('2.0 KB')
    expect(formatBytes(3 * 1024 * 1024)).toBe('3.0 MB')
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
    expect(languagePair(null, 'pt-BR')).toBe('Detected language → Brazilian Portuguese')
  })

  it('reads block ids and hashes text to a hue', () => {
    expect(blockDocument('0003-00012')).toBe(3)
    expect(blockNumber('0003-00012')).toBe(12)
    expect(hue('Three Fables')).toBe(hue('Three Fables'))
    expect(hue('Three Fables')).toBeGreaterThanOrEqual(0)
    expect(hue('Three Fables')).toBeLessThan(360)
  })
})
