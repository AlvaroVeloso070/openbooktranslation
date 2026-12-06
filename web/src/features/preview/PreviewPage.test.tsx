import { act, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest'
import { useLocale } from '@/i18n'
import type { BlockOut, DocumentOut, ExportFileOut } from '@/lib/api/types'
import type { BookLocation, FoliateBook } from '@/lib/foliate'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { project, summary } from '@/lib/testing/fixtures'
import { useReaderPrefs } from '@/stores/reader'

type Spy = Mock<(...args: unknown[]) => void>

// foliate-js needs a real browser (frames, layout): the tests drive a fake reader with its API.
const fake = vi.hoisted(() => ({
  readers: [] as {
    url: string
    element: HTMLElement & { setStyles: (css: string) => void; styles: string }
    goToSection: Spy
    goToFraction: Spy
    goToTextStart: Spy
    goLeft: Spy
    goRight: Spy
    goTo: Spy
    relocate: (index: number, within: number) => void
  }[],
  lastUrl: '',
}))

const SECTIONS = ['OEBPS/one.xhtml', 'OEBPS/two.xhtml', 'OEBPS/three.xhtml']
const LABELS = ['One', 'Two', 'Three']

vi.mock('@/lib/foliate', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/foliate')>()
  const book = {
    sections: SECTIONS.map((id) => ({ id })),
    pageList: Array.from({ length: 12 }, (_, i) => ({ label: String(i + 1), href: '' })),
    metadata: { title: 'Three Fables' },
    resolveHref: () => null,
  } as unknown as FoliateBook
  class FakeReader {
    last: BookLocation | null = null
    element = Object.assign(document.createElement('div'), {
      styles: '',
      setStyles(css: string) {
        this.styles = css
      },
    })
    #relocate: (l: BookLocation) => void
    constructor(relocate: (l: BookLocation) => void) {
      this.#relocate = relocate
    }
    static async create(_: FoliateBook, handlers: { relocate?: (l: BookLocation) => void }) {
      const reader = new FakeReader(handlers.relocate ?? (() => {}))
      fake.readers.push({
        url: fake.lastUrl,
        element: reader.element,
        goToSection: vi.fn(),
        goToFraction: vi.fn(),
        goToTextStart: vi.fn(),
        goLeft: vi.fn(),
        goRight: vi.fn(),
        goTo: vi.fn(),
        relocate: (index, within) => reader.relocateTo(index, within),
      })
      return reader
    }
    get spy() {
      return fake.readers.find((r) => r.element === this.element)!
    }
    relocateTo(index: number, within: number) {
      const location: BookLocation = {
        index,
        sectionId: SECTIONS[index],
        withinSection: within,
        fraction: (index + within) / SECTIONS.length,
        location: { current: index * 4, total: 12 },
        time: { section: 4, total: 12 },
        tocItem: { label: LABELS[index] },
        pageItem: { label: String(index * 4 + 1 + Math.round(within * 3)) },
      }
      this.last = location
      act(() => this.#relocate(location))
    }
    toc() {
      return LABELS.map((label, i) => ({ label, href: SECTIONS[i], fraction: i / 3, depth: 0 }))
    }
    async goToSection(id: string, within: number) {
      this.spy.goToSection(id, within)
      const index = SECTIONS.findIndex((s) => s.endsWith(id) || id.endsWith(s))
      if (index < 0) return false
      this.relocateTo(index, within)
      return true
    }
    async goToFraction(f: number) {
      this.spy.goToFraction(f)
    }
    async goToTextStart() {
      this.spy.goToTextStart()
      this.relocateTo(0, 0)
    }
    async goTo(href: string) {
      this.spy.goTo(href)
    }
    async goLeft() {
      this.spy.goLeft()
    }
    async goRight() {
      this.spy.goRight()
    }
    destroy() {
      this.element.remove()
    }
  }
  return {
    ...actual,
    BookReader: FakeReader,
    openEpub: vi.fn(async () => book),
  }
})

const DOCS: DocumentOut[] = LABELS.map((title, idx) => ({
  idx,
  href: SECTIONS[idx],
  title,
  blocks: 3,
  progress: { pending: 0, in_progress: 0, done: 3, failed: 0, edited: 0, total: 3 },
  tokens: 300,
  tokens_done: 300,
}))

function block(doc: number, seq: number): BlockOut {
  return {
    id: `d${doc}-b${seq}`,
    document_idx: doc,
    seq,
    kind: seq === 0 ? 'heading' : 'paragraph',
    locator: '',
    source: seq === 0 ? LABELS[doc] : `Source ${doc}.${seq} with ⟦1⟧bold⟦/1⟧ text`,
    spans: [{ n: 1, tag: 'strong', attrs: {}, void: false, raw: null }],
    translation: seq === 2 ? null : `Tradução ${doc}.${seq}`,
    status: seq === 2 ? 'pending' : 'done',
    error: null,
    attempts: 1,
    engine: 'fake',
    model: 'm',
    updated_at: null,
    findings: [],
    revision: null,
  }
}

function exportFile(name: string, modified = '2026-12-05T10:00:00Z'): ExportFileOut {
  return { name, size: 1000, modified_at: modified, url: `/api/projects/three-fables/exports/${encodeURIComponent(name)}` }
}

const EPUB = exportFile('three-fables.pt-BR.epub')
const TXT = exportFile('three-fables.pt-BR.txt', '2026-12-05T11:00:00Z')

/** The fake API, plus fetch(url) for the files (the reader fetches them by URL). */
function serve(exports: ExportFileOut[] = [EPUB, TXT], overrides: Record<string, unknown> = {}) {
  const server = mockApi({
    'GET /api/projects': [summary()],
    'GET /api/projects/three-fables': project({ documents: DOCS }),
    'GET /api/projects/three-fables/exports': exports,
    'GET /api/projects/three-fables/source': () => new Response('epub'),
    [`GET ${EPUB.url}`]: () => new Response('epub'),
    'GET /api/projects/three-fables/exports/three-fables.pt-BR.txt': () => new Response('Era uma vez.\n\nFim.'),
    ...Object.fromEntries(
      [0, 1, 2].map((doc) => [
        `GET /api/projects/three-fables/documents/${doc}/blocks`,
        { items: [0, 1, 2].map((seq) => block(doc, seq)), total: 3, offset: 0, limit: 500 },
      ]),
    ),
    ...overrides,
  })
  vi.stubGlobal('fetch', (input: Request | string) => {
    const request = typeof input === 'string' ? new Request(new URL(input, 'http://127.0.0.1')) : input
    if (typeof input === 'string') fake.lastUrl = new URL(request.url).pathname
    return server.fetch(request)
  })
  return server
}

/**
 * Lay the side-by-side view out as a browser would: a chapter is 1000 px high until it loads and
 * 1300 px after (rows of 300 px from 40 px down), one under the other.
 */
function layout() {
  const proto = HTMLElement.prototype
  const scrollTops = new WeakMap<Element, number>()
  const height = (section: Element) => (section.getAttribute('aria-busy') === 'true' ? 1000 : 1300)
  const sectionTop = (section: Element) => {
    let top = 0
    for (const s of section.parentElement?.querySelectorAll(':scope > section') ?? []) {
      if (s === section) break
      top += height(s)
    }
    return top
  }
  const defs: [string, PropertyDescriptor][] = [
    [
      'offsetTop',
      {
        get(this: HTMLElement) {
          if (this.dataset.chapterIndex) return sectionTop(this)
          const section = this.closest('section')
          if (this.dataset.block && section) return sectionTop(section) + 40 + Number(this.dataset.block.split('-b')[1]) * 300
          return 0
        },
      },
    ],
    ['offsetHeight', { get: () => 300 }],
    ['clientHeight', { get: () => 800 }],
    [
      'scrollHeight',
      {
        get(this: HTMLElement) {
          return [...this.querySelectorAll('section')].reduce((n, s) => n + height(s), 0)
        },
      },
    ],
    [
      'scrollTop',
      {
        get(this: Element) {
          return scrollTops.get(this) ?? 0
        },
        set(this: Element, v: number) {
          scrollTops.set(this, v)
        },
      },
    ],
  ]
  for (const [name, def] of defs) Object.defineProperty(proto, name, { configurable: true, ...def })
  Element.prototype.scrollTo = function (this: Element, options?: ScrollToOptions | number) {
    if (typeof options === 'object') this.scrollTop = options.top ?? 0
  } as Element['scrollTo']
  Element.prototype.scrollBy = function (this: Element, options?: ScrollToOptions | number) {
    if (typeof options === 'object') this.scrollTop += options.top ?? 0
  } as Element['scrollBy']
  return () => {
    for (const [name] of defs) delete (proto as unknown as Record<string, unknown>)[name]
  }
}

/** An IntersectionObserver the test triggers. */
function intersections() {
  const observers: { callback: IntersectionObserverCallback; targets: Element[] }[] = []
  vi.stubGlobal(
    'IntersectionObserver',
    class {
      targets: Element[] = []
      constructor(callback: IntersectionObserverCallback) {
        observers.push({ callback, targets: this.targets })
      }
      observe(el: Element) {
        this.targets.push(el)
      }
      disconnect() {}
      unobserve() {}
    },
  )
  return {
    /** Chapter `i` comes near the view. */
    show(i: number) {
      for (const o of observers) {
        const target = o.targets.find((t) => (t as HTMLElement).dataset.chapterIndex === String(i))
        if (target) act(() => o.callback([{ isIntersecting: true, target } as unknown as IntersectionObserverEntry], {} as IntersectionObserver))
      }
    },
  }
}

const blockCalls = (server: ReturnType<typeof serve>) =>
  server.fetch.mock.calls.map(([r]) => new URL((r as Request).url).pathname).filter((p) => p.includes('/blocks'))

let restoreLayout: () => void
beforeEach(() => {
  resetStores()
  fake.readers.length = 0
  restoreLayout = layout()
})
afterEach(() => {
  restoreLayout()
  vi.unstubAllGlobals()
})

async function openReader(path = '/books/three-fables/preview') {
  const app = renderApp(path)
  await screen.findByRole('radiogroup', { name: 'Version' }, { timeout: 3000 })
  return app
}

const footerPage = () => screen.getByTestId('reader-page')
const footerChapter = () => screen.getByTestId('reader-chapter')

describe('Preview', () => {
  it('opens the latest EPUB export, with page X of Y from the page list', async () => {
    serve()
    await openReader()
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    // The newest file is the TXT, but an EPUB book opens its newest EPUB.
    expect(fake.readers[0].url).toBe(EPUB.url)
    expect(screen.getByRole('radio', { name: /Translation/ })).toHaveAttribute('aria-checked', 'true')
    await waitFor(() => expect(footerPage()).toHaveTextContent('Page 1 of 12'))
    expect(footerChapter()).toHaveTextContent('One')
    expect(screen.getByText('0% read')).toBeInTheDocument()
    expect(screen.getByText('4 min left in chapter')).toBeInTheDocument()

    act(() => fake.readers[0].relocate(1, 0.5))
    expect(footerPage()).toHaveTextContent('Page 7 of 12')
    expect(footerChapter()).toHaveTextContent('Two')
    expect(screen.getByText('50% read')).toBeInTheDocument()
  })

  it('opens the original from the source file', async () => {
    serve()
    const { user } = await openReader()
    await user.click(screen.getByRole('radio', { name: /Original/ }))
    await waitFor(() => expect(fake.readers.at(-1)?.url).toBe('/api/projects/three-fables/source'))
    expect(screen.getByRole('region', { name: 'Original book' })).toBeInTheDocument()
  })

  it('shows a text export as plain text (?export=<name>)', async () => {
    serve()
    await openReader(`/books/three-fables/preview?export=${encodeURIComponent(TXT.name)}`)
    const region = await screen.findByRole('region', { name: 'Translated book' })
    await waitFor(() => expect(region).toHaveTextContent('Era uma vez. Fim.'))
    expect(fake.readers).toHaveLength(0)
    // No page layouts for plain text.
    expect(screen.queryByRole('radiogroup', { name: 'Pages' })).not.toBeInTheDocument()
  })

  it('opens an export named with spaces and accents (?export=<encoded name>)', async () => {
    const named = exportFile('Três Fábulas de Esopo - Esopo.epub')
    expect(named.url).toBe('/api/projects/three-fables/exports/Tr%C3%AAs%20F%C3%A1bulas%20de%20Esopo%20-%20Esopo.epub')
    vi.spyOn(toast, 'error').mockImplementation(() => 1)
    // Not the one opened by default: the newest EPUB comes first.
    serve([EPUB, TXT, named], { [`GET ${named.url}`]: () => new Response('epub') })
    await openReader(`/books/three-fables/preview?export=${encodeURIComponent(named.name)}`)
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    expect(fake.readers[0].url).toBe(named.url)
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('switches to another export and back from the menu', async () => {
    serve()
    const { user, router } = await openReader()
    await user.click(screen.getByRole('button', { name: 'Export shown' }))
    await user.click(await screen.findByRole('menuitemradio', { name: /three-fables\.pt-BR\.txt/ }))
    expect(router.state.location.search).toBe(`?export=${encodeURIComponent(TXT.name)}`)
    expect(await screen.findByRole('region', { name: 'Translated book' })).toHaveTextContent('Era uma vez.')
  })

  it('offers to build an export when there is none', async () => {
    let list: ExportFileOut[] = []
    const server = serve([], {
      'GET /api/projects/three-fables/exports': () => list,
      'POST /api/projects/three-fables/exports': () => {
        list = [EPUB]
        return { ...EPUB, format: 'epub', total: 9, translated: 9, untranslated: 0, failed: 0, edited: 0, invalid: [], warnings: [] }
      },
    })
    const { user, router } = await openReader()
    // Without an export the reader opens on the original.
    expect(screen.getByRole('radio', { name: /Original/ })).toHaveAttribute('aria-checked', 'true')
    await user.click(screen.getByRole('radio', { name: /Translation/ }))
    expect(screen.getByText('There is no export to read yet')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Build an export' }))
    await waitFor(() => expect(fake.readers.at(-1)?.url).toBe(EPUB.url))
    expect(server.calls('POST /api/projects/three-fables/exports')).toHaveLength(1)
    // An EPUB the reader can show, not the book's default output format.
    expect(await server.calls('POST /api/projects/three-fables/exports')[0].json()).toEqual({ format: 'epub' })
    expect(router.state.location.search).toBe(`?export=${encodeURIComponent(EPUB.name)}`)
  })

  it('explains an original the browser cannot show', async () => {
    serve([EPUB], { 'GET /api/projects/three-fables': project({ documents: DOCS, source_format: 'docx', original_filename: 'fables.docx' }) })
    const { user } = await openReader()
    await user.click(screen.getByRole('radio', { name: /Original/ }))
    expect(screen.getByText('The original Word file cannot be shown here')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Download it' })).toHaveAttribute('href', '/api/projects/three-fables/source')
  })
})

describe('Preview layouts', () => {
  it('keeps the chapter when switching to side by side and back', async () => {
    const server = serve()
    const { user } = await openReader()
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    // The last page of chapter Two: the paginator says 1 (the end of the chapter).
    act(() => fake.readers[0].relocate(1, 1))

    await user.click(screen.getByRole('radio', { name: 'Side by side' }))
    const view = await screen.findByRole('region', { name: 'Original and translation side by side' })
    // Only that chapter loads.
    await waitFor(() => expect(blockCalls(server)).toEqual(['/api/projects/three-fables/documents/1/blocks']))
    await within(view).findByText('Tradução 1.1')
    // Still chapter Two, not the next one.
    expect(footerChapter()).toHaveTextContent('Two')
    expect(footerPage()).toHaveTextContent(/Paragraph \d of 9/)

    await user.click(screen.getByRole('radio', { name: /Original/ }))
    await waitFor(() => expect(fake.readers).toHaveLength(2))
    const original = fake.readers[1]
    expect(original.url).toBe('/api/projects/three-fables/source')
    expect(original.goToSection).toHaveBeenCalledWith('OEBPS/two.xhtml', expect.any(Number))
    await waitFor(() => expect(footerChapter()).toHaveTextContent('Two'))
  })

  it('opens side by side in the chapter from the middle of a page, as far into it', async () => {
    serve()
    const { user } = await openReader()
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    act(() => fake.readers[0].relocate(1, 0.3))
    await user.click(screen.getByRole('radio', { name: 'Side by side' }))
    const view = await screen.findByRole('region', { name: 'Original and translation side by side' })
    await within(view).findByText('Tradução 1.1')
    // Chapter Two starts at 1000 (One has not loaded) and is 1300 high: 30% into it.
    expect(view.scrollTop).toBe(1390)
    expect(footerChapter()).toHaveTextContent('Two')
  })

  it('keeps its place when a chapter above it arrives', async () => {
    serve()
    const io = intersections()
    const { user } = await openReader()
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    act(() => fake.readers[0].relocate(1, 0.3))
    await user.click(screen.getByRole('radio', { name: 'Side by side' }))
    const view = await screen.findByRole('region', { name: 'Original and translation side by side' })
    await within(view).findByText('Tradução 1.1')
    expect(view.scrollTop).toBe(1390)
    io.show(0)
    await within(view).findByText('Tradução 0.1')
    // Chapter One grew by 300 px: the view moved with it.
    expect(view.scrollTop).toBe(1690)
    expect(footerChapter()).toHaveTextContent('Two')
  })

  it('keeps the place between the original and the translation', async () => {
    serve()
    const { user } = await openReader()
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    act(() => fake.readers[0].relocate(2, 0.25))
    await user.click(screen.getByRole('radio', { name: /Original/ }))
    await waitFor(() => expect(fake.readers).toHaveLength(2))
    expect(fake.readers[1].goToSection).toHaveBeenCalledWith('OEBPS/three.xhtml', 0.25)
  })

  it('loads the side-by-side chapters as they come near the view', async () => {
    const server = serve()
    const io = intersections()
    const { user } = await openReader()
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    await user.click(screen.getByRole('radio', { name: 'Side by side' }))
    const view = await screen.findByRole('region', { name: 'Original and translation side by side' })
    await within(view).findByText('Tradução 0.1')
    expect(blockCalls(server)).toEqual(['/api/projects/three-fables/documents/0/blocks'])
    expect(within(view).queryByText('Tradução 2.1')).not.toBeInTheDocument()

    io.show(2)
    await within(view).findByText('Tradução 2.1')
    expect(blockCalls(server)).toEqual(['/api/projects/three-fables/documents/0/blocks', '/api/projects/three-fables/documents/2/blocks'])
    // A chapter loads once.
    io.show(2)
    expect(blockCalls(server)).toHaveLength(2)
    // Formatting shows, and blocks not translated yet say so.
    expect(within(view).getAllByText('bold')[0].tagName).toBe('STRONG')
    expect(within(view).getAllByText('Not translated yet.').length).toBeGreaterThan(0)
  })

  it('loads the chapters near the place it opened once it is there', async () => {
    let release = () => {}
    const held = new Promise<void>((resolve) => (release = resolve))
    const server = serve(undefined, {
      'GET /api/projects/three-fables/documents/1/blocks': async () => {
        await held
        return { items: [0, 1, 2].map((seq) => block(1, seq)), total: 3, offset: 0, limit: 500 }
      },
    })
    const io = intersections()
    const { user } = await openReader()
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    act(() => fake.readers[0].relocate(1, 0))
    await user.click(screen.getByRole('radio', { name: 'Side by side' }))
    const view = await screen.findByRole('region', { name: 'Original and translation side by side' })
    // Chapter Three is near, but the view is on its way to chapter Two: that comes first.
    io.show(2)
    expect(blockCalls(server)).toEqual(['/api/projects/three-fables/documents/1/blocks'])
    act(() => release())
    await within(view).findByText('Tradução 2.1')
    expect(blockCalls(server)).toEqual(['/api/projects/three-fables/documents/1/blocks', '/api/projects/three-fables/documents/2/blocks'])
    expect(within(view).getByText('Tradução 1.1')).toBeInTheDocument()
  })

  it('goes to a chapter from the contents, loading it first', async () => {
    const server = serve()
    const { user } = await openReader()
    await user.click(screen.getByRole('radio', { name: 'Side by side' }))
    const view = await screen.findByRole('region', { name: 'Original and translation side by side' })
    await within(view).findByText('Tradução 0.1')
    await user.keyboard('t')
    const contents = await screen.findByRole('navigation', { name: 'Contents' })
    await user.click(within(contents).getByRole('button', { name: /Three/ }))
    await within(view).findByText('Tradução 2.1')
    expect(blockCalls(server).at(-1)).toBe('/api/projects/three-fables/documents/2/blocks')
    expect(view.scrollTop).toBe(2300)
    expect(footerChapter()).toHaveTextContent('Three')
  })

  it('turns pages with the arrow keys and hides the bars with F', async () => {
    serve()
    const { user } = await openReader()
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    await user.keyboard('{ArrowRight}{ArrowRight}{ArrowLeft}')
    expect(fake.readers[0].goRight).toHaveBeenCalledTimes(2)
    expect(fake.readers[0].goLeft).toHaveBeenCalledTimes(1)
    const footer = screen.getByTestId('reader-chapter').closest('footer')!
    expect(footer).toHaveStyle({ pointerEvents: 'auto' })
    await user.keyboard('f')
    expect(footer).toHaveStyle({ pointerEvents: 'none' })
  })
})

describe('Text settings', () => {
  it('apply to the book and are remembered', async () => {
    serve()
    const { user, unmount } = await openReader()
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    const element = fake.readers[0].element
    expect(element.getAttribute('max-column-count')).toBe('1')

    await user.click(screen.getByRole('radio', { name: 'Two pages' }))
    expect(element.getAttribute('max-column-count')).toBe('2')
    // Two pages keep the same book open, so the place stays.
    expect(fake.readers).toHaveLength(1)

    await user.click(screen.getByRole('button', { name: 'Text and layout' }))
    await user.click(await screen.findByRole('radio', { name: 'Sans' }))
    await user.click(screen.getByRole('radio', { name: 'Wide' }))
    expect(element.styles).toContain('Inter Variable')
    expect(element.getAttribute('margin')).toBe('72px')

    const saved = JSON.parse(localStorage.getItem('obt.reader') ?? '{}').state
    expect(saved).toMatchObject({ spread: 'double', typeface: 'sans', margin: 'wide', fontSize: 100 })

    unmount()
    // Next time (a new page load reads the same storage).
    await useReaderPrefs.persist.rehydrate()
    serve()
    const again = await openReader()
    await waitFor(() => expect(fake.readers).toHaveLength(2))
    expect(fake.readers[1].element.getAttribute('max-column-count')).toBe('2')
    await again.user.click(screen.getByRole('button', { name: 'Text and layout' }))
    expect(await screen.findByRole('radio', { name: 'Sans' })).toHaveAttribute('aria-checked', 'true')
  })
})

describe('Preview in another language', () => {
  it('reads in Portuguese, and follows a change to Spanish', async () => {
    useLocale.setState({ locale: 'pt' })
    serve()
    const { user } = renderApp('/books/three-fables/preview')
    await screen.findByRole('radiogroup', { name: 'Versão' }, { timeout: 3000 })
    await waitFor(() => expect(fake.readers).toHaveLength(1))
    expect(screen.getByRole('radio', { name: /Tradução/ })).toHaveAttribute('aria-checked', 'true')
    await waitFor(() => expect(footerPage()).toHaveTextContent('Página 1 de 12'))
    expect(screen.getByText('0% lido')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Próxima página' })).toBeInTheDocument()

    await user.click(screen.getByRole('radio', { name: 'Lado a lado' }))
    const view = await screen.findByRole('region', { name: 'Original e tradução lado a lado' })
    await within(view).findByText('Tradução 0.1')
    expect(within(view).getAllByText('Ainda não traduzido.').length).toBeGreaterThan(0)
    expect(footerPage()).toHaveTextContent(/Parágrafo \d de 9/)

    act(() => useLocale.setState({ locale: 'es' }))
    expect(screen.getByRole('region', { name: 'Original y traducción en paralelo' })).toBe(view)
    expect(within(view).getAllByText('Aún sin traducir.').length).toBeGreaterThan(0)
    expect(footerPage()).toHaveTextContent(/Párrafo \d de 9/)
    await user.click(screen.getByRole('button', { name: 'Texto y diseño' }))
    expect(await screen.findByRole('radio', { name: 'Sin serifa' })).toBeInTheDocument()
    expect(screen.getByRole('slider', { name: 'Interlineado' })).toBeInTheDocument()
  })
})
