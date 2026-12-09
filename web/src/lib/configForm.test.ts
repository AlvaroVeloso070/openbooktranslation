import { describe, expect, it } from 'vitest'
import type { PresetOut } from '@/lib/api/types'
import { config } from '@/lib/testing/fixtures'
import { applyPreset, fieldId, glossaryPath, isFormField, mapFieldErrors, matchingPreset, presetsWithDefaults } from './configForm'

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
    const next = applyPreset(current, fast)
    expect(next.engine.effort).toBe('low')
    expect(next.stages.translate.chunk_tokens).toBe(2000)
    expect(next.source_language).toBe('en')
    expect(next.target_language).toBe('de')
    // The input is not modified.
    expect(current.engine.effort).toBe('medium')
  })

  it("keep the book's output settings (they are set when exporting)", () => {
    const md = config({ output: { ...config().output, format: 'md' } })
    md.output.ereader.chars_per_page = 2400
    const next = applyPreset(md, fast)
    expect(next.output).toEqual(md.output)
  })

  it("keep the book's engine and model, but take the preset's effort", () => {
    const current = config()
    current.engine = { ...current.engine, id: 'ollama', model: 'gemma4:e4b', effort: 'high' }
    const next = applyPreset(current, fast)
    expect(next.engine).toMatchObject({ id: 'ollama', model: 'gemma4:e4b', effort: 'low', concurrency: 1 })
  })

  it("keep the book's style instructions, also against the app's default", () => {
    const current = config()
    current.stages.translate.style_prompt = 'Keep the period feel.'
    const [withDefault] = presetsWithDefaults([fast], { stages: { translate: { style_prompt: 'Plain modern prose.' } } })
    const next = applyPreset(current, withDefault)
    expect(next.stages.translate.style_prompt).toBe('Keep the period feel.')
    expect(next.stages.translate.chunk_tokens).toBe(2000)
    expect(matchingPreset(next, [withDefault])).toBe('fast')
  })

  it("keep the analysis's style notes and dialogue style", () => {
    const current = config()
    current.stages.analyze.style_notes = 'A wry narrator.'
    current.stages.analyze.dialogue = 'dashes'
    const next = applyPreset(current, fast)
    expect(next.stages.analyze.style_notes).toBe('A wry narrator.')
    expect(next.stages.analyze.dialogue).toBe('dashes')
    expect(next.stages.analyze.enabled).toBe(false)
    expect(matchingPreset(next, [fast])).toBe('fast')
  })

  it('recognise the preset a configuration matches', () => {
    expect(matchingPreset(config(), [fast])).toBeNull()
    expect(matchingPreset(applyPreset(config(), fast), [fast])).toBe('fast')
  })

  it('recognise a preset whatever engine, model and output the book has', () => {
    const careful: PresetOut = { name: 'quality', config: { ...fast.config, engine: { ...(fast.config.engine as object), effort: 'high' } } }
    const book = applyPreset(config(), careful)
    book.engine = { ...book.engine, id: 'ollama', model: 'gemma4:e4b' }
    book.output = { ...book.output, format: 'docx', ereader: { ...book.output.ereader, enabled: true } }
    expect(matchingPreset(book, [fast, careful])).toBe('quality')
  })

  it("apply the app's pipeline defaults over the presets, as new books get them", () => {
    const defaults = { engine: { concurrency: 4 }, stages: { translate: { chunk_tokens: 1500 } } }
    const [withDefaults] = presetsWithDefaults([fast], defaults)
    expect(withDefaults.config).toMatchObject({ engine: { effort: 'low', concurrency: 4 }, stages: { translate: { chunk_tokens: 1500, max_retries: 2 } } })
    expect(fast.config).toMatchObject({ engine: { concurrency: 1 } })
    expect(presetsWithDefaults([fast], null)).toEqual([fast])
    const book = applyPreset(config(), withDefaults)
    expect(matchingPreset(book, [fast])).toBeNull()
    expect(matchingPreset(book, [withDefaults])).toBe('fast')
  })
})
