import { screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { jsonResponse, project, summary } from '@/lib/testing/fixtures'
import { useLibrary } from '@/stores/library'

beforeEach(() => resetStores())
afterEach(() => vi.unstubAllGlobals())

describe('Book screens', () => {
  it.each([
    ['/books/three-fables', 'Translate', 'E13-5'],
    ['/books/three-fables/review', 'Review', 'E13-6'],
    ['/books/three-fables/preview', 'Preview', 'E13-7'],
    ['/books/three-fables/export', 'Export', 'E13-8'],
  ])('%s loads the book and shows its screen', async (path, title, story) => {
    mockApi({ 'GET /api/projects': [summary()], 'GET /api/projects/three-fables': project() })
    renderApp(path)
    expect(await screen.findByRole('heading', { level: 1, name: title })).toBeInTheDocument()
    expect(document.querySelector(`[data-placeholder="${story}"]`)).not.toBeNull()
  })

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
