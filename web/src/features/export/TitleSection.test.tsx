import { act, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { BookMetadataIn, BookMetadataOut, ProjectOut } from '@/lib/api/types'
import { useLocale } from '@/i18n'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { config, jsonResponse, project, summary } from '@/lib/testing/fixtures'
import { exportExtension } from './fileName'

const BASE = '/api/projects/three-fables'

const ORIGINAL: BookMetadataOut = {
  language: 'pt-BR',
  title: 'Three Fables',
  authors: ['Aesop'],
  origin: null,
  updated_at: null,
  file_stem: 'Three Fables - Aesop',
}

const SUGGESTED: BookMetadataOut = {
  language: 'pt-BR',
  title: 'Três Fábulas de Esopo',
  authors: ['Esopo'],
  origin: 'engine',
  updated_at: '2026-12-05T10:00:00Z',
  file_stem: 'Três Fábulas de Esopo - Esopo',
}

const stemOf = (title: string, authors: string[]) => (authors.length > 0 ? `${title} - ${authors.join(', ')}` : title)

let book: ProjectOut
let server: ReturnType<typeof mockApi>

function setup(metadata: BookMetadataOut, routes: Record<string, unknown> = {}) {
  book = project({ output_formats: ['epub', 'bilingual-epub'], metadata })
  const withMetadata = (m: BookMetadataOut) => {
    book = { ...book, metadata: m }
    return m
  }
  server = mockApi({
    'GET /api/projects': [summary()],
    [`GET ${BASE}`]: () => book,
    [`GET ${BASE}/pipeline`]: config(),
    [`GET ${BASE}/exports`]: [],
    [`PUT ${BASE}/metadata`]: async (r: Request) => {
      const body = (await r.json()) as BookMetadataIn
      return withMetadata({ ...book.metadata, ...body, origin: 'user', file_stem: stemOf(body.title, body.authors) })
    },
    [`POST ${BASE}/metadata/suggest`]: async (r: Request) => {
      const body = (await r.json()) as { replace_edit: boolean }
      if (book.metadata.origin === 'user' && !body.replace_edit)
        return jsonResponse(409, { error: { code: 'metadata_edited', message: 'The title was edited; replace it?' } })
      return withMetadata(SUGGESTED)
    },
    [`DELETE ${BASE}/metadata`]: () => {
      withMetadata(ORIGINAL)
      return new Response(null, { status: 204 })
    },
    ...routes,
  })
}

async function openExport() {
  const app = renderApp('/books/three-fables/export')
  await screen.findByRole('heading', { level: 2, name: 'Export' })
  await waitFor(() => expect(server.calls(`GET ${BASE}/pipeline`)).toHaveLength(1))
  return app
}

const card = () => screen.getByTestId('title-card')
const suggestions = () => Promise.all(server.calls(`POST ${BASE}/metadata/suggest`).map((r) => r.clone().json()))

beforeEach(() => {
  resetStores()
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
})
afterEach(() => vi.unstubAllGlobals())

describe('Export: title and author', () => {
  it('shows the original title, and the file name for the chosen format', async () => {
    setup(ORIGINAL)
    const { user } = await openExport()
    expect(screen.getByRole('heading', { name: 'Title and author in Brazilian Portuguese' })).toBeInTheDocument()
    expect(screen.getByTestId('metadata-title')).toHaveTextContent('Three Fables')
    expect(screen.getByTestId('metadata-authors')).toHaveTextContent('Aesop')
    expect(screen.getByTestId('metadata-origin')).toHaveTextContent('Original title')
    expect(screen.getByTestId('metadata-file-name')).toHaveTextContent('Files are named “Three Fables - Aesop.epub”')
    // Nothing stored: nothing to go back from.
    expect(within(card()).queryByRole('button', { name: /Use the original/ })).toBeNull()

    await user.click(screen.getByRole('radio', { name: /Bilingual EPUB/ }))
    expect(screen.getByTestId('metadata-file-name')).toHaveTextContent('Files are named “Three Fables - Aesop.bilingual.epub”')
  })

  it('follows the interface language', async () => {
    setup(SUGGESTED)
    const { user } = await openExport()
    act(() => useLocale.setState({ locale: 'pt' }))
    expect(screen.getByTestId('metadata-origin')).toHaveTextContent('Sugerido pelo mecanismo')
    expect(screen.getByTestId('metadata-file-name')).toHaveTextContent('Os arquivos se chamam “Três Fábulas de Esopo - Esopo.epub”')
    await user.click(within(card()).getByRole('button', { name: 'Editar' }))
    const form = screen.getByRole('form', { name: 'Editar o título e os autores' })
    expect(within(form).getByLabelText('Título')).toHaveValue('Três Fábulas de Esopo')
    expect(within(form).getByRole('textbox', { name: 'Autor 1' })).toHaveValue('Esopo')

    act(() => useLocale.setState({ locale: 'es' }))
    expect(within(form).getByRole('button', { name: 'Quitar autor 1' })).toBeInTheDocument()
    expect(within(form).getByRole('button', { name: 'Añadir autor' })).toBeInTheDocument()
  })

  it('names the origin of a suggested and of an edited title', async () => {
    setup(SUGGESTED)
    const first = await openExport()
    expect(screen.getByTestId('metadata-origin')).toHaveTextContent('Suggested by the engine')
    expect(screen.getByTestId('metadata-file-name')).toHaveTextContent('Files are named “Três Fábulas de Esopo - Esopo.epub”')
    expect(within(card()).getByRole('button', { name: /Use the original/ })).toBeInTheDocument()
    first.unmount()

    setup({ ...SUGGESTED, origin: 'user', authors: [] })
    await openExport()
    expect(screen.getByTestId('metadata-origin')).toHaveTextContent('Edited by you')
    expect(screen.getByTestId('metadata-authors')).toHaveTextContent('No author')
  })

  it('edits the title and the authors, and saves them', async () => {
    setup(SUGGESTED)
    const { user } = await openExport()
    await user.click(within(card()).getByRole('button', { name: /Edit/ }))
    const title = screen.getByLabelText('Title')
    await user.clear(title)
    expect(screen.getByText('Enter a title.')).toBeInTheDocument()
    expect(within(card()).getByRole('button', { name: 'Save' })).toBeDisabled()
    await user.type(title, '  Fábulas  ')
    await user.click(screen.getByRole('button', { name: 'Add author' }))
    await user.type(screen.getByLabelText('Author 2'), 'Monteiro Lobato')
    await user.click(screen.getByRole('button', { name: 'Add author' }))
    await user.click(screen.getByRole('button', { name: 'Remove author 1' }))
    expect(screen.getByLabelText('Author 1')).toHaveValue('Monteiro Lobato')
    await user.click(within(card()).getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(screen.getByTestId('metadata-title')).toHaveTextContent('Fábulas'))
    // Trimmed, and the blank author dropped.
    expect(await server.calls(`PUT ${BASE}/metadata`)[0].json()).toEqual({ title: 'Fábulas', authors: ['Monteiro Lobato'] })
    expect(screen.getByTestId('metadata-origin')).toHaveTextContent('Edited by you')
    expect(screen.getByTestId('metadata-file-name')).toHaveTextContent('Files are named “Fábulas - Monteiro Lobato.epub”')
    // The book was fetched again.
    expect(server.calls(`GET ${BASE}`).length).toBeGreaterThanOrEqual(2)
  })

  it('cancels an edit without saving', async () => {
    setup(SUGGESTED)
    const { user } = await openExport()
    await user.click(within(card()).getByRole('button', { name: /Edit/ }))
    await user.type(screen.getByLabelText('Title'), ' (draft)')
    await user.click(within(card()).getByRole('button', { name: 'Cancel' }))
    expect(screen.getByTestId('metadata-title')).toHaveTextContent('Três Fábulas de Esopo')
    expect(server.calls(`PUT ${BASE}/metadata`)).toHaveLength(0)
  })

  it('asks the engine for a title', async () => {
    setup(ORIGINAL)
    const { user } = await openExport()
    await user.click(within(card()).getByRole('button', { name: /Suggest with engine/ }))
    await waitFor(() => expect(screen.getByTestId('metadata-title')).toHaveTextContent('Três Fábulas de Esopo'))
    expect(await suggestions()).toEqual([{ replace_edit: false }])
    expect(screen.getByTestId('metadata-origin')).toHaveTextContent('Suggested by the engine')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('asks before replacing an edit with a suggestion', async () => {
    setup({ ...SUGGESTED, title: 'Minhas Fábulas', origin: 'user', file_stem: 'Minhas Fábulas - Esopo' })
    const { user } = await openExport()
    await user.click(within(card()).getByRole('button', { name: /Suggest with engine/ }))
    const dialog = await screen.findByRole('dialog', { name: 'Replace your edit?' })
    expect(toast.error).not.toHaveBeenCalled()

    // Keep the edit: nothing else is asked.
    await user.click(within(dialog).getByRole('button', { name: 'Keep my edit' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(await suggestions()).toEqual([{ replace_edit: false }])
    expect(screen.getByTestId('metadata-title')).toHaveTextContent('Minhas Fábulas')

    // Replace it.
    await user.click(within(card()).getByRole('button', { name: /Suggest with engine/ }))
    await user.click(within(await screen.findByRole('dialog', { name: 'Replace your edit?' })).getByRole('button', { name: 'Replace' }))
    await waitFor(() => expect(screen.getByTestId('metadata-title')).toHaveTextContent('Três Fábulas de Esopo'))
    expect(await suggestions()).toEqual([{ replace_edit: false }, { replace_edit: false }, { replace_edit: true }])
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('goes back to the original title', async () => {
    setup(SUGGESTED)
    const { user } = await openExport()
    await user.click(within(card()).getByRole('button', { name: /Use the original/ }))
    await waitFor(() => expect(screen.getByTestId('metadata-origin')).toHaveTextContent('Original title'))
    expect(server.calls(`DELETE ${BASE}/metadata`)).toHaveLength(1)
    expect(screen.getByTestId('metadata-title')).toHaveTextContent('Three Fables')
    expect(within(card()).queryByRole('button', { name: /Use the original/ })).toBeNull()
  })

  it('shows why a suggestion failed', async () => {
    setup(ORIGINAL, {
      [`POST ${BASE}/metadata/suggest`]: jsonResponse(502, {
        error: { code: 'suggestion_failed', message: 'the engine did not suggest a title', hint: 'Try again later.' },
      }),
    })
    const { user } = await openExport()
    await user.click(within(card()).getByRole('button', { name: /Suggest with engine/ }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('the engine did not suggest a title', { description: 'Try again later.' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByTestId('metadata-title')).toHaveTextContent('Three Fables')
    expect(within(card()).getByRole('button', { name: /Suggest with engine/ })).toBeEnabled()
  })

  it('shows why a save failed, and keeps the form', async () => {
    setup(ORIGINAL, {
      [`PUT ${BASE}/metadata`]: jsonResponse(409, { error: { code: 'job_running', message: 'a job is running' } }),
    })
    const { user } = await openExport()
    await user.click(within(card()).getByRole('button', { name: /Edit/ }))
    await user.click(within(card()).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('a job is running', undefined))
    expect(screen.getByLabelText('Title')).toHaveValue('Three Fables')
  })
})

describe('exportExtension', () => {
  it('ends a bilingual EPUB with .bilingual.epub', () => {
    expect(exportExtension('epub')).toBe('.epub')
    expect(exportExtension('bilingual-epub')).toBe('.bilingual.epub')
    expect(exportExtension('docx')).toBe('.docx')
    expect(exportExtension('md')).toBe('.md')
    expect(exportExtension('txt')).toBe('.txt')
  })
})
