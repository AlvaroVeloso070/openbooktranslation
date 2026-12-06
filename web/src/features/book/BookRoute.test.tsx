import { screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useLocale } from '@/i18n'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { jsonResponse, project, summary } from '@/lib/testing/fixtures'
import { useLibrary } from '@/stores/library'

beforeEach(() => resetStores())
afterEach(() => vi.unstubAllGlobals())

describe('Book screens', () => {
  it('updates the library entry with the details it loaded', async () => {
    useLibrary.setState({ books: [summary({ title: 'Old title' })], status: 'ready' })
    mockApi({
      // The list never answers here, so only the details update the entry.
      'GET /api/projects': () => new Promise(() => {}),
      'GET /api/projects/three-fables': project({ title: 'Three Fables' }),
    })
    renderApp('/books/three-fables')
    await screen.findByRole('heading', { level: 1, name: 'Translate' })
    expect(useLibrary.getState().books[0].title).toBe('Three Fables')
  })

  it('says so when the book is not in the library', async () => {
    mockApi({
      'GET /api/projects': [],
      'GET /api/projects/gone': () => jsonResponse(404, { error: { code: 'project_not_found', message: 'no project gone' } }),
    })
    renderApp('/books/gone')
    expect(await screen.findByRole('heading', { name: 'This book is not in your library' })).toBeInTheDocument()
  })

  it('says so in Spanish', async () => {
    useLocale.setState({ locale: 'es' })
    mockApi({
      'GET /api/projects': [],
      'GET /api/projects/gone': () => jsonResponse(404, { error: { code: 'project_not_found', message: 'no project gone' } }),
    })
    renderApp('/books/gone')
    expect(await screen.findByRole('heading', { name: 'Este libro no está en tu biblioteca' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Volver a la biblioteca' })).toHaveAttribute('href', '/')
  })

  it('shows other errors with their message', async () => {
    mockApi({
      'GET /api/projects': [],
      'GET /api/projects/broken': () => jsonResponse(500, { error: { code: 'internal_error', message: 'The database is locked.' } }),
    })
    renderApp('/books/broken')
    expect(await screen.findByRole('heading', { name: 'The book could not be opened' })).toBeInTheDocument()
    expect(screen.getByText(/The database is locked\./)).toBeInTheDocument()
  })
})
