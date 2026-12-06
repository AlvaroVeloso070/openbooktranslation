import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import type { InlineSpan } from '@/lib/api/types'
import {
  chipLabel,
  describeProblem,
  escape,
  localName,
  missingPlaceholders,
  nestsProperly,
  rawText,
  serialize,
  stripPlaceholders,
  tokenize,
  validate,
} from './placeholders'

const XHTML = '{http://www.w3.org/1999/xhtml}'
const spans: InlineSpan[] = [
  { n: 1, tag: `${XHTML}em`, attrs: {}, void: false, nsmap: {}, raw: null },
  { n: 2, tag: `${XHTML}a`, attrs: { href: 'notes.xhtml#n1' }, void: false, nsmap: {}, raw: null },
  { n: 3, tag: `${XHTML}br`, attrs: {}, void: true, nsmap: {}, raw: null },
  {
    n: 4,
    tag: `${XHTML}code`,
    attrs: {},
    void: true,
    nsmap: {},
    raw: `<code xmlns="http://www.w3.org/1999/xhtml">x &lt; 1</code>`,
  },
]
const SOURCE = 'She said ⟦1⟧hello ⟦2⟧there⟦/2⟧⟦/1⟧,⟦3/⟧ then ⟦4/⟧.'

describe('tokenize / serialize', () => {
  it('splits text and placeholders and round-trips', () => {
    const { tokens, problems } = tokenize(SOURCE)
    expect(problems).toEqual([])
    expect(tokens.map((t) => t.kind)).toEqual(['text', 'open', 'text', 'open', 'text', 'close', 'close', 'text', 'void', 'text', 'void', 'text'])
    expect(serialize(tokens)).toBe(SOURCE)
  })

  it('unescapes doubled brackets and escapes them again', () => {
    const text = 'a ⟦⟦literal⟧⟧ ⟦1⟧b⟦/1⟧'
    const { tokens, problems } = tokenize(text)
    expect(problems).toEqual([])
    expect(tokens[0]).toEqual({ kind: 'text', n: 0, text: 'a ⟦literal⟧ ' })
    expect(serialize(tokens)).toBe(text)
    expect(escape('⟦x⟧')).toBe('⟦⟦x⟧⟧')
  })

  it('reports stray brackets and keeps them as text', () => {
    const { tokens, problems } = tokenize('a ⟦b')
    expect(problems).toHaveLength(1)
    expect(problems[0].kind).toBe('stray_bracket')
    expect(stripPlaceholders('a ⟦b')).toBe('a ⟦b')
    expect(tokens).toHaveLength(1)
  })

  it('strips placeholders to plain text', () => {
    expect(stripPlaceholders(SOURCE)).toBe('She said hello there, then .')
  })
})

describe('validate', () => {
  it('accepts a reordered translation with every placeholder', () => {
    expect(validate('⟦4/⟧ Ela disse ⟦1⟧olá ⟦2⟧aí⟦/2⟧⟦/1⟧,⟦3/⟧.', spans)).toEqual([])
  })

  it('flags missing, duplicated and unknown placeholders', () => {
    const problems = validate('⟦1⟧x⟦/1⟧ ⟦3/⟧⟦3/⟧ ⟦9/⟧', spans)
    const kinds = problems.map((p) => `${p.kind}:${p.n}`)
    expect(kinds).toContain('missing:2')
    expect(kinds).toContain('missing:4')
    expect(kinds).toContain('duplicated:3')
    expect(kinds).toContain('unknown:9')
  })

  it('flags bad nesting only when the counts are right', () => {
    const problems = validate('⟦1⟧a ⟦2⟧b⟦/1⟧ c⟦/2⟧ ⟦3/⟧⟦4/⟧', spans)
    expect(problems).toEqual([expect.objectContaining({ kind: 'bad_nesting', n: 1 })])
  })

  it('matches the server messages', () => {
    expect(validate('', [spans[2]])[0].message).toBe('missing placeholder ⟦3/⟧')
  })

  it('nestsProperly checks the stack', () => {
    expect(nestsProperly(tokenize('⟦1⟧⟦2⟧⟦/2⟧⟦/1⟧').tokens)).toBe(true)
    expect(nestsProperly(tokenize('⟦1⟧⟦2⟧⟦/1⟧⟦/2⟧').tokens)).toBe(false)
    expect(nestsProperly(tokenize('⟦1⟧').tokens)).toBe(false)
  })
})

describe('chip labels', () => {
  it('names tags and shows attributes in the tooltip', () => {
    expect(localName(`${XHTML}em`)).toBe('em')
    expect(chipLabel('open', 2, spans)).toEqual({
      text: 'a',
      title: '<a href="notes.xhtml#n1">',
      description: 'start of a',
    })
    expect(chipLabel('close', 1, spans).title).toBe('</em>')
    expect(chipLabel('void', 3, spans).title).toBe('<br/>')
  })

  it('shows the raw content of opaque spans (InlineSpan.raw)', () => {
    const label = chipLabel('void', 4, spans)
    expect(label.text).toBe('x < 1')
    expect(label.title).toContain('<code')
    expect(rawText('<b>a &amp; b</b>')).toBe('a & b')
  })

  it('labels comments and unknown placeholders', () => {
    const comment: InlineSpan = { n: 1, tag: '#comment', attrs: {}, void: true, nsmap: {}, raw: ' note ' }
    expect(chipLabel('void', 1, [comment]).text).toBe('note')
    expect(chipLabel('void', 7, spans).text).toBe('⟦7/⟧')
  })

  it('describes problems in plain words', () => {
    expect(describeProblem({ kind: 'missing', n: 1, message: '' }, spans)).toContain('“em”')
    expect(describeProblem({ kind: 'unknown', n: 9, message: '' }, spans)).toContain('#9')
  })
})

describe('missing placeholders', () => {
  const spans: InlineSpan[] = [
    { n: 1, tag: 'strong', void: false },
    { n: 2, tag: 'br', void: true },
  ]
  it('lists what the text lacks, in order', () => {
    expect(missingPlaceholders('Moral: be kind.', spans)).toEqual([
      { kind: 'open', n: 1 },
      { kind: 'close', n: 1 },
      { kind: 'void', n: 2 },
    ])
    expect(missingPlaceholders('⟦1⟧Moral:⟦/1⟧ be ⟦2/⟧kind.', spans)).toEqual([])
    expect(missingPlaceholders('⟦1⟧Moral: be kind.⟦2/⟧', spans)).toEqual([{ kind: 'close', n: 1 }])
  })
})

describe('chip labels and problems in other languages', () => {
  afterEach(() => useLocale.setState({ locale: 'en' }))

  it('speak Portuguese and Spanish', () => {
    const spans: InlineSpan[] = [
      { n: 1, tag: 'em', void: false },
      { n: 2, tag: '#comment', void: true, raw: '' },
    ]
    useLocale.setState({ locale: 'pt' })
    expect(chipLabel('open', 1, spans).description).toBe('início de em')
    expect(chipLabel('void', 2, spans).text).toBe('comentário')
    expect(describeProblem({ kind: 'missing', n: 1, message: '' }, spans)).toBe('O marcador “em” está faltando. Desfaça ou cancele a edição para recuperá-lo.')
    useLocale.setState({ locale: 'es' })
    expect(chipLabel('close', 1, spans).description).toBe('fin de em')
    expect(describeProblem({ kind: 'duplicated', n: 1, message: '' }, spans)).toBe('El marcador “em” aparece más de una vez.')
  })
})
