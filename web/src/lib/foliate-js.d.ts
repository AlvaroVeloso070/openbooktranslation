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
