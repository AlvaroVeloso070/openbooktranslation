import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ExportFileOut, ExportOut, PipelineConfig, ProjectOut } from '@/lib/api/types'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { config, jsonResponse, project, summary } from '@/lib/testing/fixtures'
import { deviceOf, ereaderFor } from './ereader'

const BASE = '/api/projects/three-fables'
const EPUB_NAME = 'three-fables.pt-BR.epub'

function report(overrides: Partial<ExportOut> = {}): ExportOut {
  return {
    name: EPUB_NAME,
    size: 245_760,
    modified_at: '2026-12-05T10:00:00Z',
    url: `${BASE}/exports/${EPUB_NAME}`,
    format: 'epub',
    total: 10,
    translated: 4,
    untranslated: 6,
    failed: 0,
    edited: 1,
    invalid: [],
    pages: 212,
    cover: 'custom',
    warnings: ['The cover is an SVG image; some e-readers will not show it.'],
    ...overrides,
  }
}

const file = (name: string, size = 1000): ExportFileOut => ({ name, size, modified_at: '2026-12-04T10:00:00Z', url: `${BASE}/exports/${name}` })

let book: ProjectOut
let pipeline: PipelineConfig
let files: ExportFileOut[]
let server: ReturnType<typeof mockApi>

function setup(overrides: Partial<ProjectOut> = {}, routes: Record<string, unknown> = {}) {
  book = project({ output_formats: ['epub', 'bilingual-epub'], cover: 'found', cover_url: `${BASE}/cover?v=found`, ...overrides })
  pipeline = config()
  files = []
  server = mockApi({
    'GET /api/projects': [summary()],
    [`GET ${BASE}`]: () => book,
    [`GET ${BASE}/pipeline`]: () => pipeline,
    [`PUT ${BASE}/pipeline`]: async (r: Request) => (pipeline = (await r.json()) as PipelineConfig),
    [`GET ${BASE}/exports`]: () => files,
    [`POST ${BASE}/exports`]: () => {
      files = [file(EPUB_NAME, 245_760), ...files]
      return jsonResponse(201, report())
    },
    [`PUT ${BASE}/cover`]: () => {
      book = { ...book, cover: 'custom', cover_url: `${BASE}/cover?v=custom` }
      return { url: `${BASE}/cover?v=custom`, media_type: 'image/jpeg', width: 1600, height: 2560 }
    },
    [`DELETE ${BASE}/cover`]: () => {
      book = { ...book, cover: 'found', cover_url: `${BASE}/cover?v=found` }
      return new Response(null, { status: 204 })
    },
    ...routes,
  })
}

async function openExport() {
  const app = renderApp('/books/three-fables/export')
  await screen.findByRole('heading', { level: 2, name: 'Export' })
  // The book's settings are loaded: the device reflects `output.ereader`.
  await waitFor(() => expect(server.calls(`GET ${BASE}/pipeline`)).toHaveLength(1))
  return app
}

const exportButton = () => screen.getByRole('button', { name: /^Export / })
const pipelinePuts = () => Promise.all(server.calls(`PUT ${BASE}/pipeline`).map((r) => r.clone().json() as Promise<PipelineConfig>))

beforeEach(() => {
  resetStores()
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
})
afterEach(() => vi.unstubAllGlobals())

describe('Export: device and e-reader options', () => {
  it('fills output.ereader from the device, and builds the chosen format', async () => {
    setup()
    const { user } = await openExport()
    const devices = screen.getByRole('radiogroup', { name: 'Reading on' })
    // `output.ereader.enabled` is on: an e-reader is chosen (Kindle unless Kobo was picked before).
    expect(within(devices).getByRole('radio', { name: /Kindle/ })).toHaveAttribute('aria-checked', 'true')
    await user.click(within(devices).getByRole('radio', { name: /Kobo/ }))
    await user.click(screen.getByRole('switch', { name: 'Add page numbers' }))
    await user.click(screen.getByRole('radio', { name: /Bilingual EPUB/ }))
    expect(exportButton()).toHaveTextContent('Export for Kobo')
    await user.click(exportButton())

    await screen.findByRole('region', { name: 'Export report' })
    const [saved] = await pipelinePuts()
    expect(saved.output.ereader).toEqual({ ...config().output.ereader, enabled: true, page_numbers: 'off' })
    expect(await server.calls(`POST ${BASE}/exports`)[0].json()).toEqual({ format: 'bilingual-epub' })
    expect(localStorage.getItem('obt.export.device')).toBe('kobo')

    // "Any reading app" turns the e-reader pass off.
    await user.click(within(devices).getByRole('radio', { name: /Any reading app/ }))
    await user.click(exportButton())
    await waitFor(() => expect(server.calls(`POST ${BASE}/exports`)).toHaveLength(2))
    expect((await pipelinePuts())[1].output.ereader).toEqual({ ...config().output.ereader, enabled: false, page_numbers: 'off' })

    // Nothing changed: the book's settings are not written again.
    await user.click(exportButton())
    await waitFor(() => expect(server.calls(`POST ${BASE}/exports`)).toHaveLength(3))
    expect(server.calls(`PUT ${BASE}/pipeline`)).toHaveLength(2)
  })

  it('checks the characters per page before exporting', async () => {
    setup()
    const { user } = await openExport()
    const cpp = screen.getByLabelText('Characters per page')
    await user.clear(cpp)
    await user.type(cpp, '200')
    expect(screen.getByText('Enter a number from 500 to 10,000.')).toBeInTheDocument()
    expect(exportButton()).toBeDisabled()
    await user.clear(cpp)
    await user.type(cpp, '2400')
    await user.click(exportButton())
    await waitFor(async () => expect((await pipelinePuts())[0]?.output.ereader.chars_per_page).toBe(2400))
  })

  it('shows staged progress while the book is written', async () => {
    let finish: (r: Response) => void = () => {}
    setup({}, { [`POST ${BASE}/exports`]: () => new Promise<Response>((resolve) => (finish = resolve)) })
    const { user } = await openExport()
    await user.click(exportButton())
    const bar = await screen.findByRole('progressbar', { name: 'Export' })
    expect(bar).toHaveAttribute('aria-valuetext', 'Writing the EPUB')
    expect(bar).toHaveTextContent('1 of 2')
    expect(exportButton()).toBeDisabled()
    await act(async () => finish(jsonResponse(201, report())))
    await screen.findByRole('region', { name: 'Export report' })
    await waitFor(() => expect(screen.queryByRole('progressbar', { name: 'Export' })).toBeNull())
  })

  it('offers only the formats the source allows', async () => {
    setup({ source_format: 'txt', output_formats: ['txt'], cover: null, cover_url: null })
    pipeline = config({ output: { ...config().output, format: 'txt' } })
    await openExport()
    const formats = screen.getByRole('radiogroup', { name: 'Format' })
    expect(
      within(formats)
        .getAllByRole('radio')
        .map((r) => r.querySelector('p')?.textContent),
    ).toEqual(['Plain text'])
    expect(screen.queryByRole('radiogroup', { name: 'Reading on' })).toBeNull()
    expect(screen.queryByRole('heading', { name: 'Cover' })).toBeNull()
    expect(exportButton()).toHaveTextContent('Export Plain text')
  })
})

describe('Export: cover', () => {
  it('uploads a chosen cover, shows it, and can remove it', async () => {
    setup()
    const { user } = await openExport()
    expect(screen.getByTestId('cover-label')).toHaveTextContent('The book’s own cover')
    const image = new File(['\x89PNG'], 'cover.png', { type: 'image/png' })
    await user.upload(screen.getByLabelText('Cover image'), image)
    await waitFor(() => expect(server.calls(`PUT ${BASE}/cover`)).toHaveLength(1))
    const form = await server.calls(`PUT ${BASE}/cover`)[0].formData()
    // (jsdom's FormData loses the file name on the way through `Request`; the browser keeps it.)
    expect((form.get('file') as Blob).size).toBe(image.size)
    expect(await screen.findByText('Your image')).toBeInTheDocument()
    expect(screen.getByTestId('cover-drop').querySelector('img')).toHaveAttribute('src', `${BASE}/cover?v=custom`)

    await user.click(screen.getByRole('button', { name: 'Remove your image' }))
    await waitFor(() => expect(server.calls(`DELETE ${BASE}/cover`)).toHaveLength(1))
    expect(await screen.findByText('The book’s own cover')).toBeInTheDocument()
  })

  it('takes a dropped image, and refuses a file that is not one', async () => {
    setup()
    await openExport()
    const zone = screen.getByTestId('cover-drop')
    fireEvent.drop(zone, { dataTransfer: { types: ['Files'], files: [new File(['x'], 'notes.txt', { type: 'text/plain' })] } })
    expect(toast.error).toHaveBeenCalledWith('That file is not a cover image', expect.anything())
    expect(server.calls(`PUT ${BASE}/cover`)).toHaveLength(0)
    fireEvent.drop(zone, { dataTransfer: { types: ['Files'], files: [new File(['x'], 'c.jpg', { type: 'image/jpeg' })] } })
    await waitFor(() => expect(server.calls(`PUT ${BASE}/cover`)).toHaveLength(1))
  })
})

describe('Export: report and earlier exports', () => {
  it('shows the report with pages, cover and warnings, and links to download and read it', async () => {
    setup()
    const { user } = await openExport()
    await user.click(exportButton())
    const card = await screen.findByRole('region', { name: 'Export report' })
    expect(card).toHaveTextContent(EPUB_NAME)
    expect(card).toHaveTextContent('Pages212')
    expect(card).toHaveTextContent('CoverYour image')
    expect(card).toHaveTextContent('Translated4 of 10')
    expect(card).toHaveTextContent('6 paragraphs keep the original text')
    expect(card).toHaveTextContent('The cover is an SVG image; some e-readers will not show it.')
    expect(within(card).getByRole('link', { name: /Download/ })).toHaveAttribute('href', `${BASE}/exports/${EPUB_NAME}?download=1`)
    expect(within(card).getByRole('link', { name: 'Open in reader' })).toHaveAttribute('href', `/books/three-fables/preview?export=${EPUB_NAME}`)
    // The new file is in the list.
    const list = screen.getByRole('list', { name: 'Earlier exports' })
    expect(within(list).getByText(EPUB_NAME)).toBeInTheDocument()
  })

  it('lists earlier exports with download and open in reader', async () => {
    setup({ source_format: 'docx', output_formats: ['docx', 'epub'] })
    const docx = 'three-fables.pt-BR.docx'
    files = [file(EPUB_NAME), file(docx)]
    const app = await openExport()
    const list = await screen.findByRole('list', { name: 'Earlier exports' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(2)
    expect(within(list).getByRole('link', { name: `Download ${docx}` })).toHaveAttribute('href', `${BASE}/exports/${docx}?download=1`)
    // A Word document cannot be shown in the reader.
    expect(within(list).queryByRole('link', { name: `Open ${docx} in the reader` })).toBeNull()
    await app.user.click(within(list).getByRole('link', { name: `Open ${EPUB_NAME} in the reader` }))
    await waitFor(() => expect(app.router.state.location.pathname).toBe('/books/three-fables/preview'))
    expect(app.router.state.location.search).toBe(`?export=${EPUB_NAME}`)
  })

  it('encodes names with spaces and accents in the download and reader links', async () => {
    const name = 'Três Fábulas de Esopo - Esopo.bilingual.epub'
    // The server gives the URL already encoded.
    const url = `${BASE}/exports/Tr%C3%AAs%20F%C3%A1bulas%20de%20Esopo%20-%20Esopo.bilingual.epub`
    setup({}, { [`POST ${BASE}/exports`]: () => jsonResponse(201, report({ name, url, format: 'bilingual-epub' })) })
    files = [{ ...file(name), url }]
    const { user, router } = await openExport()
    const list = await screen.findByRole('list', { name: 'Earlier exports' })
    const download = within(list).getByRole('link', { name: `Download ${name}` })
    expect(download).toHaveAttribute('href', `${url}?download=1`)
    expect(download).toHaveAttribute('download', name)

    await user.click(exportButton())
    const card = await screen.findByRole('region', { name: 'Export report' })
    expect(within(card).getByRole('link', { name: /Download/ })).toHaveAttribute('href', `${url}?download=1`)
    const reader = `/books/three-fables/preview?export=${encodeURIComponent(name)}`
    expect(reader).toContain('?export=Tr%C3%AAs%20F%C3%A1bulas%20de%20Esopo%20-%20Esopo.bilingual.epub')
    expect(within(card).getByRole('link', { name: 'Open in reader' })).toHaveAttribute('href', reader)
    await user.click(within(list).getByRole('link', { name: `Open ${name} in the reader` }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/books/three-fables/preview'))
    expect(new URLSearchParams(router.state.location.search).get('export')).toBe(name)
  })

  it('says when nothing was exported yet', async () => {
    setup()
    await openExport()
    expect(await screen.findByText('Nothing exported yet.')).toBeInTheDocument()
  })
})

describe('ereaderFor', () => {
  const current = config().output.ereader
  it('maps a device to output.ereader', () => {
    expect(ereaderFor('generic', current, false, 900)).toEqual({ ...current, enabled: false })
    expect(ereaderFor('kindle', { ...current, enabled: false }, true, 2000)).toEqual({
      ...current,
      enabled: true,
      page_numbers: 'synthetic',
      chars_per_page: 2000,
    })
    expect(ereaderFor('kobo', current, false, 1850)).toEqual({ ...current, page_numbers: 'off' })
  })

  it('reads the device back from output.ereader', () => {
    expect(deviceOf({ ...current, enabled: false })).toBe('generic')
    expect(deviceOf(current)).toBe('kindle')
    localStorage.setItem('obt.export.device', 'kobo')
    expect(deviceOf(current)).toBe('kobo')
  })
})
