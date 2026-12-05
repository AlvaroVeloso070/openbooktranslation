import { describe, expect, it } from 'vitest'
import type { PresetOut } from '@/lib/api/types'
import { config } from '@/lib/testing/fixtures'
import { applyPreset, fieldId, glossaryPath, isFormField, mapFieldErrors, matchingPreset } from './configForm'

const fast: PresetOut = {
  name: 'fast',
  config: {
    version: 1,
    engine: { id: 'claude-subscription', model: 'claude-opus-5-5', effort: 'low', concurrency: 1 },
    stages: {
      analyze: { enabled: false },
      translate: { chunk_tokens: 2000, max_retries: 2, context: { previous_blocks: 3 }, style_prompt: '' },
      review: { enabled: false, llm_pass: false },
    },
    output: { format: 'epub' },
    segmentation: { skip_selectors: [] },
  },
}

describe('server validation errors', () => {
  it('map to the form fields by path', () => {
    const mapped = mapFieldErrors(
      [
        { path: 'stages.translate.chunk_tokens', message: 'must be ≥ 1', type: 'greater_than_equal' },
        { path: 'target_language', message: 'not a language tag', type: 'value_error' },
        { path: 'target_language', message: 'second', type: 'value_error' },
        { path: 'stages.review.min_detect_chars', message: 'bad', type: 'int_type' },
        { path: '', message: 'whole body', type: 'x' },
      ],
      isFormField,
    )
    expect(mapped.byField).toEqual({
      'stages.translate.chunk_tokens': 'must be ≥ 1',
      target_language: 'not a language tag second',
    })
    expect(mapped.other).toEqual(['stages.review.min_detect_chars: bad', 'whole body'])
    expect(fieldId('stages.translate.chunk_tokens')).toBe('field-stages-translate-chunk_tokens')
  })

  it('map glossary rows', () => {
    expect(glossaryPath('entries.3.term')).toBe('glossary.3.term')
    expect(glossaryPath('entries')).toBeNull()
  })
})

describe('presets', () => {
  it('apply the preset but keep the languages', () => {
    const current = config({ source_language: 'en', target_language: 'de' })
    const next = applyPreset(current, fast, ['epub'])
    expect(next.engine.effort).toBe('low')
    expect(next.stages.translate.chunk_tokens).toBe(2000)
    expect(next.stages.translate.style_prompt).toBe('')
    expect(next.source_language).toBe('en')
    expect(next.target_language).toBe('de')
    // The input is not modified.
    expect(current.engine.effort).toBe('medium')
  })

  it('keep an output format the book can be written in', () => {
    const md = config({ output: { ...config().output, format: 'md' } })
    const next = applyPreset(md, fast, ['md'])
    expect(next.output.format).toBe('md')
  })

  it('keep the output sections the preset leaves out', () => {
    const current = config()
    current.output.ereader.chars_per_page = 2400
    const next = applyPreset(current, fast, ['epub'])
    expect(next.output.ereader.chars_per_page).toBe(2400)
    expect(next.output.bilingual).toEqual(current.output.bilingual)
  })

  it("keep the analysis's style notes", () => {
    const current = config()
    current.stages.analyze.style_notes = 'A wry narrator.'
    const next = applyPreset(current, fast, ['epub'])
    expect(next.stages.analyze.style_notes).toBe('A wry narrator.')
    expect(next.stages.analyze.enabled).toBe(false)
    expect(matchingPreset(next, [fast], ['epub'])).toBe('fast')
  })

  it('recognise the preset a configuration matches', () => {
    expect(matchingPreset(config(), [fast], ['epub'])).toBeNull()
    expect(matchingPreset(applyPreset(config(), fast, ['epub']), [fast], ['epub'])).toBe('fast')
  })
})
