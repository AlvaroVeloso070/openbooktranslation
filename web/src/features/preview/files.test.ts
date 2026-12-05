import { describe, expect, it } from 'vitest'
import type { ExportFileOut } from '@/lib/api/types'
import { fileKind, latestExport, previewFormat, readableExports } from './files'

const file = (name: string): ExportFileOut => ({ name, size: 1000, modified_at: '2026-12-05T10:00:00Z', url: `/api/projects/b/exports/${name}` })

describe('files the reader can show', () => {
  it('shows EPUB and text files, not PDFs or Word documents', () => {
    expect(fileKind('Três Fábulas de Esopo - Esopo.epub')).toBe('epub')
    expect(fileKind('Três Fábulas de Esopo - Esopo.bilingual.epub')).toBe('epub')
    expect(fileKind('book.md')).toBe('text')
    expect(fileKind('book.TXT')).toBe('text')
    expect(fileKind('Três Fábulas de Esopo - Esopo.pdf')).toBeNull()
    expect(fileKind('book.PDF')).toBeNull()
    expect(fileKind('book.docx')).toBeNull()
  })

  it('leaves PDF exports out of the reader’s list', () => {
    const pdf = file('Fables - Aesop.pdf')
    const epub = file('Fables - Aesop.epub')
    const txt = file('Fables - Aesop.txt')
    expect(readableExports([pdf, epub, file('Fables - Aesop.docx'), txt])).toEqual([epub, txt])
  })

  it('never opens a PDF by default, even the newest one', () => {
    const pdf = file('Fables - Aesop.pdf')
    const epub = file('Fables - Aesop.epub')
    const txt = file('Fables - Aesop.txt')
    // Newest first: the PDF is skipped for the book's own kind of export.
    expect(latestExport([pdf, epub], 'epub')).toBe(epub)
    expect(latestExport([pdf, epub], 'pdf')).toBe(epub)
    expect(latestExport([pdf, txt], 'txt')).toBe(txt)
    // Else the newest it can show; a PDF alone gives nothing to open.
    expect(latestExport([pdf, txt], 'epub')).toBe(txt)
    expect(latestExport([pdf], 'epub')).toBeNull()
  })
})

describe('the format the reader builds', () => {
  it('is one the reader can show, never PDF or Word', () => {
    expect(previewFormat(['epub', 'bilingual-epub', 'pdf'])).toBe('epub')
    expect(previewFormat(['pdf', 'epub'])).toBe('epub')
    expect(previewFormat(['docx', 'epub', 'pdf'])).toBe('epub')
    expect(previewFormat(['md', 'pdf'])).toBe('md')
    expect(previewFormat(['txt', 'pdf'])).toBe('txt')
    expect(previewFormat(['pdf'])).toBeNull()
  })
})
