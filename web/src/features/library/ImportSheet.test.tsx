import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { jsonResponse, project } from '@/lib/testing/fixtures'
import { MockXhr } from '@/lib/testing/mockXhr'
import { settingsOut } from '@/lib/testing/settings'
import { useLibrary } from '@/stores/library'
import { useUi } from '@/stores/ui'

const epub = () => new File(['PK\u0003\u0004'], 'Three Fables.epub', { type: 'application/epub+zip' })

beforeEach(() => {
  resetStores()
  MockXhr.reset()
  vi.stubGlobal('XMLHttpRequest', MockXhr)
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
  vi.stubGlobal('navigator', { ...navigator, language: 'de' })
  serve()
})

function serve(routes: Record<string, unknown> = {}) {
  return mockApi({
    'GET /api/projects': [],
    'GET /api/presets': [
      { name: 'fast', config: {} },
      { name: 'quality', config: {} },
    ],
    'GET /api/projects/three-fables': project(),
    'GET /api/settings': settingsOut(),
    ...routes,
  })
}
afterEach(() => vi.unstubAllGlobals())

async function openSheet(file = epub()) {
  const app = renderApp('/')
  await screen.findByText('No books here yet')
  act(() => useUi.getState().set({ importFile: file }))
  const dialog = await screen.findByRole('dialog', { name: 'Add a book' })
  return { ...app, dialog }
}

describe('Import sheet', () => {
  it('opens for a book dropped anywhere in the window, but not for an image', async () => {
    renderApp('/')
    await screen.findByText('No books here yet')
    const dropped = (file: File) => {
      const dataTransfer = { types: ['Files'], files: [file], items: [{ type: file.type }] }
      fireEvent.dragEnter(window, { dataTransfer })
      fireEvent.drop(window, { dataTransfer })
    }
    dropped(new File(['x'], 'cover.png', { type: 'image/png' }))
    expect(useUi.getState().importFile).toBeNull()
    dropped(epub())
    expect(await screen.findByRole('dialog', { name: 'Add a book' })).toHaveTextContent('Three Fables.epub')
  })

  it('opens for a file picked with "Add book"', async () => {
    const { user } = renderApp('/')
    await screen.findByText('No books here yet')
    await user.upload(screen.getByLabelText('Book file'), epub())
    expect(await screen.findByRole('dialog', { name: 'Add a book' })).toBeInTheDocument()
  })

  it('uploads with progress, adds the book to the library and opens it', async () => {
    const { dialog, user, router } = await openSheet()
    // The target defaults to the browser's language; the preset to the quick one.
    expect(within(dialog).getByRole('combobox', { name: 'Translate into' })).toHaveTextContent('German')
    expect(within(dialog).getByRole('radio', { name: /Quick/ })).toHaveAttribute('aria-checked', 'true')
    await user.click(within(dialog).getByRole('radio', { name: /Careful/ }))
    await user.click(within(dialog).getByRole('button', { name: 'Add to library' }))

    const xhr = MockXhr.last
    const form = xhr.body as FormData
    expect(form.get('target_language')).toBe('de')
    expect(form.get('preset')).toBe('quality')
    expect(form.has('source_language')).toBe(false)
    act(() => xhr.progress(30, 100))
    expect(within(dialog).getByRole('progressbar', { name: 'Upload' })).toHaveAttribute('aria-valuenow', '30')
    expect(within(dialog).getByRole('button', { name: 'Add to library' })).toBeDisabled()
    act(() => xhr.progress(100, 100))
    expect(within(dialog).getByText('Reading the book…')).toBeInTheDocument()

    act(() => xhr.respond(201, project()))
    await waitFor(() => expect(router.state.location.pathname).toBe('/books/three-fables'))
    expect(useLibrary.getState().books.map((b) => b.slug)).toEqual(['three-fables'])
    expect(localStorage.getItem('obt.import.targetLanguage')).toBe('de')
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Add a book' })).not.toBeInTheDocument())
  })

  it('starts from the default target language and preset of the settings', async () => {
    localStorage.setItem('obt.import.targetLanguage', 'it')
    serve({ 'GET /api/settings': settingsOut({ default_target_language: 'fr', default_preset: 'quality' }) })
    const { dialog, user } = await openSheet()
    await waitFor(() => expect(within(dialog).getByRole('combobox', { name: 'Translate into' })).toHaveTextContent('French'))
    expect(within(dialog).getByRole('radio', { name: /Careful/ })).toHaveAttribute('aria-checked', 'true')
    await user.click(within(dialog).getByRole('radio', { name: /Quick/ }))
    await user.click(within(dialog).getByRole('button', { name: 'Add to library' }))
    const form = MockXhr.last.body as FormData
    expect(form.get('target_language')).toBe('fr')
    expect(form.get('preset')).toBe('fast')
  })

  it('falls back to the last target language used when the settings name none', async () => {
    localStorage.setItem('obt.import.targetLanguage', 'it')
    const { dialog } = await openSheet()
    expect(within(dialog).getByRole('combobox', { name: 'Translate into' })).toHaveTextContent('Italian')
    expect(within(dialog).getByRole('radio', { name: /Quick/ })).toHaveAttribute('aria-checked', 'true')
  })

  it('sends the source language when one is chosen', async () => {
    const { dialog, user } = await openSheet()
    await user.click(within(dialog).getByRole('combobox', { name: 'Written in' }))
    const options = await screen.findAllByRole('option')
    await user.click(options.find((o) => o.textContent === 'Englishen')!)
    await user.click(within(dialog).getByRole('button', { name: 'Add to library' }))
    expect((MockXhr.last.body as FormData).get('source_language')).toBe('en')
  })

  it("shows the server's message and hint in the sheet, and can try again", async () => {
    const { dialog, user } = await openSheet()
    await user.click(within(dialog).getByRole('button', { name: 'Add to library' }))
    act(() => MockXhr.last.respond(422, { error: { code: 'invalid_book', message: 'The book is encrypted.', hint: 'Remove the DRM first.' } }))
    const alert = await within(dialog).findByRole('alert')
    expect(alert).toHaveTextContent('The book is encrypted.')
    expect(alert).toHaveTextContent('Remove the DRM first.')
    expect(toast.error).not.toHaveBeenCalled()
    await user.click(within(dialog).getByRole('button', { name: 'Try again' }))
    expect(MockXhr.instances).toHaveLength(2)
  })

  it('offers to install a missing add-on in one click, never a command', async () => {
    const server = serve({
      'GET /api/system/addons': {
        can_install: true,
        can_restart: true,
        addons: [
          { name: 'embed', installed: false, size: 155 * 1024 * 1024 },
          { name: 'pdf', installed: false, size: 1024 * 1024 * 1024 },
        ],
      },
      'POST /api/system/addons/pdf/install': () => jsonResponse(202, { status: 'restarting' }),
    })
    const pdf = new File(['%PDF-1.4'], 'Scan.pdf', { type: 'application/pdf' })
    const { dialog, user } = await openSheet(pdf)
    await user.click(within(dialog).getByRole('button', { name: 'Add to library' }))
    act(() => MockXhr.last.respond(415, { error: { code: 'missing_extra', message: 'OBT_PDF_READER=docling needs the PDF add-on.', addon: 'pdf' } }))
    const alert = await within(dialog).findByRole('alert')
    expect(await within(alert).findByText('About 1.0 GB. The app closes, installs it and opens again.')).toBeInTheDocument()
    expect(alert).not.toHaveTextContent(/uv tool|pip install/)

    await user.click(within(alert).getByRole('button', { name: 'Install add-on' }))
    expect(await screen.findByRole('heading', { name: 'Installing the PDF add-on…' })).toBeInTheDocument()
    expect(server.calls('POST /api/system/addons/pdf/install')).toHaveLength(1)
  })

  it('warns that complex PDFs are still in development, only for a PDF', async () => {
    const { dialog } = await openSheet(new File(['%PDF-1.4'], 'Report.pdf', { type: 'application/pdf' }))
    expect(within(dialog).getByRole('status')).toHaveTextContent(/complex PDFs is still in development/)
    act(() => useUi.getState().set({ importFile: epub() }))
    const again = await screen.findByRole('dialog', { name: 'Add a book' })
    await waitFor(() => expect(again).toHaveTextContent('Three Fables.epub'))
    expect(within(again).queryByText(/complex PDFs/)).not.toBeInTheDocument()
  })

  it('warns about a file that does not look like a book', async () => {
    const { dialog } = await openSheet(new File(['x'], 'notes.odt'))
    expect(within(dialog).getByText(/does not look like a book file/)).toBeInTheDocument()
  })

  it('closes with Cancel without uploading', async () => {
    const { dialog, user } = await openSheet()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(useUi.getState().importFile).toBeNull()
    expect(MockXhr.instances).toHaveLength(0)
  })
})
