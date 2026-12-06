import { afterEach, describe, expect, it } from 'vitest'
import { useLocale } from '@/i18n'
import { getPath, mergeDeep, numberProblem, schemaField, setPath, unsetPath } from './pipelineDefaults'

const schema = {
  $defs: {
    EngineConfig: {
      properties: {
        concurrency: { type: 'integer', minimum: 1, maximum: 16, default: 1 },
        effort: { type: 'string', enum: ['low', 'medium', 'high'], default: 'medium' },
      },
    },
    BilingualConfig: { properties: { css: { anyOf: [{ type: 'string', maxLength: 9 }, { type: 'null' }], default: null } } },
    OutputConfig: { properties: { bilingual: { $ref: '#/$defs/BilingualConfig' } } },
  },
  properties: {
    engine: { $ref: '#/$defs/EngineConfig', default: {} },
    output: { $ref: '#/$defs/OutputConfig' },
  },
}

describe('pipeline_defaults paths', () => {
  it('reads nested values', () => {
    const data = { stages: { review: { enabled: true } } }
    expect(getPath(data, 'stages.review.enabled')).toBe(true)
    expect(getPath(data, 'stages.analyze.enabled')).toBeUndefined()
    expect(getPath(data, 'stages.review.enabled.deeper')).toBeUndefined()
  })

  it('sets a value on a copy, creating objects on the way', () => {
    const data = { engine: { effort: 'low' } }
    const out = setPath(data, 'stages.translate.chunk_tokens', 1500)
    expect(out).toEqual({ engine: { effort: 'low' }, stages: { translate: { chunk_tokens: 1500 } } })
    expect(data).toEqual({ engine: { effort: 'low' } })
    expect(setPath(out, 'engine.concurrency', 4)).toEqual({ engine: { effort: 'low', concurrency: 4 }, stages: { translate: { chunk_tokens: 1500 } } })
  })

  it('removes a value and the objects it leaves empty', () => {
    const data = { engine: { effort: 'low' }, stages: { review: { enabled: true, llm_pass: false } } }
    expect(unsetPath(data, 'engine.effort')).toEqual({ stages: { review: { enabled: true, llm_pass: false } } })
    expect(unsetPath(data, 'stages.review.enabled')).toEqual({ engine: { effort: 'low' }, stages: { review: { llm_pass: false } } })
    expect(unsetPath(data, 'output.ereader.enabled')).toBe(data)
    expect(unsetPath({ a: 1 }, 'a.b')).toEqual({ a: 1 })
  })

  it('merges objects deeply', () => {
    expect(mergeDeep({ engine: { effort: 'low', concurrency: 1 }, x: [1] }, { engine: { effort: 'high' }, x: [2] })).toEqual({
      engine: { effort: 'high', concurrency: 1 },
      x: [2],
    })
  })
})

describe('pipeline schema', () => {
  it('finds a field through $refs, with its bounds', () => {
    expect(schemaField(schema, 'engine.concurrency')).toEqual({ type: 'integer', minimum: 1, maximum: 16, enum: undefined, default: 1 })
    expect(schemaField(schema, 'engine.effort')?.enum).toEqual(['low', 'medium', 'high'])
    expect(schemaField(schema, 'output.bilingual.css')?.type).toBe('string')
  })

  it('answers null for an unknown field or no schema', () => {
    expect(schemaField(schema, 'engine.nothing')).toBeNull()
    expect(schemaField(schema, 'engine.effort.deeper')).toBeNull()
    expect(schemaField(null, 'engine.effort')).toBeNull()
  })

  it('checks a number against the schema bounds, or the fallback ones', () => {
    const field = schemaField(schema, 'engine.concurrency')
    expect(numberProblem('4', field, { min: 0, max: 100 })).toBeNull()
    expect(numberProblem('17', field, { min: 0, max: 100 })).toBe('Enter a number from 1 to 16.')
    expect(numberProblem('2.5', field, { min: 0, max: 100 })).toBe('Enter a whole number.')
    expect(numberProblem('', field, { min: 0, max: 100 })).toBe('Enter a number.')
    expect(numberProblem('200', null, { min: 1, max: 100 })).toBe('Enter a number from 1 to 100.')
  })
})

describe('numberProblem in other languages', () => {
  afterEach(() => useLocale.setState({ locale: 'en' }))

  it('writes the bounds the way the language does', () => {
    useLocale.setState({ locale: 'pt' })
    expect(numberProblem('x', null, { min: 1, max: 100 })).toBe('Digite um número.')
    expect(numberProblem('0', null, { min: 1, max: 20_000 })).toBe('Digite um número de 1 a 20.000.')
    useLocale.setState({ locale: 'es' })
    expect(numberProblem('2.5', null, { min: 1, max: 100 })).toBe('Escribe un número entero.')
  })
})
