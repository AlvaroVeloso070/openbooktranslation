import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { counts, job, jsonResponse, project, summary } from '@/lib/testing/fixtures'
import { useLocale } from '@/i18n'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'

const books = [
  summary({ slug: 'zebra', title: 'Aesop Tales', authors: ['Ann Lee'], updated_at: '2026-12-04T08:00:00Z', chapters: 0 }),
  summary({
    slug: 'moby',
    title: 'Moby Dick',
    authors: ['Herman Melville'],
    source_format: 'docx',
    progress: counts({ done: 4, pending: 6 }),
    latest_job: job({ status: 'running' }),
    updated_at: '2026-12-04T11:00:00Z',
    chapters: 12,
  }),
  summary({
    slug: 'anna',
    title: 'Anna Karenina',
    authors: ['Leo Tolstoy'],
    progress: counts({ done: 10, pending: 0 }),
    latest_job: job({ status: 'completed' }),
    updated_at: '2026-12-04T10:00:00Z',
    cover_url: '/api/projects/anna/cover?v=1',
  }),
]

const cards = () => within(screen.getByRole('list', { name: 'Books' })).getAllByRole('listitem')
const titles = () => cards().map((c) => c.querySelector('p.font-book')?.textContent)
/** Wait for the library to show its books. */
const loaded = () => screen.findByRole('list', { name: 'Books' })

beforeEach(() => {
  resetStores()
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
})
afterEach(() => vi.unstubAllGlobals())

describe('Library', () => {
  it('shows a card per book with languages, format, chapters, progress and status', async () => {
    mockApi({ 'GET /api/projects': books, 'GET /api/health': { status: 'ok', version: '1.2.3', engine_override: null } })
    renderApp('/')
    await loaded()
    expect(screen.getByText('3 books')).toBeInTheDocument()
    await waitFor(() => expect(titles()).toEqual(['Moby Dick', 'Anna Karenina', 'Aesop Tales']))

    const moby = screen.getByRole('link', { name: /^Moby Dick.*Translating,\s*40%$/ })
    expect(within(moby).getByText('Word · 12 chapters')).toBeInTheDocument()
    expect(within(moby).getByText('EN → PT-BR')).toBeInTheDocument()
    expect(within(moby).getByText('40%')).toBeInTheDocument()

    // No chapter label for a book without chapters, and a generated cover without cover_url.
    const zebra = screen.getByRole('link', { name: /^Aesop Tales.*Not started$/ })
    expect(within(zebra).getByText('EPUB')).toBeInTheDocument()
    expect(within(zebra).getByText('Not started')).toBeInTheDocument()
    expect(zebra.querySelector('[data-cover]')).toHaveAttribute('data-cover', 'generated')

    const anna = screen.getByRole('link', { name: /^Anna Karenina.*Translated,\s*100%$/ })
    expect(anna.querySelector('img')).toHaveAttribute('src', '/api/projects/anna/cover?v=1')
    // A cover that fails to load falls back to the generated one.
    fireEvent.error(anna.querySelector('img')!)
    expect(anna.querySelector('[data-cover]')).toHaveAttribute('data-cover', 'generated')
    expect(moby).toHaveAttribute('href', '/books/moby')
  })

  it('shows the title and authors in the target language, and finds a book by its original title', async () => {
    const russian = summary({
      slug: 'crime',
      title: 'Преступление и наказание',
      authors: ['Фёдор Достоевский'],
      translated_title: 'Crime e Castigo',
      translated_authors: ['Fiódor Dostoiévski'],
      updated_at: '2026-12-04T12:00:00Z',
    })
    mockApi({ 'GET /api/projects': [russian, ...books] })
    const { user } = renderApp('/')
    await loaded()
    await waitFor(() => expect(titles()[0]).toBe('Crime e Castigo'))
    const card = screen.getByRole('link', { name: /^Crime e Castigo/ })
    expect(within(card).getByText('Fiódor Dostoiévski', { selector: 'p' })).toBeInTheDocument()
    expect(card).not.toHaveTextContent('Преступление')
    expect(card.querySelector('[data-cover]')).toHaveTextContent('Crime e Castigo')

    await user.type(screen.getByRole('searchbox', { name: 'Search titles and authors' }), 'преступление')
    await waitFor(() => expect(titles()).toEqual(['Crime e Castigo']))
    await user.clear(screen.getByRole('searchbox'))
    await user.type(screen.getByRole('searchbox'), 'dostoiévski')
    await waitFor(() => expect(titles()).toEqual(['Crime e Castigo']))
  })

  it('searches, filters and sorts', async () => {
    mockApi({ 'GET /api/projects': books })
    const { user } = renderApp('/')
    await loaded()

    await user.type(screen.getByRole('searchbox', { name: 'Search titles and authors' }), 'tolstoy')
    await waitFor(() => expect(titles()).toEqual(['Anna Karenina']))
    await user.clear(screen.getByRole('searchbox'))
    await user.type(screen.getByRole('searchbox'), 'nothing like it')
    expect(screen.getByText('No book matches “nothing like it”')).toBeInTheDocument()
    await user.clear(screen.getByRole('searchbox'))

    await user.click(screen.getByRole('radio', { name: 'In progress' }))
    await waitFor(() => expect(titles()).toEqual(['Moby Dick']))
    await user.click(screen.getByRole('radio', { name: 'Not started' }))
    await waitFor(() => expect(titles()).toEqual(['Aesop Tales']))
    await user.click(screen.getByRole('radio', { name: 'All' }))

    await user.click(screen.getByRole('button', { name: 'Sort' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'Title' }))
    await waitFor(() => expect(titles()).toEqual(['Aesop Tales', 'Anna Karenina', 'Moby Dick']))
    await user.click(screen.getByRole('button', { name: 'Sort' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'Progress' }))
    await waitFor(() => expect(titles()).toEqual(['Anna Karenina', 'Moby Dick', 'Aesop Tales']))
  })

  it('switches to the list view and remembers it', async () => {
    mockApi({ 'GET /api/projects': books })
    const { user } = renderApp('/')
    await loaded()
    await user.click(screen.getByRole('radio', { name: 'List' }))
    expect(screen.getByText('Languages')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /^Moby Dick.*Translating,\s*40%/ })).toHaveTextContent('12 chapters')
    expect(localStorage.getItem('obt.library.view')).toBe('list')
  })

  it('deletes a book from the context menu after confirmation', async () => {
    const server = mockApi({
      'GET /api/projects': books,
      'DELETE /api/projects/zebra': () => new Response(null, { status: 204 }),
    })
    const { user } = renderApp('/')
    const zebra = await screen.findByRole('link', { name: /^Aesop Tales.*Not started$/ })
    fireEvent.contextMenu(zebra)
    await user.click(await screen.findByRole('menuitem', { name: 'Delete…' }))
    const dialog = await screen.findByRole('dialog', { name: 'Delete “Aesop Tales”?' })
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(server.calls('DELETE /api/projects/zebra')).toHaveLength(0)

    fireEvent.contextMenu(zebra)
    await user.click(await screen.findByRole('menuitem', { name: 'Delete…' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(screen.queryByText('Aesop Tales')).not.toBeInTheDocument())
    expect(server.calls('DELETE /api/projects/zebra')).toHaveLength(1)
  })

  it('keeps a book the server refuses to delete, and shows why', async () => {
    mockApi({
      'GET /api/projects': books,
      'DELETE /api/projects/moby': () => jsonResponse(409, { error: { code: 'job_running', message: 'A job is running for this book.' } }),
    })
    const { user } = renderApp('/')
    fireEvent.contextMenu(await screen.findByRole('link', { name: /^Moby Dick.*Translating,\s*40%$/ }))
    await user.click(await screen.findByRole('menuitem', { name: 'Delete…' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('A job is running for this book.', undefined))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getAllByText('Moby Dick').length).toBeGreaterThan(0)
  })

  it('opens a book from the context menu', async () => {
    mockApi({ 'GET /api/projects': books, 'GET /api/projects/anna': project({ slug: 'anna', title: 'Anna Karenina' }) })
    const { user, router } = renderApp('/')
    fireEvent.contextMenu(await screen.findByRole('link', { name: /^Anna Karenina.*Translated,\s*100%$/ }))
    await user.click(await screen.findByRole('menuitem', { name: 'Export…' }))
    expect(router.state.location.pathname).toBe('/books/anna/export')
  })

  it('invites to add a book when the library is empty', async () => {
    mockApi({ 'GET /api/projects': [] })
    renderApp('/')
    expect(await screen.findByText('No books here yet')).toBeInTheDocument()
  })

  it('offers to try again when the server cannot be reached', async () => {
    let fail = true
    mockApi({
      'GET /api/projects': () => (fail ? jsonResponse(500, { error: { code: 'internal_error', message: 'Something broke.' } }) : books),
    })
    const { user } = renderApp('/')
    expect(await screen.findByText('The library could not be loaded')).toBeInTheDocument()
    expect(screen.getByText('Something broke.')).toBeInTheDocument()
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await loaded()).toBeInTheDocument()
  })

  it('speaks Portuguese and Spanish, and follows a change of language', async () => {
    useLocale.setState({ locale: 'pt' })
    mockApi({ 'GET /api/projects': books })
    const { user } = renderApp('/')
    expect(await screen.findByRole('list', { name: 'Livros' })).toBeInTheDocument()
    expect(screen.getByText('3 livros')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Em andamento' })).toBeInTheDocument()
    expect(screen.getByPlaceholderText('Buscar títulos e autores')).toBeInTheDocument()
    expect(screen.getByText(/· 12 capítulos$/)).toBeInTheDocument()

    await user.type(screen.getByRole('searchbox'), 'nothing like it')
    expect(screen.getByText('Nenhum livro corresponde a “nothing like it”')).toBeInTheDocument()

    act(() => useLocale.setState({ locale: 'es' }))
    expect(screen.getByText('Ningún libro coincide con “nothing like it”')).toBeInTheDocument()
    expect(screen.getByText('3 libros')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Añadir libro/ })).toBeInTheDocument()
  })

  it('refreshes while a book is being translated', async () => {
    const server = mockApi({ 'GET /api/projects': books })
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      renderApp('/')
      await loaded()
      const before = server.calls('GET /api/projects').length
      await vi.advanceTimersByTimeAsync(5000)
      expect(server.calls('GET /api/projects').length).toBeGreaterThan(before)
    } finally {
      vi.useRealTimers()
    }
  })
})
