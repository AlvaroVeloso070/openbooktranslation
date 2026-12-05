/**
 * The reader's bridge to foliate-js (MIT, pinned to the same commit and patch as `web/`). Unlike
 * the MVP, which drives the bare paginator, this uses `<foliate-view>`: it adds reading progress
 * (fraction, locations, time left, current chapter and page-list page) on top of the paginator.
 */
import type { RelocateDetail } from './readerLocation'

export interface TocItem {
  label: string
  href: string
  subitems?: TocItem[] | null
}

export interface FoliateBook {
  sections: { id: string; linear?: string; size?: number }[]
  toc?: TocItem[]
  pageList?: TocItem[]
  dir?: string
  metadata?: { title?: unknown; language?: unknown }
  resolveHref(href: string): { index: number; anchor?: unknown } | null
  destroy?(): void
}

export interface FoliateLoader {
  entries: unknown[]
  loadText(name: string): Promise<string | null> | null
  loadBlob(name: string, type?: string): Promise<Blob | null> | null
  getSize(name: string): number
}

export interface FoliateRenderer extends HTMLElement {
  setStyles(styles: string): void
  next(): Promise<void>
  prev(): Promise<void>
}

export interface FoliateView extends HTMLElement {
  book: FoliateBook
  renderer: FoliateRenderer
  lastLocation: RelocateDetail | null
  open(book: FoliateBook): Promise<void>
  close(): void
  init(options: { lastLocation?: unknown; showTextStart?: boolean }): Promise<void>
  goTo(target: string | number): Promise<unknown>
  goToFraction(fraction: number): Promise<void>
  getSectionFractions(): number[]
  next(): Promise<void>
  prev(): Promise<void>
  goLeft(): Promise<void>
  goRight(): Promise<void>
}

/** Parse an EPUB file (as foliate-js's `makeBook` does for zip files). From `web/src/lib/foliate.ts`. */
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

export async function createView(): Promise<FoliateView> {
  await import('foliate-js/view.js')
  return document.createElement('foliate-view') as FoliateView
}

/** The table of contents, flattened, with where each entry starts as a fraction of the book. */
export function tocWithFractions(view: FoliateView): { label: string; href: string; fraction: number; depth: number }[] {
  const fractions = view.getSectionFractions()
  const out: { label: string; href: string; fraction: number; depth: number }[] = []
  const walk = (items: TocItem[] | null | undefined, depth: number) => {
    for (const item of items ?? []) {
      const resolved = item.href ? view.book.resolveHref(item.href) : null
      if (resolved && resolved.index >= 0) out.push({ label: item.label.trim(), href: item.href, fraction: fractions[resolved.index] ?? 0, depth })
      walk(item.subitems, depth + 1)
    }
  }
  walk(view.book.toc, 0)
  return out
}
