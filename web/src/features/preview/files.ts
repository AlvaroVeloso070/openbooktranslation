/** Which files the reader can show, and which export it opens by default. */
import type { BookFormat, ExportFileOut, OutputFormat } from '@/lib/api/types'

/** How the reader shows a file: foliate-js for EPUB, plain text for text and Markdown, else not at all. */
export type FileKind = 'epub' | 'text' | null

export function fileKind(name: string): FileKind {
  if (/\.epub$/i.test(name)) return 'epub'
  if (/\.(txt|md|markdown)$/i.test(name)) return 'text'
  return null
}

/** The exports the reader can show, newest first (the server lists them so). */
export function readableExports(exports: readonly ExportFileOut[]): ExportFileOut[] {
  return exports.filter((e) => fileKind(e.name) !== null)
}

/**
 * The export the reader opens without `?export=`: the newest one of the book's own kind (an EPUB
 * for EPUB, PDF and Word books, a text file for text and Markdown books), else the newest it can show.
 */
export function latestExport(exports: readonly ExportFileOut[], source: BookFormat): ExportFileOut | null {
  const readable = readableExports(exports)
  const own = fileKind(`.${source}`) === 'text' ? 'text' : 'epub'
  return readable.find((e) => fileKind(e.name) === own) ?? readable[0] ?? null
}

/**
 * The format the reader asks for when it builds an export: one it can show, whatever the book's
 * default output is (a PDF or Word default would give a file the reader cannot open). An EPUB when
 * the book can be written as one, else its own text format.
 */
export function previewFormat(formats: readonly OutputFormat[]): OutputFormat | null {
  if (formats.includes('epub')) return 'epub'
  return formats.find((f) => fileKind(`.${f}`) === 'text') ?? null
}

/** The chapters the side-by-side view shows: every document with blocks, but not the EPUB 2 NCX. */
export function parallelChapters<T extends { blocks: number; href: string }>(documents: readonly T[]): T[] {
  return documents.filter((d) => d.blocks > 0 && !/\.ncx$/i.test(d.href))
}
