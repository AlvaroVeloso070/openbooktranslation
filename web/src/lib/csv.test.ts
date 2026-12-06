import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import type { GlossaryEntry } from '@/lib/api/types'
import { CsvError, csvToGlossary, glossaryToCsv, parseCsv } from './csv'

describe('glossary CSV', () => {
  it('parses a file with a header, quotes, commas and line breaks', () => {
    const text = '﻿term,translation,note\r\n' + 'Fox,Raposa,\r\n' + '"Hare, the",Lebre,"says ""hi"""\n' + 'Wolf,Lobo,"two\nlines"\n'
    expect(csvToGlossary(text)).toEqual([
      { term: 'Fox', translation: 'Raposa', note: '', source: 'user' },
      { term: 'Hare, the', translation: 'Lebre', note: 'says "hi"', source: 'user' },
      { term: 'Wolf', translation: 'Lobo', note: 'two\nlines', source: 'user' },
    ])
  })

  it('accepts files without a header and without notes', () => {
    expect(csvToGlossary('Aesop,Esopo\nGrapes,Uvas')).toEqual([
      { term: 'Aesop', translation: 'Esopo', note: '', source: 'user' },
      { term: 'Grapes', translation: 'Uvas', note: '', source: 'user' },
    ])
  })

  it('export round-trips through import', () => {
    const entries: GlossaryEntry[] = [
      { term: 'Fox', translation: 'Raposa', note: '', source: 'user' },
      { term: 'Hare, the', translation: 'A "Lebre"', note: 'line one\nline two', source: 'user' },
      { term: 'Ærøskøbing', translation: 'Ærøskøbing', note: 'place ⟦name⟧', source: 'user' },
    ]
    const csv = glossaryToCsv(entries)
    expect(csv.startsWith('term,translation,note\r\n')).toBe(true)
    expect(csvToGlossary(csv)).toEqual(entries)
  })

  it('rejects empty terms, extra columns and unterminated quotes', () => {
    expect(() => csvToGlossary('term,translation\n,Raposa')).toThrow(CsvError)
    expect(() => csvToGlossary('a,b,c,d')).toThrow(/at most 3 columns/)
    expect(() => parseCsv('"open')).toThrow(/quoted cell/)
  })

  it('skips blank lines', () => {
    expect(parseCsv('a,b\n\n,\nc,d\n')).toEqual([
      ['a', 'b'],
      ['c', 'd'],
    ])
  })
})

describe('CSV errors in other languages', () => {
  afterEach(() => useLocale.setState({ locale: 'en' }))

  it('name the row in Portuguese and Spanish', () => {
    useLocale.setState({ locale: 'pt' })
    expect(() => csvToGlossary('a,b,c,d')).toThrow('Linha 1: são permitidas no máximo 3 colunas.')
    useLocale.setState({ locale: 'es' })
    expect(() => parseCsv('"open')).toThrow('El archivo termina dentro de una celda entre comillas.')
  })
})
