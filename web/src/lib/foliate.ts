/**
 * The book preview's bridge to foliate-js (MIT; pinned to a commit of the upstream repository in
 * package.json, as ADR 0004 and 0009 say).
 *
 * Only the EPUB parser (`epub.js`), the zip reader (`vendor/zip.js`), the paginator
 * (`paginator.js`) and the progress helpers (`progress.js`, pure code) are imported. foliate's
 * `<foliate-view>` (`view.js`) is not: it would add the reading position we need, but it also
 * imports the PDF.js, MOBI, FB2 and comic-book readers, which Vite would then ship. The
 * {@link BookReader} below does the part of `view.js` the reader uses: it turns the paginator's
 * `relocate` event into a fraction of the book, locations, time left, the current chapter and the
 * page-list page.
 */
import type { SectionProgress, TOCProgress } from 'foliate-js/progress.js'
import { samePath, type RelocateDetail } from './readerLocation'

export interface TocItem {
  label: string
  href: string
  subitems?: TocItem[] | null
}

export interface FoliateSection {
  id: string
  linear?: string
  size?: number
  resolveHref?: (href: string) => string
}

export interface FoliateBook {
  sections: FoliateSection[]
  toc?: TocItem[]
  pageList?: TocItem[] | null
  landmarks?: { type: string[]; href: string }[] | null
  dir?: string
  metadata?: { title?: unknown; language?: unknown }
  resolveHref(href: string): { index: number; anchor?: unknown } | null
  splitTOCHref?(href: string): unknown
  getTOCFragment?(doc: Document, id: string): Element | null
  isExternal?(href: string): boolean
  destroy?(): void
}

export interface FoliateLoader {
  entries: unknown[]
  loadText(name: string): Promise<string | null> | null
  loadBlob(name: string, type?: string): Promise<Blob | null> | null
  getSize(name: string): number
}

/** The `relocate` event of foliate's paginator. `fraction` is where the page starts in its section. */
export interface PaginatorRelocate {
  reason: string
  range: Range | null
  index: number
  fraction: number
  size?: number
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

/** A table-of-contents entry with where it starts as a fraction of the book. */
export interface TocEntry {
  label: string
  href: string
  fraction: number
  depth: number
}

/** Where the reader is: what the footer shows, plus the section and how far into it. */
export interface BookLocation extends RelocateDetail {
  /** The section shown (its index in `book.sections`) and its path in the EPUB. */
  index: number
  sectionId: string | null
  /** 0–1: where the page starts in its section. */
  withinSection: number
}

/** About 1,500 bytes of a section make a "location"; 1,600 a minute of reading (as foliate's view). */
const SIZE_PER_LOCATION = 1500
const SIZE_PER_MINUTE = 1600

/**
 * An EPUB in a `<foliate-paginator>`, with the reading position worked out as foliate's
 * `<foliate-view>` does (see the module comment for why that element is not used).
 */
export class BookReader {
  readonly element: Paginator
  readonly book: FoliateBook
  last: BookLocation | null = null
  #sections: SectionProgress
  #toc: TOCProgress | null
  #pages: TOCProgress | null

  private constructor(
    element: Paginator,
    book: FoliateBook,
    progress: {
      sections: SectionProgress
      toc: TOCProgress | null
      pages: TOCProgress | null
    },
  ) {
    this.element = element
    this.book = book
    this.#sections = progress.sections
    this.#toc = progress.toc
    this.#pages = progress.pages
  }

  /** Create the paginator for `book` and listen to it. Append `reader.element`, then go somewhere. */
  static async create(
    book: FoliateBook,
    handlers: { relocate?: (location: BookLocation) => void; load?: (doc: Document, index: number) => void } = {},
  ): Promise<BookReader> {
    const progress = await import('foliate-js/progress.js')
    const sections = new progress.SectionProgress(book.sections, SIZE_PER_LOCATION, SIZE_PER_MINUTE)
    let toc: TOCProgress | null = null
    let pages: TOCProgress | null = null
    if (book.splitTOCHref && book.getTOCFragment) {
      const ids = book.sections.map((s) => s.id)
      const splitHref = book.splitTOCHref.bind(book)
      const getFragment = book.getTOCFragment.bind(book)
      toc = new progress.TOCProgress()
      await toc.init({ toc: book.toc ?? [], ids, splitHref, getFragment })
      pages = new progress.TOCProgress()
      await pages.init({ toc: book.pageList ?? [], ids, splitHref, getFragment })
    }
    const element = await createPaginator()
    const reader = new BookReader(element, book, { sections, toc, pages })
    element.addEventListener('relocate', (e) => {
      const location = reader.#locate((e as CustomEvent<PaginatorRelocate>).detail)
      reader.last = location
      handlers.relocate?.(location)
    })
    element.addEventListener('load', (e) => {
      const { doc, index } = (e as CustomEvent<{ doc: Document; index: number }>).detail
      reader.#handleLinks(doc, index)
      handlers.load?.(doc, index)
    })
    element.open(book)
    return reader
  }

  #locate({ index, fraction, size, range }: PaginatorRelocate): BookLocation {
    const within = Number.isFinite(fraction) ? fraction : 0
    const progress = this.#sections.getProgress(index, within, size ?? 0)
    return {
      ...progress,
      tocItem: this.#toc?.getProgress(index, range) ?? null,
      pageItem: this.#pages?.getProgress(index, range) ?? null,
      index,
      sectionId: this.book.sections[index]?.id ?? null,
      withinSection: Math.min(1, Math.max(0, within)),
    }
  }

  /** Links inside the book go to their target in the reader; links out of it open a new tab. */
  #handleLinks(doc: Document, index: number) {
    doc.addEventListener('click', (e) => {
      const link = (e.target as Element | null)?.closest?.('a[href]')
      if (!link) return
      e.preventDefault()
      const raw = link.getAttribute('href') ?? ''
      const href = this.book.sections[index]?.resolveHref?.(raw) ?? raw
      if (this.book.isExternal?.(href)) window.open(raw, '_blank', 'noopener,noreferrer')
      else void this.goTo(href)
    })
  }

  /** Each section's start as a fraction of the book (as `<foliate-view>`'s). */
  sectionFractions(): number[] {
    return this.#sections.sectionFractions.map((x) => x + Number.EPSILON)
  }

  /** The table of contents, flattened, with where each entry starts as a fraction of the book. */
  toc(): TocEntry[] {
    const fractions = this.sectionFractions()
    const out: TocEntry[] = []
    const walk = (items: TocItem[] | null | undefined, depth: number) => {
      for (const item of items ?? []) {
        const resolved = item.href ? this.book.resolveHref(item.href) : null
        if (resolved && resolved.index >= 0) out.push({ label: item.label.trim(), href: item.href, fraction: fractions[resolved.index] ?? 0, depth })
        walk(item.subitems, depth + 1)
      }
    }
    walk(this.book.toc, 0)
    return out
  }

  goTo(href: string): Promise<void> {
    const resolved = this.book.resolveHref(href)
    return resolved && resolved.index >= 0 ? this.element.goTo(resolved) : Promise.resolve()
  }

  goToFraction(fraction: number): Promise<void> {
    const [index, anchor] = this.#sections.getSection(fraction)
    return this.element.goTo({ index, anchor })
  }

  /** Go to a section (by its path in the EPUB) and a fraction of it. False when there is no such section. */
  async goToSection(sectionId: string, within: number): Promise<boolean> {
    const index = this.book.sections.findIndex((s) => samePath(s.id, sectionId))
    if (index < 0) return false
    await this.element.goTo({ index, anchor: Math.min(1, Math.max(0, within)) })
    return true
  }

  /** The start of the text: the `bodymatter` landmark, else the first section in reading order. */
  goToTextStart(): Promise<void> {
    const start = this.book.landmarks?.find((m) => m.type.includes('bodymatter') || m.type.includes('text'))?.href
    if (start) return this.goTo(start)
    return this.element.goTo({ index: firstLinearSection(this.book) })
  }

  next(): Promise<void> {
    return this.element.next()
  }

  prev(): Promise<void> {
    return this.element.prev()
  }

  goLeft(): Promise<void> {
    return this.book.dir === 'rtl' ? this.next() : this.prev()
  }

  goRight(): Promise<void> {
    return this.book.dir === 'rtl' ? this.prev() : this.next()
  }

  /** Tear the paginator down and take it out of the page. */
  destroy(): void {
    try {
      this.element.destroy()
    } catch {
      // a paginator that never rendered has nothing to tear down
    }
    this.element.remove()
  }
}
