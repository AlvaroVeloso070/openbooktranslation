import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { GlossaryEntry } from '@/lib/api/types'
import { GlossaryEditor } from './GlossaryEditor'
import { mergeImported, toRows, type GlossaryRow } from './glossaryRows'

const ENTRIES: GlossaryEntry[] = [
  { term: 'Fox', translation: 'Raposa', note: '', kind: 'name', source: 'analyze' },
  { term: 'grapes', translation: 'uvas', note: '', kind: null, source: 'user' },
]

/** The rows after the last change. */
let latest: GlossaryRow[] = []

function Harness({ entries = ENTRIES, errors }: { entries?: GlossaryEntry[]; errors?: Record<string, string> }) {
  const [rows, setRows] = useState(() => toRows(entries))
  useEffect(() => {
    latest = rows
  }, [rows])
  return <GlossaryEditor rows={rows} onChange={setRows} errors={errors} filename="three-fables-glossary.csv" />
}

const terms = () => latest.map((r) => r.entry.term)
const csvFile = (text: string, name = 'terms.csv') => new File([text], name, { type: 'text/csv' })

beforeEach(() => {
  latest = []
  vi.spyOn(toast, 'error').mockImplementation(() => 1)
})

describe('Glossary editor', () => {
  it('edits, adds and removes terms', async () => {
    render(<Harness />)
    fireEvent.change(screen.getByLabelText('Translation 2'), { target: { value: 'uva' } })
    expect(latest[1].entry.translation).toBe('uva')

    fireEvent.click(screen.getByRole('button', { name: 'Add term' }))
    expect(terms()).toEqual(['Fox', 'grapes', ''])
    await waitFor(() => expect(screen.getByLabelText('Term 3')).toHaveFocus())
    fireEvent.change(screen.getByLabelText('Term 3'), { target: { value: 'Crow' } })
    expect(latest[2].entry).toEqual({ term: 'Crow', translation: '', note: '', kind: null, source: 'user' })

    fireEvent.click(screen.getByRole('button', { name: 'Remove term 1' }))
    expect(terms()).toEqual(['grapes', 'Crow'])
  })

  it('marks the entries the analysis proposed', () => {
    render(<Harness />)
    const rows = within(screen.getByRole('table', { name: 'Glossary' }))
      .getAllByRole('row')
      .slice(1)
    expect(rows[0]).toHaveAttribute('data-source', 'analyze')
    expect(rows[0]).toHaveTextContent('From the analysis · name')
    expect(rows[1]).not.toHaveTextContent('From the analysis')
  })

  it('shows an empty state', () => {
    render(<Harness entries={[]} />)
    expect(screen.getByText(/No terms yet\./)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Export CSV' })).toBeDisabled()
  })

  it('shows cell errors', () => {
    render(<Harness errors={{ 'glossary.1.term': 'Duplicate term.' }} />)
    const cell = screen.getByLabelText('Term 2')
    expect(cell).toHaveAttribute('aria-invalid', 'true')
    expect(cell).toHaveAccessibleDescription('Duplicate term.')
  })

  it('imports CSV: same terms replace, new terms are appended', async () => {
    render(<Harness />)
    fireEvent.change(screen.getByLabelText('Glossary CSV file'), {
      target: { files: [csvFile('term,translation,note\r\nfox,Raposinha,small\r\nCrow,Corvo,\r\n')] },
    })
    await waitFor(() => expect(terms()).toEqual(['fox', 'grapes', 'Crow']))
    expect(latest[0].entry).toEqual({ term: 'fox', translation: 'Raposinha', note: 'small', source: 'user' })
  })

  it('reports a broken CSV and keeps the terms', async () => {
    render(<Harness />)
    fireEvent.change(screen.getByLabelText('Glossary CSV file'), { target: { files: [csvFile(',no term\n', 'bad.csv')] } })
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not import “bad.csv”', { description: 'Row 1: the term is empty.' }))
    expect(terms()).toEqual(['Fox', 'grapes'])
  })

  it('exports CSV', async () => {
    const blobs: Blob[] = []
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: (b: Blob) => (blobs.push(b), 'blob:x'), revokeObjectURL: () => {} }))
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    render(<Harness />)
    fireEvent.click(screen.getByRole('button', { name: 'Export CSV' }))
    expect(click).toHaveBeenCalledOnce()
    expect((click.mock.instances[0] as unknown as HTMLAnchorElement).download).toBe('three-fables-glossary.csv')
    expect(await blobs[0].text()).toBe('term,translation,note\r\nFox,Raposa,\r\ngrapes,uvas,\r\n')
    vi.unstubAllGlobals()
  })
})

describe('mergeImported', () => {
  it('counts new and replaced terms', () => {
    const result = mergeImported(toRows(ENTRIES), [
      { term: ' GRAPES ', translation: 'uva', note: '', source: 'user' },
      { term: 'Lion', translation: 'Leão', note: '', source: 'user' },
    ])
    expect(result.added).toBe(1)
    expect(result.replaced).toBe(1)
    expect(result.rows.map((r) => r.entry.translation)).toEqual(['Raposa', 'uva', 'Leão'])
  })
})
