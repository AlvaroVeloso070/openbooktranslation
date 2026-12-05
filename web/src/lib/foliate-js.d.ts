// Minimal types for the parts of foliate-js (MIT, pinned in package.json) that the preview uses.
declare module 'foliate-js/vendor/zip.js' {
  export interface Entry {
    filename: string
    uncompressedSize: number
    getData<T>(writer: unknown): Promise<T>
  }
  export function configure(options: { useWebWorkers: boolean }): void
  export class ZipReader {
    constructor(reader: unknown)
    getEntries(): Promise<Entry[]>
  }
  export class BlobReader {
    constructor(blob: Blob)
  }
  export class TextWriter {}
  export class BlobWriter {
    constructor(type?: string)
  }
}

declare module 'foliate-js/epub.js' {
  import type { FoliateBook, FoliateLoader } from '@/lib/foliate'
  export class EPUB {
    constructor(loader: FoliateLoader)
    init(): Promise<FoliateBook>
  }
}

declare module 'foliate-js/paginator.js' {
  export {}
}

declare module 'foliate-js/progress.js' {
  import type { FoliateSection, TocItem } from '@/lib/foliate'
  export class TOCProgress {
    init(options: {
      toc: TocItem[]
      ids: string[]
      splitHref: (href: string) => unknown
      getFragment: (doc: Document, id: string) => Element | null
    }): Promise<void>
    getProgress(index: number, range?: Range | null): TocItem | null | undefined
  }
  export class SectionProgress {
    constructor(sections: FoliateSection[], sizePerLoc: number, sizePerTimeUnit: number)
    sectionFractions: number[]
    getProgress(
      index: number,
      fractionInSection: number,
      pageFraction?: number,
    ): {
      fraction: number
      section: { current: number; total: number }
      location: { current: number; next: number; total: number }
      time: { section: number; total: number }
    }
    getSection(fraction: number): [number, number]
  }
}
