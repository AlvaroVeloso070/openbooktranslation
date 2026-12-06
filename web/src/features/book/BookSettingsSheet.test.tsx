import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useLocale } from '@/i18n'
import type { GlossaryEntry, PipelineConfig } from '@/lib/api/types'
import { mockApi, renderApp, resetStores } from '@/lib/testing/app'
import { config, jsonResponse, project, summary } from '@/lib/testing/fixtures'
import { MockEventSource } from '@/lib/testing/mockEventSource'
import { settingsOut } from '@/lib/testing/settings'

const BASE = '/api/projects/three-fables'

const GLOSSARY: GlossaryEntry[] = [
  { term: 'Fox', translation: 'Raposa', note: '', kind: 'name', source: 'analyze' },
  { term: 'grapes', translation: 'uvas', note: 'fruit', kind: null, source: 'user' },
]

const quality = config({
  engine: { id: 'claude-subscription', model: 'claude-opus-5-5', effort: 'high', concurrency: 1 },
  stages: {
    ...config().stages,
    analyze: { ...config().stages.analyze, enabled: true },
    review: { ...config().stages.review, enabled: true, llm_pass: true },
  },
})

function api(overrides: Record<string, unknown> = {}) {
  return mockApi({
    'GET /api/projects': [summary()],
    [`GET ${BASE}`]: project({ output_formats: ['epub', 'bilingual-epub'] }),
    [`GET ${BASE}/pipeline`]: config(),
    [`GET ${BASE}/glossary`]: { entries: GLOSSARY },
    'GET /api/presets': [
      { name: 'fast', config: config({ engine: { ...config().engine, effort: 'low' } }) },
      { name: 'quality', config: quality },
    ],
    'GET /api/engines': [],
    ...overrides,
  })
}

/** Open the Translate screen and its settings sheet; resolves when the form has loaded. */
async function openSheet() {
  const view = renderApp('/books/three-fables')
  fireEvent.click(await screen.findByRole('button', { name: 'Book settings' }))
  const sheet = await screen.findByRole('dialog', { name: 'Book settings' })
  await within(sheet).findByLabelText('Chunk size (tokens)')
  return { ...view, sheet }
}

const saveButton = () => screen.getByRole('button', { name: 'Save' })

beforeEach(() => {
  resetStores()
  MockEventSource.reset()
  vi.stubGlobal('EventSource', MockEventSource)
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
})
afterEach(() => vi.unstubAllGlobals())

describe('Book settings', () => {
  it('follows the interface language', async () => {
    api()
    const { sheet } = await openSheet()
    act(() => useLocale.setState({ locale: 'pt' }))
    expect(screen.getByRole('dialog', { name: 'Configurações do livro' })).toBe(sheet)
    expect(within(sheet).getByLabelText('Tamanho do trecho (tokens)')).toHaveValue(1500)
    expect(within(sheet).getByRole('switch', { name: 'Analisar o livro antes' })).not.toBeChecked()
    expect(within(sheet).getByRole('table', { name: 'Glossário' })).toHaveTextContent('Da análise · name')
    expect(within(sheet).getByText('Todas as alterações salvas')).toBeInTheDocument()

    act(() => useLocale.setState({ locale: 'es' }))
    expect(within(sheet).getByLabelText('Tamaño del fragmento (tokens)')).toBeInTheDocument()
    expect(within(sheet).getByRole('heading', { name: 'Glosario' })).toBeInTheDocument()
    expect(within(sheet).getByText('Todos los cambios guardados')).toBeInTheDocument()
  })

  it('shows the book’s settings and its glossary with the analysis entries marked', async () => {
    api()
    const { sheet } = await openSheet()
    expect(within(sheet).getByLabelText('Chunk size (tokens)')).toHaveValue(1500)
    expect(within(sheet).getByLabelText('Style instructions')).toHaveValue('archaic')
    expect(within(sheet).getByRole('switch', { name: 'Analyze the book first' })).not.toBeChecked()
    expect(within(sheet).getByRole('switch', { name: 'Let the engine correct its translation' })).toBeDisabled()
    // Bilingual headings only for books that can be written as bilingual EPUB.
    expect(within(sheet).getByLabelText('Bilingual EPUB headings')).toBeInTheDocument()
    expect(within(sheet).getByText(/Custom settings\./)).toBeInTheDocument()

    const glossary = within(sheet).getByRole('table', { name: 'Glossary' })
    const rows = within(glossary).getAllByRole('row').slice(1)
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('From the analysis · name')
    expect(rows[1]).not.toHaveTextContent('From the analysis')
    expect(within(sheet).getByLabelText('Term 1')).toHaveValue('Fox')
    expect(saveButton()).toBeDisabled()
  })

  it('saves pipeline.yaml and the glossary', async () => {
    const server = api({
      [`PUT ${BASE}/pipeline`]: async (r: Request) => (await r.json()) as unknown,
      [`PUT ${BASE}/glossary`]: async (r: Request) => (await r.json()) as unknown,
    })
    const { sheet } = await openSheet()
    fireEvent.change(within(sheet).getByLabelText('Chunk size (tokens)'), { target: { value: '3000' } })
    fireEvent.change(within(sheet).getByLabelText('Style instructions'), { target: { value: 'Keep it plain.' } })
    fireEvent.click(within(sheet).getByRole('switch', { name: 'Check the translation' }))
    fireEvent.click(within(sheet).getByRole('switch', { name: 'Let the engine correct its translation' }))
    fireEvent.change(within(sheet).getByLabelText('Translation 2'), { target: { value: 'uva' } })
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument()

    fireEvent.click(saveButton())
    await waitFor(() => expect(server.calls(`PUT ${BASE}/glossary`)).toHaveLength(1))
    const pipeline = (await server.calls(`PUT ${BASE}/pipeline`)[0].json()) as PipelineConfig
    expect(pipeline.stages.translate.chunk_tokens).toBe(3000)
    expect(pipeline.stages.translate.style_prompt).toBe('Keep it plain.')
    expect(pipeline.stages.review).toMatchObject({ enabled: true, llm_pass: true })
    expect(((await server.calls(`PUT ${BASE}/glossary`)[0].json()) as { entries: GlossaryEntry[] }).entries[1]).toEqual({
      term: 'grapes',
      translation: 'uva',
      note: 'fruit',
      kind: null,
      source: 'user',
    })
    expect(await screen.findByText('All changes saved')).toBeInTheDocument()
  })

  it('shows the server’s validation errors next to their fields', async () => {
    api({
      [`PUT ${BASE}/pipeline`]: () =>
        jsonResponse(422, {
          error: {
            code: 'validation_error',
            message: 'invalid pipeline',
            fields: [
              { path: 'stages.translate.chunk_tokens', message: 'Input should be greater than or equal to 1', type: 'greater_than_equal' },
              { path: 'segmentation.skip_selectors', message: 'Not a selector', type: 'value_error' },
            ],
          },
        }),
    })
    const { sheet } = await openSheet()
    fireEvent.change(within(sheet).getByLabelText('Chunk size (tokens)'), { target: { value: '0' } })
    fireEvent.click(saveButton())
    expect(await within(sheet).findByText('Input should be greater than or equal to 1')).toBeInTheDocument()
    expect(within(sheet).getByLabelText('Chunk size (tokens)')).toHaveAttribute('aria-invalid', 'true')
    expect(within(sheet).getByRole('alert')).toHaveTextContent('segmentation.skip_selectors: Not a selector')
    expect(toast.error).toHaveBeenCalledWith('Some settings need fixing before they can be saved.')
  })

  it('maps glossary errors to their cells', async () => {
    api({
      [`PUT ${BASE}/pipeline`]: config(),
      [`PUT ${BASE}/glossary`]: () =>
        jsonResponse(422, {
          error: {
            code: 'validation_error',
            message: 'dup',
            fields: [{ path: 'entries.1.term', message: "duplicate term 'fox' (also entry 0)", type: 'value_error' }],
          },
        }),
    })
    const { sheet } = await openSheet()
    fireEvent.change(within(sheet).getByLabelText('Term 2'), { target: { value: 'fox' } })
    fireEvent.click(saveButton())
    expect(await within(sheet).findByText("duplicate term 'fox' (also entry 0)")).toBeInTheDocument()
    expect(within(sheet).getByLabelText('Term 2')).toHaveAttribute('aria-invalid', 'true')
  })

  it('applies a preset and keeps the languages and the glossary', async () => {
    api()
    const { sheet, user } = await openSheet()
    await user.click(within(sheet).getByRole('combobox', { name: 'Preset' }))
    await user.click(await screen.findByRole('option', { name: 'Careful' }))
    fireEvent.click(within(sheet).getByRole('button', { name: 'Apply preset' }))
    expect(within(sheet).getByRole('switch', { name: 'Analyze the book first' })).toBeChecked()
    expect(within(sheet).getByRole('switch', { name: 'Let the engine correct its translation' })).toBeChecked()
    expect(within(sheet).getByText(/These settings match the “Careful” preset\./)).toBeInTheDocument()
    expect(within(sheet).getByLabelText('Term 1')).toHaveValue('Fox')
    expect(saveButton()).toBeEnabled()
  })

  it('runs the analysis and shows the new entries', async () => {
    let entries = GLOSSARY
    const server = api({
      [`GET ${BASE}/glossary`]: () => ({ entries }),
      [`POST ${BASE}/analyze`]: () => {
        entries = [...GLOSSARY, { term: 'Crow', translation: 'Corvo', note: '', kind: 'name', source: 'analyze' }]
        return { added: [entries[2]], proposed: 3, style_notes: 'Plain prose.', sampled_blocks: 4, sampled_tokens: 300 }
      },
    })
    const { sheet } = await openSheet()
    fireEvent.click(within(sheet).getByRole('button', { name: 'Run analysis now' }))
    await waitFor(() => expect(server.calls(`POST ${BASE}/analyze`)).toHaveLength(1))
    expect(await within(sheet).findByDisplayValue('Crow')).toBeInTheDocument()
    expect(within(sheet).getAllByText(/From the analysis/)).toHaveLength(2)
  })

  it('asks to save before running the analysis', async () => {
    api()
    const { sheet } = await openSheet()
    fireEvent.change(within(sheet).getByLabelText('Style notes'), { target: { value: 'Formal.' } })
    expect(within(sheet).getByRole('button', { name: 'Run analysis now' })).toBeDisabled()
    expect(within(sheet).getByText(/Save your changes first\./)).toBeInTheDocument()
  })

  it('leaves the output format, the PDF page size and the e-reader options to the Export page', async () => {
    const saved = config()
    saved.output = { ...saved.output, format: 'pdf', pdf: { page_size: '6x9in', toc: false } }
    const server = api({
      [`GET ${BASE}`]: project({ output_formats: ['epub', 'bilingual-epub', 'pdf'] }),
      [`GET ${BASE}/pipeline`]: saved,
      [`PUT ${BASE}/pipeline`]: async (r: Request) => (await r.json()) as unknown,
      [`PUT ${BASE}/glossary`]: async (r: Request) => (await r.json()) as unknown,
    })
    const { sheet } = await openSheet()
    expect(within(sheet).queryByRole('combobox', { name: 'Output format' })).not.toBeInTheDocument()
    expect(within(sheet).queryByLabelText('PDF page size')).not.toBeInTheDocument()
    expect(within(sheet).queryByRole('heading', { name: 'E-readers' })).not.toBeInTheDocument()
    expect(within(sheet).queryByRole('switch', { name: 'Optimize EPUB exports for Kindle and Kobo' })).not.toBeInTheDocument()
    expect(within(sheet).queryByRole('switch', { name: 'Add page numbers' })).not.toBeInTheDocument()
    // Saving keeps them as they are.
    fireEvent.change(within(sheet).getByLabelText('Style instructions'), { target: { value: 'plain' } })
    fireEvent.click(saveButton())
    await waitFor(() => expect(server.calls(`PUT ${BASE}/pipeline`)).toHaveLength(1))
    const pipeline = (await server.calls(`PUT ${BASE}/pipeline`)[0].json()) as PipelineConfig
    expect(pipeline.output).toEqual(saved.output)
  })

  it('shows no bilingual headings for books that cannot be written as bilingual EPUB', async () => {
    api({
      [`GET ${BASE}`]: project({ source_format: 'txt', output_formats: ['txt'] }),
      [`GET ${BASE}/pipeline`]: config({ output: { ...config().output, format: 'txt' } }),
    })
    const { sheet } = await openSheet()
    expect(within(sheet).queryByLabelText('Bilingual EPUB headings')).not.toBeInTheDocument()
  })

  it('shows the preset the book was added with, whatever engine and defaults it got', async () => {
    // As the server writes a book added as "Careful" with Ollama as the default engine, the
    // app's pipeline defaults and the e-reader pass on.
    const added = config({
      ...quality,
      engine: { ...quality.engine, id: 'ollama', model: 'gemma4:e4b', concurrency: 2 },
      output: { ...quality.output, format: 'epub', ereader: { ...quality.output.ereader, enabled: true } },
    })
    api({
      [`GET ${BASE}/pipeline`]: added,
      'GET /api/settings': settingsOut({ default_engine: 'ollama', default_model: 'gemma4:e4b', pipeline_defaults: { engine: { concurrency: 2 } } }),
    })
    const { sheet, user } = await openSheet()
    await waitFor(() => expect(within(sheet).getByRole('combobox', { name: 'Preset' })).toHaveTextContent('Careful'))
    expect(within(sheet).getByText(/These settings match the “Careful” preset\./)).toBeInTheDocument()

    // Applying another preset keeps the engine and the model.
    await user.click(within(sheet).getByRole('combobox', { name: 'Preset' }))
    await user.click(await screen.findByRole('option', { name: 'Quick' }))
    fireEvent.click(within(sheet).getByRole('button', { name: 'Apply preset' }))
    expect(within(sheet).getByRole('switch', { name: 'Analyze the book first' })).not.toBeChecked()
    expect(within(sheet).getByText(/These settings match the “Quick” preset\./)).toBeInTheDocument()
    expect(within(sheet).getByText('2')).toBeInTheDocument() // parallel requests from the app's defaults
  })

  it('starts from the default preset for new books when the settings match none', async () => {
    api({ 'GET /api/settings': settingsOut({ default_preset: 'quality' }) })
    const { sheet } = await openSheet()
    expect(within(sheet).getByText(/Custom settings\./)).toBeInTheDocument()
    await waitFor(() => expect(within(sheet).getByRole('combobox', { name: 'Preset' })).toHaveTextContent('Careful'))
  })
})
