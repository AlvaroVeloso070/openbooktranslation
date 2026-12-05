/**
 * The book preview's bridge to foliate-js (MIT; pinned to a commit of the upstream repository in
 * package.json, as ADR 0004 says). Only the EPUB parser, the zip reader and the paginator are
 * imported, so the PDF, MOBI and other readers of foliate-js stay out of the build.
 */

export interface TocItem {
  label: string
  href: string
  subitems?: TocItem[] | null
}

export interface FoliateSection {
  id: string
  linear?: string
}

export interface FoliateBook {
  sections: FoliateSection[]
  toc?: TocItem[]
  dir?: string
  metadata?: { title?: unknown }
  resolveHref(href: string): { index: number; anchor?: unknown } | null
  destroy?(): void
}

export interface FoliateLoader {
  entries: unknown[]
  loadText(name: string): Promise<string | null> | null
  loadBlob(name: string, type?: string): Promise<Blob | null> | null
  getSize(name: string): number
}

export interface Paginator extends HTMLElement {
  open(book: FoliateBook): void
  goTo(target: { index: number; anchor?: unknown }): Promise<void>
  next(): Promise<void>
  prev(): Promise<void>
  setStyles(styles: string): void
  destroy(): void
}

/** Parse an EPUB file (as foliate-js's `makeBook` does for zip files). */
export async function openEpub(file: Blob): Promise<FoliateBook> {
  const { configure, ZipReader, BlobReader, TextWriter, BlobWriter } = await import('foliate-js/vendor/zip.js')
  configure({ useWebWorkers: false })
  const reader = new ZipReader(new BlobReader(file))
  const entries = await reader.getEntries()
  const map = new Map(entries.map((entry) => [entry.filename, entry]))
  const loader: FoliateLoader = {
    entries,
    loadText: (name) => map.get(name)?.getData<string>(new TextWriter()) ?? null,
    loadBlob: (name, type) => map.get(name)?.getData<Blob>(new BlobWriter(type)) ?? null,
    getSize: (name) => map.get(name)?.uncompressedSize ?? 0,
  }
  const { EPUB } = await import('foliate-js/epub.js')
  return new EPUB(loader).init()
}

/** A `<foliate-paginator>` element (the custom element is defined on first use). */
export async function createPaginator(): Promise<Paginator> {
  await import('foliate-js/paginator.js')
  return document.createElement('foliate-paginator') as Paginator
}

/** The book's table of contents, flattened, with the section index each entry opens. */
export function flattenToc(book: FoliateBook): { label: string; index: number; href: string; depth: number }[] {
  const result: { label: string; index: number; href: string; depth: number }[] = []
  const walk = (items: TocItem[] | null | undefined, depth: number) => {
    for (const item of items ?? []) {
      const resolved = item.href ? book.resolveHref(item.href) : null
      if (resolved && resolved.index >= 0) {
        result.push({ label: item.label.trim(), index: resolved.index, href: item.href, depth })
      }
      walk(item.subitems, depth + 1)
    }
  }
  walk(book.toc, 0)
  return result
}

/** Index of the first section in reading order (`linear` is not `no`). */
export function firstLinearSection(book: FoliateBook): number {
  const index = book.sections.findIndex((section) => section.linear !== 'no')
  return index < 0 ? 0 : index
}
